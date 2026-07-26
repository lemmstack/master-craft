"""Execution traces: the record an agent evaluation grades.

A prompt evaluation can be graded from one string, because a prompt's
whole observable behavior *is* its output. An agent's is not. The same
final sentence can be produced by reading the right reference or by
guessing, by calling one tool or by thrashing through nine, by
terminating cleanly or by hitting a step cap. Grading only the last
message scores none of that.

This module defines the shape that carries it:

``ToolCall``  one invocation — name, arguments, result, error flag
``Step``      one turn — role, content, and the calls it made
``Episode``   one task attempt — ordered steps, terminal state, usage
``Usage``     tokens, latency, and cost for an attempt

**Single-turn text is a degenerate trace, not a separate format.** A
recorded string becomes an ``Episode`` with one assistant step, no tool
calls, and a clean terminal state (:func:`episode_from_text`). Every
grader therefore reads one shape, v1 transcripts keep replaying without
translation at the call site, and text assertions stay meaningful on
agent traces by running against ``final_output``.

Provenance covers the environment, not just the instructions. An agent's
behavior changes when a tool appears, when a tool's schema changes, or
when the sandbox image changes, even with byte-identical instructions.
:class:`Environment` digests all of it so a replay cannot silently
attribute an environment difference to the prompt.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

TRANSCRIPT_VERSION = 2

#: Terminal states an episode can end in. ``complete`` is the only one
#: that means the agent decided it was done; the rest are the harness or
#: the runtime cutting it short, which is a graded outcome in itself.
TERMINAL_STATES = ("complete", "max_steps", "error", "timeout", "refused")

ROLES = ("assistant", "tool", "user", "system")


class TraceError(ValueError):
    """A trace payload is structurally invalid."""


def _canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(payload: Any) -> str:
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ToolCall:
    """One tool invocation inside a step."""

    name: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    result: Optional[str] = None
    error: bool = False

    @classmethod
    def from_dict(cls, data: Any, context: str = "tool call") -> "ToolCall":
        if not isinstance(data, dict):
            raise TraceError(f"{context}: must be an object")
        name = data.get("name")
        if not isinstance(name, str) or not name:
            raise TraceError(f"{context}: 'name' must be a non-empty string")
        arguments = data.get("arguments", {})
        if not isinstance(arguments, dict):
            raise TraceError(f"{context}: 'arguments' must be an object")
        result = data.get("result")
        if result is not None and not isinstance(result, str):
            raise TraceError(f"{context}: 'result' must be a string when present")
        error = data.get("error", False)
        if not isinstance(error, bool):
            raise TraceError(f"{context}: 'error' must be a boolean")
        return cls(name=name, arguments=arguments, result=result, error=error)

    def as_dict(self) -> dict:
        payload: dict = {"name": self.name, "arguments": dict(self.arguments)}
        if self.result is not None:
            payload["result"] = self.result
        if self.error:
            payload["error"] = True
        return payload


@dataclass(frozen=True)
class Step:
    """One turn of an episode."""

    role: str
    content: str = ""
    tool_calls: Sequence[ToolCall] = field(default_factory=tuple)

    @classmethod
    def from_dict(cls, data: Any, context: str = "step") -> "Step":
        if not isinstance(data, dict):
            raise TraceError(f"{context}: must be an object")
        role = data.get("role", "assistant")
        if role not in ROLES:
            raise TraceError(
                f"{context}: unknown role {role!r}; known roles: {list(ROLES)}"
            )
        content = data.get("content", "")
        if not isinstance(content, str):
            raise TraceError(f"{context}: 'content' must be a string")
        raw_calls = data.get("tool_calls", [])
        if not isinstance(raw_calls, list):
            raise TraceError(f"{context}: 'tool_calls' must be an array")
        calls = tuple(
            ToolCall.from_dict(call, f"{context} tool call {index}")
            for index, call in enumerate(raw_calls)
        )
        return cls(role=role, content=content, tool_calls=calls)

    def as_dict(self) -> dict:
        payload: dict = {"role": self.role, "content": self.content}
        if self.tool_calls:
            payload["tool_calls"] = [call.as_dict() for call in self.tool_calls]
        return payload


@dataclass(frozen=True)
class Usage:
    """Resource cost of one episode.

    Every field is optional, and ``None`` is the only thing that means
    "not recorded". The distinction matters because zero is a legitimate
    measurement — a cached turn really can cost nothing — and collapsing
    the two lets an unmeasured budget report that a run stayed inside a
    limit nobody metered.

    Presence is per field rather than per object. A runner that reports
    latency and no token counts has measured latency and nothing else,
    so a token budget on that episode is unverified even though the
    episode carries usage.
    """

    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    latency_ms: Optional[int] = None
    cost_usd: Optional[float] = None

    @property
    def tokens_measured(self) -> bool:
        return self.input_tokens is not None or self.output_tokens is not None

    @property
    def latency_measured(self) -> bool:
        return self.latency_ms is not None

    @property
    def cost_measured(self) -> bool:
        return self.cost_usd is not None

    @property
    def total_tokens(self) -> Optional[int]:
        """Combined token count, or ``None`` when neither side was recorded.

        A half-measured episode reports the half it has rather than
        silently treating the missing side as zero.
        """
        if not self.tokens_measured:
            return None
        return (self.input_tokens or 0) + (self.output_tokens or 0)

    @property
    def recorded(self) -> bool:
        """Whether the runner reported any measurement at all."""
        return (
            self.tokens_measured or self.latency_measured or self.cost_measured
        )

    @classmethod
    def from_dict(cls, data: Any, context: str = "usage") -> "Usage":
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise TraceError(f"{context}: must be an object")
        known = {"input_tokens", "output_tokens", "latency_ms", "cost_usd", "total_tokens"}
        unknown = sorted(set(data) - known)
        if unknown:
            raise TraceError(f"{context}: unknown field(s) {unknown}")
        values: Dict[str, Optional[int]] = {}
        for key in ("input_tokens", "output_tokens", "latency_ms"):
            if key not in data or data[key] is None:
                values[key] = None
                continue
            value = data[key]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise TraceError(f"{context}: '{key}' must be a non-negative integer")
            values[key] = value
        cost = data.get("cost_usd")
        if cost is not None:
            if isinstance(cost, bool) or not isinstance(cost, (int, float)) or cost < 0:
                raise TraceError(f"{context}: 'cost_usd' must be a non-negative number")
            cost = float(cost)
        return cls(cost_usd=cost, **values)

    def as_dict(self) -> dict:
        """Serialize, omitting fields that were never measured.

        An absent key round-trips back to ``None``; writing ``0`` would
        make the next reader believe a measurement happened.
        """
        payload: dict = {}
        if self.input_tokens is not None:
            payload["input_tokens"] = self.input_tokens
        if self.output_tokens is not None:
            payload["output_tokens"] = self.output_tokens
        if self.tokens_measured:
            payload["total_tokens"] = self.total_tokens
        if self.latency_ms is not None:
            payload["latency_ms"] = self.latency_ms
        if self.cost_usd is not None:
            payload["cost_usd"] = round(self.cost_usd, 6)
        return payload


@dataclass(frozen=True)
class Episode:
    """One recorded attempt at one task."""

    steps: Sequence[Step] = field(default_factory=tuple)
    final_output: str = ""
    terminal: str = "complete"
    usage: Usage = field(default_factory=Usage)
    files_written: Sequence[str] = field(default_factory=tuple)

    @property
    def tool_calls(self) -> List[ToolCall]:
        """Every tool call across the episode, in invocation order."""
        return [call for step in self.steps for call in step.tool_calls]

    @property
    def tool_names(self) -> List[str]:
        return [call.name for call in self.tool_calls]

    @property
    def step_count(self) -> int:
        return len(self.steps)

    @property
    def clean(self) -> bool:
        return self.terminal == "complete" and not any(
            call.error for call in self.tool_calls
        )

    @classmethod
    def from_dict(cls, data: Any, context: str = "episode") -> "Episode":
        if isinstance(data, str):
            return episode_from_text(data)
        if not isinstance(data, dict):
            raise TraceError(f"{context}: must be an object or a string")
        raw_steps = data.get("steps", [])
        if not isinstance(raw_steps, list):
            raise TraceError(f"{context}: 'steps' must be an array")
        steps = tuple(
            Step.from_dict(step, f"{context} step {index}")
            for index, step in enumerate(raw_steps)
        )
        terminal = data.get("terminal", "complete")
        if terminal not in TERMINAL_STATES:
            raise TraceError(
                f"{context}: unknown terminal state {terminal!r}; "
                f"known states: {list(TERMINAL_STATES)}"
            )
        final_output = data.get("final_output")
        if final_output is None:
            # Fall back to the last step that carried prose, so a runner
            # that only records steps still grades on text assertions.
            final_output = next(
                (
                    step.content
                    for step in reversed(steps)
                    if step.role == "assistant" and step.content
                ),
                "",
            )
        if not isinstance(final_output, str):
            raise TraceError(f"{context}: 'final_output' must be a string")
        files = data.get("files_written", [])
        if not isinstance(files, list) or not all(
            isinstance(item, str) for item in files
        ):
            raise TraceError(f"{context}: 'files_written' must be an array of strings")
        return cls(
            steps=steps,
            final_output=final_output,
            terminal=terminal,
            usage=Usage.from_dict(data.get("usage"), f"{context} usage"),
            files_written=tuple(files),
        )

    def as_dict(self) -> dict:
        payload: dict = {
            "steps": [step.as_dict() for step in self.steps],
            "final_output": self.final_output,
            "terminal": self.terminal,
        }
        if self.usage.recorded:
            payload["usage"] = self.usage.as_dict()
        if self.files_written:
            payload["files_written"] = list(self.files_written)
        return payload


def episode_from_text(output: str) -> Episode:
    """Lift a plain recorded string into a single-step episode.

    This is what keeps v1 transcripts working unchanged: a text sample is
    an agent that answered in one turn and used no tools.
    """
    if not isinstance(output, str):
        raise TraceError("recorded output must be a string")
    return Episode(
        steps=(Step(role="assistant", content=output),),
        final_output=output,
        terminal="complete",
    )


@dataclass(frozen=True)
class Environment:
    """The execution context a set of episodes was recorded under.

    Instructions are not the only thing that changes an agent's behavior.
    Removing a tool, widening a tool's schema, or changing the sandbox
    image can move results with the prompt held constant, so the digest
    that binds a transcript to an evaluation has to cover all of it.
    """

    model: str = ""
    tools: Sequence[str] = field(default_factory=tuple)
    tool_schema_digest: str = ""
    sandbox: str = ""
    settings: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Any, context: str = "environment") -> "Environment":
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise TraceError(f"{context}: must be an object")
        model = data.get("model", "")
        if not isinstance(model, str):
            raise TraceError(f"{context}: 'model' must be a string")
        tools = data.get("tools", [])
        if not isinstance(tools, list) or not all(
            isinstance(item, str) for item in tools
        ):
            raise TraceError(f"{context}: 'tools' must be an array of strings")
        schema_digest = data.get("tool_schema_digest", "")
        if not isinstance(schema_digest, str):
            raise TraceError(f"{context}: 'tool_schema_digest' must be a string")
        sandbox = data.get("sandbox", "")
        if not isinstance(sandbox, str):
            raise TraceError(f"{context}: 'sandbox' must be a string")
        settings = data.get("settings", {})
        if not isinstance(settings, dict):
            raise TraceError(f"{context}: 'settings' must be an object")
        return cls(
            model=model,
            tools=tuple(sorted(tools)),
            tool_schema_digest=schema_digest,
            sandbox=sandbox,
            settings=settings,
        )

    def digest(self) -> str:
        """Stable identity for this execution context."""
        return _digest(
            {
                "model": self.model,
                "tools": list(self.tools),
                "tool_schema_digest": self.tool_schema_digest,
                "sandbox": self.sandbox,
                "settings": self.settings,
            }
        )

    def as_dict(self) -> dict:
        return {
            "model": self.model,
            "tools": list(self.tools),
            "tool_schema_digest": self.tool_schema_digest,
            "sandbox": self.sandbox,
            "settings": dict(self.settings),
            "digest": self.digest(),
        }

    def describe(self) -> str:
        parts = [self.model or "unspecified-model"]
        if self.tools:
            parts.append(f"{len(self.tools)} tool(s)")
        if self.sandbox:
            parts.append(f"sandbox {self.sandbox}")
        return ", ".join(parts)


def tool_schema_digest(schemas: Any) -> str:
    """Digest a tool-schema collection so schema drift invalidates replays."""
    return _digest(schemas)


def episodes_from_record(
    record: dict, context: str, version: int = TRANSCRIPT_VERSION
) -> List[Episode]:
    """Read the episodes out of one transcript record.

    The record forms are **version-specific**, not a menu. v1 records
    carry ``output`` (one draw) or ``samples`` (repeated draws) as
    strings; v2 records carry ``episodes``. Inferring the version from
    whichever keys happen to be present is what let a file declare
    ``version: 2`` — and so claim the v2 bindings — while carrying v1
    records that have none of them.
    """
    present = [key for key in ("output", "samples", "episodes") if key in record]
    if not present:
        raise TraceError(
            f"{context} declares none of 'output', 'samples', or 'episodes'"
        )
    if version >= 2 and "episodes" not in record:
        raise TraceError(
            f"{context} is in a version-{version} transcript but records "
            f"{sorted(present)} instead of 'episodes'; v1 record forms carry "
            "none of the bindings v2 requires, so declare version 1 or "
            "re-record"
        )
    if version < 2 and "episodes" in record:
        raise TraceError(
            f"{context} carries 'episodes' in a version-{version} transcript; "
            "declare version 2"
        )
    if "episodes" in record and len(present) > 1:
        raise TraceError(
            f"{context} mixes 'episodes' with {sorted(set(present) - {'episodes'})}; "
            "a record records either text draws or episodes, not both"
        )
    if "episodes" in record:
        raw = record["episodes"]
        if not isinstance(raw, list) or not raw:
            raise TraceError(f"{context}: 'episodes' must be a non-empty array")
        return [
            Episode.from_dict(item, f"{context} episode {index}")
            for index, item in enumerate(raw)
        ]
    if "samples" in record:
        raw = record["samples"]
        if not isinstance(raw, list) or not raw:
            raise TraceError(f"{context}: 'samples' must be a non-empty array")
        if not all(isinstance(item, str) for item in raw):
            raise TraceError(f"{context}: 'samples' must contain only strings")
        # v1 allowed a redundant 'output' alongside 'samples' as long as
        # the two agreed; a disagreement is ambiguous and stays fatal.
        if "output" in record and record["output"] not in raw:
            raise TraceError(
                f"{context} declares both 'output' and 'samples' and they "
                "disagree; keep one"
            )
        return [episode_from_text(item) for item in raw]
    value = record["output"]
    if not isinstance(value, str):
        raise TraceError(f"{context}: 'output' must be a string")
    return [episode_from_text(value)]
