"""Transcript collection: the seam where a real model is called.

Everything else in this package is deterministic and network-free, and
that is the property worth protecting: CI can replay a committed
transcript on any machine, offline, and get byte-identical results. This
module is where that guarantee is *deliberately* broken, exactly once,
under the caller's control.

The split:

- ``aiharness`` — replay only, no network, no provider dependency;
- ``aiharness[runners]`` — this module, used to *produce* transcripts.

Nothing in the core imports this module. A runner is an object with a
``run(instructions, task_input) -> Episode`` method; the harness ships
adapters for a subprocess-based agent and a plain callable, and anything
else conforming to that shape works without registration.

Collection writes a transcript, which is then committed and replayed.
That order matters: an evaluation that calls a model at gate time is one
whose results cannot be reproduced by the reviewer reading the pull
request.

Sandboxing is here rather than in the core for the same reason. Running
an agent that writes files needs isolation and cleanup, which are
side-effecting operations a replay never performs.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple

from aiharness.behavioral import TaskCase, instructions_digest
from aiharness.trace import (
    TRANSCRIPT_VERSION,
    Environment,
    Episode,
    Step,
    ToolCall,
    Usage,
    episode_from_text,
)


class RunnerError(RuntimeError):
    """A runner failed to produce a usable episode."""


class Runner(Protocol):
    """Anything that can turn instructions plus a task into an episode."""

    def run(self, instructions: str, task_input: str) -> Episode:  # pragma: no cover
        ...


@dataclass
class CallableRunner:
    """Wrap a plain function as a runner.

    The escape hatch for orchestrators that already have a model client:
    supply ``fn(instructions, task_input)`` returning a string or an
    ``Episode`` and the collection machinery works unchanged.
    """

    fn: Callable[[str, str], Any]

    def run(self, instructions: str, task_input: str) -> Episode:
        result = self.fn(instructions, task_input)
        if isinstance(result, Episode):
            return result
        if isinstance(result, str):
            return episode_from_text(result)
        raise RunnerError(
            f"runner returned {type(result).__name__}; expected str or Episode"
        )


@dataclass
class SubprocessRunner:
    """Drive an agent CLI that emits JSON on stdout.

    Built for the common headless shape: a command that takes the task on
    stdin (or via a placeholder argument) and prints a JSON object
    describing what it did. ``parse`` maps that object onto an
    ``Episode``, so adapting a new CLI means writing one function rather
    than a new runner.

    The instructions are passed through the environment rather than the
    command line: instruction files are large, and argv limits are a
    silent truncation risk rather than a loud failure.
    """

    command: Sequence[str]
    parse: Callable[[dict], Episode]
    timeout_seconds: int = 600
    instructions_env_var: str = "AIHARNESS_INSTRUCTIONS"
    cwd: Optional[str] = None
    env: Dict[str, str] = field(default_factory=dict)

    def run(self, instructions: str, task_input: str) -> Episode:
        environment = dict(os.environ)
        environment.update(self.env)
        environment[self.instructions_env_var] = instructions
        started = time.monotonic()
        try:
            completed = subprocess.run(
                list(self.command),
                input=task_input,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                cwd=self.cwd,
                env=environment,
                check=False,
            )
        except subprocess.TimeoutExpired:
            # A timeout is a graded outcome, not an infrastructure error:
            # an agent that never terminates has told you something.
            return Episode(
                steps=(),
                final_output="",
                terminal="timeout",
                usage=Usage(latency_ms=int(self.timeout_seconds * 1000)),
            )
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if completed.returncode != 0:
            return Episode(
                steps=(Step(role="assistant", content=completed.stderr.strip()),),
                final_output=completed.stderr.strip(),
                terminal="error",
                usage=Usage(latency_ms=elapsed_ms),
            )
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise RunnerError(
                f"runner emitted output that is not JSON: {exc}"
            ) from exc
        if not isinstance(payload, dict):
            raise RunnerError("runner output must be a JSON object")
        episode = self.parse(payload)
        if not isinstance(episode, Episode):
            raise RunnerError("parse() must return an Episode")
        if not episode.usage.recorded:
            # Preserve the measured wall time when the agent reported no
            # usage of its own, so latency budgets stay gradeable.
            episode = Episode(
                steps=episode.steps,
                final_output=episode.final_output,
                terminal=episode.terminal,
                usage=Usage(latency_ms=elapsed_ms),
                files_written=episode.files_written,
            )
        return episode


def parse_generic_agent_json(payload: dict) -> Episode:
    """Parse the common ``{steps, output, usage}`` agent JSON shape.

    Accepts the field spellings most agent CLIs emit, so the majority of
    integrations need no custom parser. Anything stranger gets its own
    ``parse`` callable.
    """
    steps: List[Step] = []
    for raw in payload.get("steps", payload.get("messages", [])) or []:
        if not isinstance(raw, dict):
            continue
        calls = []
        for call in raw.get("tool_calls", raw.get("tool_uses", [])) or []:
            if not isinstance(call, dict):
                continue
            name = call.get("name") or call.get("tool")
            if not isinstance(name, str) or not name:
                continue
            arguments = call.get("arguments", call.get("input", {}))
            result = call.get("result", call.get("output"))
            calls.append(
                ToolCall(
                    name=name,
                    arguments=arguments if isinstance(arguments, dict) else {},
                    result=result if isinstance(result, str) else None,
                    error=bool(call.get("error", call.get("is_error", False))),
                )
            )
        role = raw.get("role", "assistant")
        content = raw.get("content", raw.get("text", ""))
        steps.append(
            Step(
                role=role if role in ("assistant", "tool", "user", "system") else "assistant",
                content=content if isinstance(content, str) else "",
                tool_calls=tuple(calls),
            )
        )
    raw_usage = payload.get("usage", {})
    usage = Usage(
        input_tokens=int(raw_usage.get("input_tokens", 0) or 0),
        output_tokens=int(raw_usage.get("output_tokens", 0) or 0),
        latency_ms=int(raw_usage.get("latency_ms", 0) or 0),
        cost_usd=float(raw_usage.get("cost_usd", 0.0) or 0.0),
    )
    terminal = payload.get("terminal", payload.get("stop_reason", "complete"))
    if terminal in ("end_turn", "stop", "finished"):
        terminal = "complete"
    if terminal not in ("complete", "max_steps", "error", "timeout", "refused"):
        terminal = "complete"
    files = payload.get("files_written", [])
    return Episode(
        steps=tuple(steps),
        final_output=str(payload.get("output", payload.get("final_output", ""))),
        terminal=terminal,
        usage=usage,
        files_written=tuple(item for item in files if isinstance(item, str)),
    )


@dataclass
class Sandbox:
    """A disposable copy of a directory for a side-effecting run.

    Agents that write files need somewhere to write them that is not the
    working tree. The sandbox copies a source directory, hands over the
    path, and reports what changed — the diff *is* the gradeable
    outcome for a task whose success is "the file now says X".

    Cleanup is unconditional. A run that crashes still removes its
    directory, because a half-populated sandbox left on disk will be
    picked up by the next run and quietly contaminate it.
    """

    source: Optional[str] = None
    prefix: str = "aiharness-sandbox-"
    _path: Optional[Path] = field(default=None, init=False, repr=False)
    _before: Dict[str, Tuple[float, int]] = field(
        default_factory=dict, init=False, repr=False
    )

    def __enter__(self) -> "Sandbox":
        root = Path(tempfile.mkdtemp(prefix=self.prefix))
        if self.source:
            source = Path(self.source).resolve()
            if not source.is_dir():
                shutil.rmtree(root, ignore_errors=True)
                raise RunnerError(f"sandbox source {self.source!r} is not a directory")
            # dirs_exist_ok because mkdtemp already created the target.
            shutil.copytree(source, root, dirs_exist_ok=True)
        self._path = root
        self._before = self._snapshot()
        return self

    def __exit__(self, *_exc) -> None:
        if self._path is not None:
            shutil.rmtree(self._path, ignore_errors=True)
        self._path = None

    @property
    def path(self) -> str:
        if self._path is None:
            raise RunnerError("sandbox is only available inside a with-block")
        return str(self._path)

    def _snapshot(self) -> Dict[str, Tuple[float, int]]:
        """Modification time and size per file.

        Size alongside mtime because a same-second rewrite of different
        length is exactly the edit an agent makes, and mtime granularity
        would miss it.
        """
        if self._path is None:
            return {}
        snapshot: Dict[str, Tuple[float, int]] = {}
        for item in self._path.rglob("*"):
            if item.is_file():
                stat = item.stat()
                snapshot[item.relative_to(self._path).as_posix()] = (
                    stat.st_mtime,
                    stat.st_size,
                )
        return snapshot

    def changed_files(self) -> List[str]:
        """Files created or modified since the sandbox was opened."""
        after = self._snapshot()
        return sorted(
            path
            for path, signature in after.items()
            if self._before.get(path) != signature
        )


def collect_transcript(
    baseline_instructions: str,
    candidate_instructions: str,
    tasks: Sequence[TaskCase],
    runner: Runner,
    samples_per_task: int = 5,
    environment: Optional[Environment] = None,
) -> dict:
    """Run both revisions over every task and build a v2 transcript.

    ``samples_per_task`` defaults to 5 rather than 1 deliberately. One
    draw per task records a single realization of a stochastic process,
    and no analysis afterwards recovers the variance that was never
    recorded — the resulting transcript can describe what happened but
    supports no inference about a rerun.

    The returned payload is ready to write and commit; it is not
    evaluated here, because collection and grading happening in one step
    is what makes an evaluation unreproducible.
    """
    if samples_per_task < 1:
        raise ValueError("samples_per_task must be at least 1")
    if not tasks:
        raise ValueError("collection requires at least one task")

    environment = environment or Environment()
    env_digest = environment.digest()
    records: List[dict] = []
    for variant, instructions in (
        ("baseline", baseline_instructions),
        ("candidate", candidate_instructions),
    ):
        digest = instructions_digest(instructions)
        for task in tasks:
            episodes = [
                runner.run(instructions, task.input)
                for _ in range(samples_per_task)
            ]
            records.append(
                {
                    "task_id": task.id,
                    "variant": variant,
                    "instructions_sha256": digest,
                    "environment_sha256": env_digest,
                    "episodes": [episode.as_dict() for episode in episodes],
                }
            )
    return {
        "version": TRANSCRIPT_VERSION,
        "environment": environment.as_dict(),
        "records": records,
    }


def write_transcript(payload: dict, path: str) -> None:
    """Write a collected transcript with stable key ordering."""
    Path(path).write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


#: Published per-million-token prices, as a starting point for cost
#: accounting when a runner does not report cost itself. Prices change;
#: a caller that needs accuracy passes its own table.
DEFAULT_PRICES: Dict[str, Dict[str, float]] = {
    "default": {"input": 3.0, "output": 15.0},
}


def estimate_cost(
    usage: Usage,
    model: str = "default",
    prices: Optional[Dict[str, Dict[str, float]]] = None,
) -> Optional[float]:
    """Estimate USD cost from token counts, or ``None`` if unmeasured.

    Used only when a runner reports tokens but not cost. A runner that
    reports its own cost is always preferred — this is arithmetic over a
    price table that goes stale, not a measurement.

    Returns ``None`` rather than ``0.0`` when no token count was
    recorded. Zero is what a free turn costs; an unmetered turn costs an
    unknown amount, and a budget must not pass on the difference.
    """
    if not usage.tokens_measured:
        return None
    table = prices or DEFAULT_PRICES
    rates = table.get(model, table.get("default", {"input": 0.0, "output": 0.0}))
    return (
        (usage.input_tokens or 0) * rates.get("input", 0.0)
        + (usage.output_tokens or 0) * rates.get("output", 0.0)
    ) / 1_000_000
