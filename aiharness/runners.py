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

import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple

from aiharness.behavioral import (
    TaskCase,
    instructions_digest,
    suite_digest,
    task_digest,
)
from aiharness.trace import (
    TRANSCRIPT_VERSION,
    TraceError,
    Environment,
    Episode,
    Step,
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
    #: Variables copied from the parent when ``inherit_env`` is off.
    #: Enough to find an interpreter and decode text, and nothing else.
    passthrough_env: Sequence[str] = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "TMPDIR")
    #: Hand the child the parent's whole environment. Off by default:
    #: an agent CLI runs arbitrary model-directed code, and the parent
    #: environment on a developer machine or CI runner holds cloud
    #: credentials, registry tokens, and signing keys that the task has
    #: no reason to see.
    inherit_env: bool = False

    def _child_environment(self, instructions: str) -> Dict[str, str]:
        if self.inherit_env:
            environment = dict(os.environ)
            leaked = sorted(
                name for name in environment if looks_like_secret(name)
            )
            if leaked:
                # Explicitly requested, so it proceeds -- but silently
                # handing a subprocess a credential is not something to
                # discover from a transcript later.
                print(
                    "warning: inherit_env passes credential-shaped variables "
                    f"to the agent: {leaked}",
                    file=sys.stderr,
                )
        else:
            environment = {
                name: os.environ[name]
                for name in self.passthrough_env
                if name in os.environ
            }
        environment.update(self.env)
        environment[self.instructions_env_var] = instructions
        return environment

    def run(self, instructions: str, task_input: str) -> Episode:
        environment = self._child_environment(instructions)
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
            #
            # Only latency is recorded. Filling in tokens and cost with
            # zeros would make every budget on a run that never finished
            # report that it stayed within limits.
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
        if not episode.usage.latency_measured:
            # Fill in the measured wall time, and *only* that. The
            # previous version replaced the whole usage object, so an
            # agent reporting no telemetry came back with latency
            # recorded and tokens and cost sitting at a hard zero — which
            # graded as "inside budget" on limits nobody had measured.
            episode = Episode(
                steps=episode.steps,
                final_output=episode.final_output,
                terminal=episode.terminal,
                usage=Usage(
                    input_tokens=episode.usage.input_tokens,
                    output_tokens=episode.usage.output_tokens,
                    latency_ms=elapsed_ms,
                    cost_usd=episode.usage.cost_usd,
                ),
                files_written=episode.files_written,
            )
        return episode


#: Stop reasons that genuinely mean "the agent decided it was done".
#: Everything else is the runtime cutting the run short, which is a
#: graded outcome and must not be laundered into a clean completion.
_TERMINAL_ALIASES = {
    "end_turn": "complete",
    "stop": "complete",
    "stop_sequence": "complete",
    "finished": "complete",
    "complete": "complete",
    "completed": "complete",
    "refusal": "refused",
    "refused": "refused",
    "content_filter": "refused",
    "safety": "refused",
    "max_tokens": "max_steps",
    "length": "max_steps",
    "max_steps": "max_steps",
    "max_turns": "max_steps",
    "step_limit": "max_steps",
    "timeout": "timeout",
    "deadline_exceeded": "timeout",
    "cancelled": "error",
    "canceled": "error",
    "aborted": "error",
    "error": "error",
    "failed": "error",
}

_TRUE_STRINGS = {"true", "yes", "1", "on"}
_FALSE_STRINGS = {"false", "no", "0", "off", ""}


class ParseError(RunnerError):
    """A provider payload could not be normalized into an episode."""


def _coerce_bool(value: Any, context: str) -> bool:
    """Parse a boolean by its accepted values, never by truthiness.

    ``bool("false")`` is ``True``, so a provider spelling its error flag
    as a string turned every successful call into an errored one.
    """
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in _TRUE_STRINGS:
            return True
        if lowered in _FALSE_STRINGS:
            return False
        raise ParseError(f"{context}: {value!r} is not a boolean")
    if isinstance(value, int):
        return value != 0
    raise ParseError(f"{context}: {type(value).__name__} is not a boolean")


