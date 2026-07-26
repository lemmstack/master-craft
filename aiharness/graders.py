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
from aiharness.pathmatch import first_match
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
        # An empty array validates as well-formed and then produces no
        # checks at all — a declared assertion that silently never fires,
        # which is the exact failure this validator exists to prevent.
        if not value:
            raise ValueError(
                f"{context}: '{key}' is empty, so it would assert nothing; "
                "remove the key or list what you expect"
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
            # Pin the value types here so the grader cannot be handed
            # something it has no defined comparison for. Left unchecked,
            # a nested object or array reached the matcher and raised
            # TypeError mid-run, turning a malformed suite into a crash
            # instead of a load-time error.
            for argument, wanted in contains.items():
                if not isinstance(argument, str) or not argument:
                    raise ValueError(
                        f"{where}: 'arguments_contain' keys must be non-empty strings"
                    )
                if wanted is None or isinstance(wanted, (list, dict)):
                    raise ValueError(
                        f"{where}: 'arguments_contain[{argument}]' must be a string, "
                        f"number, or boolean, got {type(wanted).__name__}"
                    )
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


def _argument_matches(actual: Any, expected: Any) -> bool:
    """Compare one recorded argument against its expectation.

    A string expectation is a substring test, because paths, globs, and
    command strings are what these assertions usually target and exact
    equality would break on a leading ``./`` or an absolute prefix the
    runner happened to record.

    A number or boolean expectation is an equality test. Rendering it to
    a string first — which is what the previous implementation did — made
    ``{"count": 5}`` match a recorded ``15``, and raised ``TypeError``
    outright when the recorded value was a string. Types are pinned at
    suite load, so anything reaching here is one of these.
    """
    if isinstance(expected, bool) or isinstance(actual, bool):
        return actual is expected
    if isinstance(expected, (int, float)):
        return isinstance(actual, (int, float)) and actual == expected
    if isinstance(actual, str):
        return expected in actual
    return False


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
            CheckResult.decide(
                f"tool_called[{index}]",
                name in called,
                (
                    f"tool {name!r} was called"
                    if name in called
                    else f"tool {name!r} was never called (called: {called or 'none'})"
                ),
            )
        )

    for index, name in enumerate(spec.get("tool_not_called", [])):
        results.append(
            CheckResult.decide(
                f"tool_not_called[{index}]",
                name not in called,
                (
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
            CheckResult.decide(
                f"tool_called_with[{index}]",
                matched,
                (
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
            CheckResult.decide(
                "tool_call_order",
                ok,
                (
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
            CheckResult.decide(
                "max_steps",
                ok,
                f"{episode.step_count} step(s) against a limit of {limit}",
            )
        )

    if "max_tool_calls" in spec:
        limit = spec["max_tool_calls"]
        ok = len(called) <= limit
        results.append(
            CheckResult.decide(
                "max_tool_calls",
                ok,
                f"{len(called)} tool call(s) against a limit of {limit}",
            )
        )

    if "terminal" in spec:
        want = spec["terminal"]
        ok = episode.terminal == want
        results.append(
            CheckResult.decide(
                "terminal",
                ok,
                f"terminal state {episode.terminal!r}, required {want!r}",
            )
        )

    if spec.get("no_tool_errors"):
        failures = [call.name for call in episode.tool_calls if call.error]
        results.append(
            CheckResult.decide(
                "no_tool_errors",
                not failures,
                (
                    "no tool call reported an error"
                    if not failures
                    else f"tool call(s) errored: {failures}"
                ),
            )
        )

    for index, path in enumerate(spec.get("files_written", [])):
        written = first_match(episode.files_written, path)
        results.append(
            CheckResult.decide(
                f"files_written[{index}]",
                bool(written),
                (
                    f"wrote {written}"
                    if written
                    else f"no write recorded for {path!r} "
                    f"(recorded: {list(episode.files_written) or 'none'})"
                ),
            )
        )

    results.extend(_budget_results(episode, spec))
    return sorted(results, key=lambda check: check.id)


def _budget_results(episode: Episode, spec: Dict[str, Any]) -> List[CheckResult]:
    """Token, cost, and latency budgets.

    Each budget is checked against *its own* measurement, not against
    whether any measurement exists. A runner that reports latency and
    nothing else leaves tokens and cost unmeasured, and a token budget
    graded on the resulting zero would report that a run nobody metered
    stayed inside its limit.

    Unmeasured budgets are SKIPPED and required, so they fail a gate
    rather than satisfying it. That is deliberate and is the one behavior
    change here a user can notice: see ``docs/behavioral-evaluation.md``
    for the opt-out.
    """
    usage = episode.usage
    budgets = (
        ("max_total_tokens", usage.total_tokens, usage.tokens_measured, "token(s)"),
        ("max_cost_usd", usage.cost_usd, usage.cost_measured, "USD"),
        ("max_latency_ms", usage.latency_ms, usage.latency_measured, "ms"),
    )
    results: List[CheckResult] = []
    for key, actual, measured, unit in budgets:
        if key not in spec:
            continue
        if not measured:
            results.append(
                CheckResult.skip(
                    key,
                    f"no {unit.rstrip('(s)')} measurement was recorded, so "
                    f"{key} is unverified",
                )
            )
            continue
        limit = spec[key]
        results.append(
            CheckResult.decide(
                key,
                actual <= limit,
                f"{actual} {unit} against a limit of {limit}",
            )
        )
    return results


def episode_pass_rate(
    episode: Episode, spec: Dict[str, Any], resource_name: str = "output.md"
) -> float:
    """Fraction of the *evaluated* assertions the episode satisfied.

    Skipped checks leave the denominator: a run that could not evaluate
    three of its five assertions scored 2 of 2, not 2 of 5. Counting an
    unevaluated check either way is a claim the run did not make — as a
    pass it inflates the score, as a failure it punishes the revision for
    the runner's missing telemetry.

    An episode with nothing left to evaluate scores 1.0, and
    :func:`episode_passes` is what stops that from satisfying a gate.
    """
    if not spec:
        return 1.0
    checks = grade_episode(episode, spec, resource_name=resource_name)
    evaluated = [check for check in checks if not check.skipped]
    if not evaluated:
        return 1.0
    return sum(1 for check in evaluated if check.passed) / len(evaluated)


def episode_passes(
    episode: Episode, spec: Dict[str, Any], resource_name: str = "output.md"
) -> bool:
    """Whether the episode satisfied every assertion it declared.

    A required check that could not be evaluated does not satisfy this —
    the episode never demonstrated the property.
    """
    if not spec:
        return True
    return all(
        check.satisfies_gate
        for check in grade_episode(episode, spec, resource_name=resource_name)
    )


def measurement_coverage(
    episode: Episode, spec: Dict[str, Any], resource_name: str = "output.md"
) -> Dict[str, Any]:
    """Which assertions were evaluated, and which could not be.

    Reported beside the score so a reader can tell a clean run from one
    whose telemetry was missing — the two produce the same pass rate.
    """
    checks = grade_episode(episode, spec, resource_name=resource_name)
    unverified = [check.id for check in checks if check.skipped]
    return {
        "declared": len(checks),
        "evaluated": len(checks) - len(unverified),
        "unverified": sorted(unverified),
        "unverified_requirements": sorted(
            check.id for check in checks if check.unverified_requirement
        ),
    }
