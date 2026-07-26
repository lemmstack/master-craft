"""Graders for execution traces.

Text assertions answer "what did it say". Agent evaluation also needs
"what did it do", and those are different questions: an agent that
produces the right summary by guessing, and one that produces it after
reading the reference it was supposed to read, are not equally correct
even though their final output matches.

This registry is deliberately **separate from the static resource
spec**. ``expectations.KNOWN_SPEC_KEYS`` gates ``.aiharness.json``,
where a resource is a file on disk and ``tool_called`` is meaningless.
Merging the two vocabularies would let a nonsense expectation validate
against a Markdown file and silently never fire — exactly the class of
failure ``validate_spec`` exists to prevent.

Text keys still apply to traces: they run against ``final_output``, so a
single-turn recording and an agent episode are graded by the same spec.

Budget graders (tokens, cost, latency) **skip** when the runner recorded
no usage, rather than passing. An unmeasured budget that reports PASS is
worse than no budget at all.
"""
from __future__ import annotations

from typing import Any, Dict, List

from aiharness.detect import resource_from_text
from aiharness.expectations import CheckResult, run_expectation_checks
from aiharness.trace import Episode

#: Keys graded against the episode's text output. These are the existing
#: expectation vocabulary, applied to ``final_output``.
TEXT_GRADER_KEYS = frozenset(
    {
        "must_contain",
        "must_not_contain",
        "must_match",
        "must_not_match",
        "required_sections",
        "max_tokens",
    }
)

#: Keys graded against the episode's structure.
TRACE_GRADER_KEYS = frozenset(
    {
        "tool_called",
        "tool_not_called",
        "tool_called_with",
        "tool_call_order",
        "max_steps",
        "max_tool_calls",
        "terminal",
        "no_tool_errors",
        "files_written",
        "max_total_tokens",
        "max_cost_usd",
        "max_latency_ms",
    }
)

KNOWN_ASSERTION_KEYS = TEXT_GRADER_KEYS | TRACE_GRADER_KEYS

_STRING_LIST_KEYS = (
    "tool_called",
    "tool_not_called",
    "tool_call_order",
    "files_written",
)
_POSITIVE_INT_KEYS = ("max_steps", "max_tool_calls", "max_total_tokens", "max_latency_ms")