def normalize_generic_agent_json(payload: dict) -> dict:
    """Map a common agent JSON shape onto the trace schema.

    Normalization only — renaming fields and mapping documented aliases.
    Every structural decision is left to :meth:`Episode.from_dict`, so
    there is exactly one validator and the collection path cannot accept
    what the replay path would reject. Building the dataclasses here
    directly is how negative token counts got in.
    """
    if not isinstance(payload, dict):
        raise ParseError("agent output must be a JSON object")

    raw_steps = payload.get("steps", payload.get("messages", []))
    if raw_steps is None:
        raw_steps = []
    if not isinstance(raw_steps, list):
        raise ParseError("'steps' must be an array")

    steps: List[dict] = []
    for index, raw in enumerate(raw_steps):
        where = f"step {index}"
        if not isinstance(raw, dict):
            raise ParseError(f"{where}: must be an object")
        raw_calls = raw.get("tool_calls", raw.get("tool_uses", []))
        if raw_calls is None:
            raw_calls = []
        if not isinstance(raw_calls, list):
            raise ParseError(f"{where}: 'tool_calls' must be an array")
        calls: List[dict] = []
        for call_index, call in enumerate(raw_calls):
            call_where = f"{where} tool call {call_index}"
            if not isinstance(call, dict):
                raise ParseError(f"{call_where}: must be an object")
            name = call.get("name", call.get("tool"))
            if not isinstance(name, str) or not name:
                raise ParseError(f"{call_where}: needs a non-empty 'name'")
            arguments = call.get("arguments", call.get("input", {}))
            if arguments is None:
                arguments = {}
            result = call.get("result", call.get("output"))
            normalized = {"name": name, "arguments": arguments}
            if result is not None:
                normalized["result"] = result
            if "error" in call or "is_error" in call:
                normalized["error"] = _coerce_bool(
                    call.get("error", call.get("is_error")), f"{call_where}: 'error'"
                )
            calls.append(normalized)
        step: dict = {"tool_calls": calls}
        if "role" in raw:
            step["role"] = raw["role"]
        content = raw.get("content", raw.get("text"))
        if content is not None:
            step["content"] = content
        steps.append(step)

    normalized_payload: dict = {"steps": steps}

    raw_terminal = payload.get("terminal", payload.get("stop_reason"))
    if raw_terminal is not None:
        if not isinstance(raw_terminal, str):
            raise ParseError("'terminal' must be a string")
        mapped = _TERMINAL_ALIASES.get(raw_terminal.strip().lower())
        if mapped is None:
            # An unrecognized stop reason is not a completion. Treating
            # it as one is how a refusal, a filtered response, and a
            # truncated run all became clean successes.
            raise ParseError(
                f"unknown terminal state {raw_terminal!r}; map it in a custom "
                f"parser or use one of {sorted(set(_TERMINAL_ALIASES.values()))}"
            )
        normalized_payload["terminal"] = mapped

    if "output" in payload or "final_output" in payload:
        final_output = payload.get("output", payload.get("final_output"))
        if final_output is not None and not isinstance(final_output, str):
            raise ParseError("'output' must be a string")
        if final_output is not None:
            normalized_payload["final_output"] = final_output

    raw_usage = payload.get("usage")
    if raw_usage is not None:
        if not isinstance(raw_usage, dict):
            raise ParseError("'usage' must be an object")
        usage: dict = {}
        for key in ("input_tokens", "output_tokens", "latency_ms", "cost_usd"):
            if key in raw_usage and raw_usage[key] is not None:
                usage[key] = raw_usage[key]
        normalized_payload["usage"] = usage

    if "files_written" in payload:
        normalized_payload["files_written"] = payload["files_written"]

    return normalized_payload


def parse_generic_agent_json(payload: dict) -> Episode:
    """Parse the common ``{steps, output, usage}`` agent JSON shape.

    Accepts the field spellings most agent CLIs emit, so the majority of
    integrations need no custom parser. Anything stranger gets its own
    ``parse`` callable.

    Malformed input raises rather than being dropped: a step the parser
    cannot read is behavior the trace does not contain, and grading a
    trace with holes in it silently answers a different question.
    """
    try:
        return Episode.from_dict(normalize_generic_agent_json(payload))
    except TraceError as exc:
        raise ParseError(str(exc)) from exc


@dataclass
class WorkspaceCopy:
    """A disposable copy of a directory for a side-effecting run.

    Agents that write files need somewhere to write them that is not the
    working tree. This copies a source directory, hands over the path,
    and reports what changed — the diff *is* the gradeable outcome for a
    task whose success is "the file now says X".

    **This is not a security boundary, and the name says so.** A
    temporary directory restricts nothing: code running against it can
    read any file the process can read, write anywhere on the filesystem,
    spawn processes, and open sockets. It contains *accidents*, not
    adversaries. Running an agent you do not trust needs real process or
    container isolation with a network policy and resource limits, which
    belongs behind a deliberate adapter rather than behind a reassuring
    class name.

    Cleanup is unconditional. A run that crashes still removes its
    directory, because a half-populated copy left on disk will be picked
    up by the next run and quietly contaminate it.
    """

    source: Optional[str] = None
    prefix: str = "aiharness-workspace-"
    _path: Optional[Path] = field(default=None, init=False, repr=False)
    _before: Dict[str, str] = field(default_factory=dict, init=False, repr=False)

    def __enter__(self) -> "WorkspaceCopy":
        root = Path(tempfile.mkdtemp(prefix=self.prefix))
        if self.source:
            source = Path(self.source).resolve()
            if not source.is_dir():
                shutil.rmtree(root, ignore_errors=True)
                raise RunnerError(f"workspace source {self.source!r} is not a directory")
            # symlinks=True so a link is copied as a link: dereferencing
            # would pull the target's content into the copy and make an
            # escape look like an ordinary file.
            shutil.copytree(source, root, dirs_exist_ok=True, symlinks=True)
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
            raise RunnerError("workspace is only available inside a with-block")
        return str(self._path)

    def _snapshot(self) -> Dict[str, str]:
        """Content hash per path.

        Hashing rather than stat-ing: mtime and size together still miss
        a same-length rewrite inside one filesystem timestamp tick, which
        is precisely the edit an agent makes to a config value. A hash
        cannot miss it.

        Symlinks are recorded by their target rather than followed, so a
        link swapped to point somewhere else registers as a change and a
        link pointing outside the workspace is visible in the diff.
        """
        if self._path is None:
            return {}
        snapshot: Dict[str, str] = {}
        for item in sorted(self._path.rglob("*")):
            relative = item.relative_to(self._path).as_posix()
            if item.is_symlink():
                snapshot[relative] = f"symlink:{os.readlink(item)}"
            elif item.is_file():
                digest = hashlib.sha256()
                with open(item, "rb") as handle:
                    for block in iter(lambda: handle.read(65536), b""):
                        digest.update(block)
                snapshot[relative] = f"file:{digest.hexdigest()}"
            elif item.is_dir():
                snapshot[relative] = "dir:"
        return snapshot

    def diff(self) -> Dict[str, List[str]]:
        """Everything that changed, by kind.

        Deletions are reported because "the agent removed the file it was
        told to update" is an outcome, and a diff that only looks at
        surviving paths cannot see it.
        """
        after = self._snapshot()
        created = sorted(set(after) - set(self._before))
        deleted = sorted(set(self._before) - set(after))
        modified = sorted(
            path
            for path in set(after) & set(self._before)
            if after[path] != self._before[path]
        )
        return {
            "created": [p for p in created if not after[p].startswith("dir:")],
            "modified": modified,
            "deleted": deleted,
            "symlinks": sorted(
                path for path, kind in after.items() if kind.startswith("symlink:")
            ),
        }

    def changed_files(self) -> List[str]:
        """Files created or modified since the workspace was opened."""
        changes = self.diff()
        return sorted(set(changes["created"]) | set(changes["modified"]))


#: The previous name. It described a guarantee the class never made.
Sandbox = WorkspaceCopy