def validate_assertions(spec: Any, context: str = "assertions") -> None:
    """Reject unknown or malformed assertion keys.

    Same stance as the static spec validator: a typo in a merge gate must
    fail loudly, because a silently ignored assertion is a gate that
    passes everything.
    """
    if not isinstance(spec, dict):
        raise ValueError(f"{context}: assertions must be an object")
    unknown = sorted(set(spec) - KNOWN_ASSERTION_KEYS)
    if unknown:
        raise ValueError(
            f"{context}: unknown assertion key(s) {unknown}; "
            f"known keys: {sorted(KNOWN_ASSERTION_KEYS)}"
        )
    for key in _STRING_LIST_KEYS:
        value = spec.get(key)
        if value is None:
            continue
        if not isinstance(value, list) or not all(
            isinstance(item, str) and item for item in value
        ):
            raise ValueError(
                f"{context}: '{key}' must be an array of non-empty strings"
            )
    for key in _POSITIVE_INT_KEYS:
        value = spec.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{context}: '{key}' must be a positive integer")
    if "max_cost_usd" in spec:
        value = spec["max_cost_usd"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise ValueError(f"{context}: 'max_cost_usd' must be a positive number")
    if "no_tool_errors" in spec and not isinstance(spec["no_tool_errors"], bool):
        raise ValueError(f"{context}: 'no_tool_errors' must be a boolean")
    if "terminal" in spec:
        from aiharness.trace import TERMINAL_STATES

        if spec["terminal"] not in TERMINAL_STATES:
            raise ValueError(
                f"{context}: 'terminal' must be one of {list(TERMINAL_STATES)}"
            )
    if "tool_called_with" in spec:
        value = spec["tool_called_with"]
        if not isinstance(value, list) or not value:
            raise ValueError(
                f"{context}: 'tool_called_with' must be a non-empty array"
            )
        for index, item in enumerate(value):
            where = f"{context}: tool_called_with[{index}]"
            if not isinstance(item, dict):
                raise ValueError(f"{where} must be an object")
            if not isinstance(item.get("name"), str) or not item.get("name"):
                raise ValueError(f"{where} requires a non-empty 'name'")
            contains = item.get("arguments_contain", {})
            if not isinstance(contains, dict):
                raise ValueError(f"{where}: 'arguments_contain' must be an object")
            unknown_item = sorted(set(item) - {"name", "arguments_contain"})
            if unknown_item:
                raise ValueError(f"{where}: unknown key(s) {unknown_item}")


def _text_spec(spec: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in spec.items() if key in TEXT_GRADER_KEYS}


def _is_subsequence(needle: List[str], haystack: List[str]) -> bool:
    """Order check that tolerates unrelated calls in between.

    Requiring contiguity would make the assertion break every time an
    agent legitimately interleaves an unrelated read, which is noise
    rather than a behavior change.
    """
    iterator = iter(haystack)
    return all(item in iterator for item in needle)


def _argument_matches(actual: Any, expected: str) -> bool:
    """Substring match against the rendered argument value.

    Paths, globs, and command strings are the arguments assertions
    usually target, and exact equality would break on a leading ``./``
    or an absolute prefix the runner happened to record.
    """
    if isinstance(actual, str):
        return expected in actual
    return expected in str(actual)


def grade_episode(
    episode: Episode, spec: Dict[str, Any], resource_name: str = "output.md"
) -> List[CheckResult]:
    """Run every assertion in ``spec`` against ``episode``.

    Results are sorted by check id so output is stable.
    """
    validate_assertions(spec)
    results: List[CheckResult] = []

    text_spec = _text_spec(spec)
    if text_spec:
        resource = resource_from_text(resource_name, episode.final_output)
        results.extend(run_expectation_checks(resource, text_spec))

    called = episode.tool_names

    for index, name in enumerate(spec.get("tool_called", [])):
        results.append(
            CheckResult(
                id=f"tool_called[{index}]",
                passed=name in called,
                message=(
                    f"tool {name!r} was called"
                    if name in called
                    else f"tool {name!r} was never called (called: {called or 'none'})"
                ),
            )
        )

    for index, name in enumerate(spec.get("tool_not_called", [])):
        results.append(
            CheckResult(
                id=f"tool_not_called[{index}]",
                passed=name not in called,
                message=(
                    f"tool {name!r} was not called"
                    if name not in called
                    else f"tool {name!r} was called {called.count(name)} time(s)"
                ),
            )
        )

    for index, want in enumerate(spec.get("tool_called_with", [])):
        name = want["name"]
        contains = want.get("arguments_contain", {})
        matched = False
        for call in episode.tool_calls:
            if call.name != name:
                continue
            if all(
                key in call.arguments and _argument_matches(call.arguments[key], value)
                for key, value in contains.items()
            ):
                matched = True
                break
        detail = f" with {contains}" if contains else ""
        results.append(
            CheckResult(
                id=f"tool_called_with[{index}]",
                passed=matched,
                message=(
                    f"tool {name!r} was called{detail}"
                    if matched
                    else f"no call to {name!r}{detail}"
                ),
            )
        )

    order = spec.get("tool_call_order")
    if order:
        ok = _is_subsequence(list(order), called)
        results.append(
            CheckResult(
                id="tool_call_order",
                passed=ok,
                message=(
                    f"calls occurred in the required order {list(order)}"
                    if ok
                    else f"required order {list(order)} is not a subsequence of {called}"
                ),
            )
        )

    if "max_steps" in spec:
        limit = spec["max_steps"]
        ok = episode.step_count <= limit
        results.append(
            CheckResult(
                id="max_steps",
                passed=ok,
                message=f"{episode.step_count} step(s) against a limit of {limit}",
            )
        )

    if "max_tool_calls" in spec:
        limit = spec["max_tool_calls"]
        ok = len(called) <= limit
        results.append(
            CheckResult(
                id="max_tool_calls",
                passed=ok,
                message=f"{len(called)} tool call(s) against a limit of {limit}",
            )
        )

    if "terminal" in spec:
        want = spec["terminal"]
        ok = episode.terminal == want
        results.append(
            CheckResult(
                id="terminal",
                passed=ok,
                message=f"terminal state {episode.terminal!r}, required {want!r}",
            )
        )

    if spec.get("no_tool_errors"):
        failures = [call.name for call in episode.tool_calls if call.error]
        results.append(
            CheckResult(
                id="no_tool_errors",
                passed=not failures,
                message=(
                    "no tool call reported an error"
                    if not failures
                    else f"tool call(s) errored: {failures}"
                ),
            )
        )

    for index, path in enumerate(spec.get("files_written", [])):
        written = [item for item in episode.files_written if path in item]
        results.append(
            CheckResult(
                id=f"files_written[{index}]",
                passed=bool(written),
                message=(
                    f"wrote {written[0]}"
                    if written
                    else f"no write recorded for {path!r}"
                ),
            )
        )

    results.extend(_budget_results(episode, spec))
    return sorted(results, key=lambda check: check.id)


def _budget_results(episode: Episode, spec: Dict[str, Any]) -> List[CheckResult]:
    """Token, cost, and latency budgets.

    Skipped — not passed — when the runner recorded no usage. A budget
    check that reports PASS on absent data gives false assurance that
    the run stayed inside it.
    """
    budgets = (
        ("max_total_tokens", episode.usage.total_tokens, "token(s)"),
        ("max_cost_usd", episode.usage.cost_usd, "USD"),
        ("max_latency_ms", episode.usage.latency_ms, "ms"),
    )
    results: List[CheckResult] = []
    for key, actual, unit in budgets:
        if key not in spec:
            continue
        if not episode.usage.recorded:
            results.append(
                CheckResult(
                    id=key,
                    passed=True,
                    message=f"skipped: no usage was recorded, so {key} is unverified",
                )
            )
            continue
        limit = spec[key]
        results.append(
            CheckResult(
                id=key,
                passed=actual <= limit,
                message=f"{actual} {unit} against a limit of {limit}",
            )
        )
    return results


def episode_pass_rate(
    episode: Episode, spec: Dict[str, Any], resource_name: str = "output.md"
) -> float:
    """Fraction of assertions the episode satisfied.

    An episode with no assertions scores 1.0: there was nothing to fail.
    """
    if not spec:
        return 1.0
    checks = grade_episode(episode, spec, resource_name=resource_name)
    if not checks:
        return 1.0
    return sum(1 for check in checks if check.passed) / len(checks)


def episode_passes(
    episode: Episode, spec: Dict[str, Any], resource_name: str = "output.md"
) -> bool:
    """Whether the episode satisfied *every* assertion."""
    if not spec:
        return True
    return all(
        check.passed
        for check in grade_episode(episode, spec, resource_name=resource_name)
    )