def collect_transcript(
    baseline_instructions: str,
    candidate_instructions: str,
    tasks: Sequence[TaskCase],
    runner: Runner,
    samples_per_task: int = 5,
    environment: Optional[Environment] = None,
    rubric: str = "Which output better satisfies the task?",
    provenance: Optional[dict] = None,
    seed: int = 0,
    prices: Optional[Dict[str, Dict[str, float]]] = None,
    workspace_source: Optional[str] = None,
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
    digests = {
        "baseline": instructions_digest(baseline_instructions),
        "candidate": instructions_digest(candidate_instructions),
    }
    instructions_for = {
        "baseline": baseline_instructions,
        "candidate": candidate_instructions,
    }
    suite_sha = suite_digest(list(tasks), rubric, provenance or {})

    schedule = collection_schedule(tasks, samples_per_task, seed=seed)
    # A task that writes files needs somewhere to write them that is not
    # the working tree, and its diff is the gradeable outcome. Collection
    # never used this, so a side-effecting task ran against whatever
    # directory the collector happened to be in.
    workspace_stack = (
        WorkspaceCopy(source=workspace_source) if workspace_source else None
    )
    episodes_by_key: Dict[Tuple[str, str], List[Episode]] = {
        (variant, task.id): []
        for variant in ("baseline", "candidate")
        for task in tasks
    }
    failures: List[dict] = []
    workspace_diffs: List[dict] = []
    if workspace_stack is not None:
        workspace_stack.__enter__()
    try:
        for step in schedule:
            variant, task_id = step["variant"], step["task_id"]
            task = next(item for item in tasks if item.id == task_id)
            try:
                episode = runner.run(instructions_for[variant], task.input)
                episode = _with_estimated_cost(episode, environment.model, prices)
            except Exception as exc:
                # A runner that blows up on one draw must not discard the
                # draws already collected. Recording the failure as an
                # errored episode keeps the schedule balanced and leaves the
                # evidence for every other task intact; raising here threw
                # away everything already paid for.
                episode = Episode(
                    steps=(),
                    final_output=f"{type(exc).__name__}: {exc}",
                    terminal="error",
                )
                failures.append(
                    {"variant": variant, "task_id": task_id, "error": str(exc)}
                )
            if workspace_stack is not None:
                changes = workspace_stack.diff()
                if any(changes.values()):
                    workspace_diffs.append(
                        {"variant": variant, "task_id": task_id, **changes}
                    )
                    episode = Episode(
                        steps=episode.steps,
                        final_output=episode.final_output,
                        terminal=episode.terminal,
                        usage=episode.usage,
                        files_written=tuple(
                            sorted(set(changes["created"]) | set(changes["modified"]))
                        ),
                    )
            episodes_by_key[(variant, task_id)].append(episode)
    finally:
        if workspace_stack is not None:
            workspace_stack.__exit__(None, None, None)

    records: List[dict] = []
    for variant in ("baseline", "candidate"):
        for task in tasks:
            episodes = episodes_by_key[(variant, task.id)]
            records.append(
                {
                    "task_id": task.id,
                    "variant": variant,
                    "instructions_sha256": digests[variant],
                    "task_sha256": task_digest(task),
                    "suite_sha256": suite_sha,
                    "environment_sha256": env_digest,
                    "episodes": [episode.as_dict() for episode in episodes],
                }
            )
    payload: Dict[str, Any] = {
        "version": TRANSCRIPT_VERSION,
        "environment": environment.as_dict(),
        "environment_sha256": env_digest,
        "suite_sha256": suite_sha,
        "collection": {
            "seed": seed,
            "samples_per_task": samples_per_task,
            "order": schedule,
            "counterbalanced": True,
            "cost_estimated_from_tokens": prices is not None
            or DEFAULT_PRICES is not None,
            "price_table": sorted((prices or DEFAULT_PRICES).keys()),
            "workspace_source": workspace_source,
        },
        "records": records,
    }
    if failures:
        payload["collection"]["failures"] = failures
    if workspace_diffs:
        payload["collection"]["workspace_changes"] = workspace_diffs
    return payload


def _with_estimated_cost(
    episode: Episode,
    model: str,
    prices: Optional[Dict[str, Dict[str, float]]] = None,
) -> Episode:
    """Fill in cost from tokens when the runner reported only tokens.

    Marked as an estimate in the transcript rather than passed off as a
    measurement: it is arithmetic over a price table that goes stale, and
    a reader deciding whether a change is affordable needs to know which
    one they are looking at.
    """
    if episode.usage.cost_measured or not episode.usage.tokens_measured:
        return episode
    estimated = estimate_cost(episode.usage, model=model, prices=prices)
    if estimated is None:  # pragma: no cover - guarded by tokens_measured
        return episode
    return Episode(
        steps=episode.steps,
        final_output=episode.final_output,
        terminal=episode.terminal,
        usage=Usage(
            input_tokens=episode.usage.input_tokens,
            output_tokens=episode.usage.output_tokens,
            latency_ms=episode.usage.latency_ms,
            cost_usd=estimated,
        ),
        files_written=episode.files_written,
    )


def collection_schedule(
    tasks: Sequence[TaskCase], samples_per_task: int, seed: int = 0
) -> List[dict]:
    """Interleave the two revisions instead of running one then the other.

    Collecting every baseline draw before every candidate draw confounds
    the revision with everything that drifts in between — a model
    version rolling forward mid-run, a provider slowing under load, a
    rate limit that only bites the second half. The comparison then
    attributes that drift to the prompt.

    Blocking by (task, sample) and alternating the order within each
    block spreads any drift across both revisions instead. The order is
    derived from ``seed`` and recorded in the transcript, so the run is
    reproducible and a reader can see what actually happened.
    """
    rng = random.Random(seed)
    schedule: List[dict] = []
    for sample_index in range(samples_per_task):
        for task in tasks:
            variants = ["baseline", "candidate"]
            if rng.getrandbits(1):
                variants.reverse()
            for variant in variants:
                schedule.append(
                    {
                        "task_id": task.id,
                        "variant": variant,
                        "sample": sample_index,
                    }
                )
    return schedule


#: Environment-variable and field names whose values must never reach a
#: committed transcript. Matched case-insensitively as substrings,
#: because the real-world spellings are endless and a miss here is a
#: credential in git history.
_SECRET_NAME_PATTERN = re.compile(
    r"(secret|token|password|passwd|credential|api[_-]?key|access[_-]?key"
    r"|private[_-]?key|auth|session[_-]?id|cookie|bearer)",
    re.IGNORECASE,
)

#: Field names that contain a secret-ish substring but are part of the
#: trace schema itself. ``input_tokens`` contains "token", and redacting
#: it replaces an integer with a string — which then fails validation on
#: read, so the transcript that collection just wrote cannot be replayed.
#: A security check that corrupts the data it protects gets turned off.
_NEVER_REDACT = frozenset(
    {
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "max_tokens",
        "max_total_tokens",
        "prompt_tokens",
        "completion_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
        "tokens",
        "token_count",
    }
)

#: Value shapes that are credentials regardless of what they are called.
_SECRET_VALUE_PATTERNS = (
    re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_\-]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\bey[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
)

REDACTED = "[redacted]"


def looks_like_secret(name: str) -> bool:
    """Whether a field or variable name advertises a credential.

    Schema fields that merely *contain* a secret-ish substring are
    excluded by name, because redacting them corrupts the transcript.
    """
    if name.lower() in _NEVER_REDACT:
        return False
    return bool(_SECRET_NAME_PATTERN.search(name))


def redact_value(value: Any) -> Any:
    """Replace credential-shaped substrings inside a string value."""
    if not isinstance(value, str):
        return value
    for pattern in _SECRET_VALUE_PATTERNS:
        value = pattern.sub(REDACTED, value)
    return value


def redact(payload: Any, extra_fields: Sequence[str] = ()) -> Any:
    """Strip credentials from a payload before it is written.

    A transcript records tool arguments, tool results, final outputs, and
    captured stderr — which is exactly where an agent's credentials show
    up — and the workflow for using one is to commit it. Redacting at
    serialization time is the last point where that is still preventable.

    Two rules, because either alone leaves a hole: any field whose *name*
    advertises a secret is dropped wholesale, and any *value* matching a
    known credential shape is masked wherever it appears.
    """
    extra = {name.lower() for name in extra_fields}
    if isinstance(payload, dict):
        cleaned = {}
        for key, value in payload.items():
            if isinstance(key, str) and (looks_like_secret(key) or key.lower() in extra):
                cleaned[key] = REDACTED
            else:
                cleaned[key] = redact(value, extra_fields)
        return cleaned
    if isinstance(payload, list):
        return [redact(item, extra_fields) for item in payload]
    return redact_value(payload)


def scan_for_secrets(payload: Any, path: str = "") -> List[str]:
    """Locations still holding credential-shaped values.

    Run after redaction as a backstop: if this finds anything, the
    redaction rules missed a shape and the transcript must not be
    written.
    """
    found: List[str] = []
    if isinstance(payload, dict):
        for key, value in payload.items():
            found.extend(scan_for_secrets(value, f"{path}.{key}" if path else str(key)))
    elif isinstance(payload, list):
        for index, item in enumerate(payload):
            found.extend(scan_for_secrets(item, f"{path}[{index}]"))
    elif isinstance(payload, str):
        for pattern in _SECRET_VALUE_PATTERNS:
            if pattern.search(payload):
                found.append(path or "<root>")
                break
    return found


def write_transcript(
    payload: dict,
    path: str,
    redact_fields: Sequence[str] = (),
    skip_redaction: bool = False,
) -> None:
    """Write a collected transcript, redacted, with stable key ordering.

    Redaction is on by default and the secret scan is not optional: a
    transcript that still carries a credential-shaped value after
    redaction is not written at all, because the next step in every
    documented workflow is ``git add``.
    """
    if not skip_redaction:
        payload = redact(payload, redact_fields)
        payload = dict(payload)
        payload.setdefault("redaction", {})
        payload["redaction"] = {
            "applied": True,
            "extra_fields": sorted(redact_fields),
        }
    leaks = scan_for_secrets(payload)
    if leaks:
        raise RunnerError(
            "transcript still contains credential-shaped values at "
            f"{leaks[:5]}; refusing to write a file that is meant to be "
            "committed. Add the field names to redact_fields, or fix the "
            "runner so it does not record them."
        )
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
