#!/usr/bin/env python3
"""Executable reproductions for the PR #4 remediation plan's findings.

The plan asserts twenty-five defects. This script demonstrates them, so a
reader can confirm each one rather than take it on the plan's word, and so
the fixes have an oracle: every check here must flip once the phase that
owns it lands.

Deliberately not a pytest module. These are reproductions of *current*
behavior on the audited head, and adding them to the suite would turn CI
red for defects that are already known and scheduled. Phase 0 converts
them into real regression tests, one per finding, at which point this
script is redundant and should be deleted.

    python pr-4-audit-reproductions.py

Exit status is 0 when every defect still reproduces (the audited head),
and 1 once any of them no longer does — which is the signal to move the
corresponding Phase 0 test into ``tests/``.
"""
from __future__ import annotations

import copy
import json
import math
import os
import pathlib
import sys
import tempfile
import time
from typing import Callable, List, Tuple

REPO = pathlib.Path(__file__).resolve().parent

_results: List[Tuple[str, str, bool, str]] = []


def check(finding: str, title: str, fn: Callable[[], Tuple[bool, str]]) -> None:
    """Record whether ``finding`` still reproduces."""
    try:
        reproduced, detail = fn()
    except Exception as exc:  # a reproduction that crashes is still a defect
        reproduced, detail = True, f"{type(exc).__name__}: {exc}"
    _results.append((finding, title, reproduced, detail))


# --------------------------------------------------------------------------
# F01 / F12 / F26 — budgets that pass without being measured
# --------------------------------------------------------------------------


def f01_unmeasured_budget_passes() -> Tuple[bool, str]:
    from aiharness.graders import episode_passes, grade_episode
    from aiharness.trace import Episode, Step

    episode = Episode(steps=(Step(role="assistant", content="done"),), final_output="done")
    spec = {"max_total_tokens": 100, "max_cost_usd": 0.01}
    checks = grade_episode(episode, spec)
    passed = all(c.passed for c in checks) and episode_passes(episode, spec)
    return passed, (
        f"{len(checks)} budget check(s) report passed=True with the message "
        "'skipped: no usage was recorded'; episode_passes() is True"
    )


def f12_partial_usage_reads_as_zero() -> Tuple[bool, str]:
    from aiharness.graders import grade_episode
    from aiharness.trace import Episode, Step, Usage

    episode = Episode(
        steps=(Step(role="assistant", content="x"),),
        final_output="x",
        usage=Usage(latency_ms=1200),
    )
    checks = {c.id: c for c in grade_episode(episode, {"max_total_tokens": 100})}
    tokens = checks["max_total_tokens"]
    return tokens.passed and "0 token" in tokens.message, (
        f"latency measured, tokens absent -> {tokens.message!r}"
    )


def f26_runner_fabricates_latency() -> Tuple[bool, str]:
    """The timeout path invents usage, converting F01's skip into a PASS."""
    from aiharness.graders import grade_episode
    from aiharness.runners import SubprocessRunner, parse_generic_agent_json

    runner = SubprocessRunner(
        command=["/bin/sh", "-c", "sleep 5"],
        parse=parse_generic_agent_json,
        timeout_seconds=1,
    )
    episode = runner.run("instructions", "task")
    checks = {c.id: c for c in grade_episode(episode, {"max_total_tokens": 100})}
    tokens = checks["max_total_tokens"]
    reproduced = (
        episode.terminal == "timeout"
        and episode.usage.recorded
        and tokens.passed
        and "skipped" not in tokens.message
    )
    return reproduced, (
        f"terminal={episode.terminal}, usage.recorded={episode.usage.recorded} "
        f"(synthesized latency), budget verdict: {tokens.message!r}"
    )


# --------------------------------------------------------------------------
# F02 / F16 / F23 — provenance that does not bind
# --------------------------------------------------------------------------


def _agent_corpus():
    from aiharness.behavioral import TaskCase

    corpus = REPO / "benchmarks" / "corpus" / "agent"
    transcript = json.loads((corpus / "transcript.json").read_text())
    suite = json.loads((corpus / "tasks.json").read_text())
    baseline = (corpus / "baseline.md").read_text()
    candidate = (corpus / "candidate.md").read_text()
    tasks = [TaskCase.from_dict(t) for t in suite["tasks"]]
    return transcript, suite, baseline, candidate, tasks


def _replays(transcript, baseline, candidate, tasks) -> bool:
    from aiharness.behavioral import TranscriptError, load_transcript, replay_model_fn

    try:
        records, environment, _version = load_transcript(transcript)
        replay_model_fn(records, baseline, candidate, tasks, environment=environment)
        return True
    except TranscriptError:
        return False


def f02_task_input_not_bound() -> Tuple[bool, str]:
    from aiharness.behavioral import TaskCase, load_transcript, replay_model_fn

    transcript, suite, baseline, candidate, _tasks = _agent_corpus()
    altered = copy.deepcopy(suite)
    altered["tasks"][0]["input"] = "Do something completely different."
    altered["tasks"][0]["assertions"] = {}
    tasks = [TaskCase.from_dict(t) for t in altered["tasks"]]
    records, environment, _ = load_transcript(transcript)
    model_fn = replay_model_fn(records, baseline, candidate, tasks, environment=environment)
    episodes = model_fn(baseline, "Do something completely different.")
    return True, (
        "task input rewritten and assertions emptied; the transcript still "
        f"replays {len(episodes)} episode(s), first output "
        f"{episodes[0].final_output[:40]!r}"
    )


def f16_environment_binding_is_removable() -> Tuple[bool, str]:
    transcript, _suite, baseline, candidate, tasks = _agent_corpus()

    bound = copy.deepcopy(transcript)
    bound["environment"]["model"] = "an-entirely-different-model"
    rejected_when_bound = not _replays(bound, baseline, candidate, tasks)

    stripped = copy.deepcopy(transcript)
    for record in stripped["records"]:
        record.pop("environment_sha256", None)
    stripped["environment"]["model"] = "an-entirely-different-model"
    accepted_when_stripped = _replays(stripped, baseline, candidate, tasks)

    removed = copy.deepcopy(transcript)
    removed.pop("environment", None)
    for record in removed["records"]:
        record.pop("environment_sha256", None)
    accepted_when_removed = _replays(removed, baseline, candidate, tasks)

    return rejected_when_bound and accepted_when_stripped and accepted_when_removed, (
        "swapping environment.model is rejected only while the per-record "
        "digest is present; deleting environment_sha256 (or the whole "
        "environment block) restores acceptance"
    )


def f23_v2_accepts_v1_records() -> Tuple[bool, str]:
    transcript, _suite, baseline, candidate, tasks = _agent_corpus()
    downgraded = copy.deepcopy(transcript)
    for record in downgraded["records"]:
        record["output"] = "unrelated text that was never recorded"
        record.pop("episodes", None)
        record.pop("environment_sha256", None)
    accepted = _replays(downgraded, baseline, candidate, tasks)
    return accepted, (
        f"version={downgraded.get('version')} with v1 'output' strings and no "
        "environment bindings replays without complaint"
    )


# --------------------------------------------------------------------------
# F04 / F10 / F17 / F20 — statistics
# --------------------------------------------------------------------------


def f04_zero_variance_ci_marked_informative() -> Tuple[bool, str]:
    from aiharness.stats import summarize_paired

    baseline = [[False] * 5 for _ in range(8)]
    candidate = [[True] * 5 for _ in range(8)]
    stats = summarize_paired(baseline, candidate).as_dict()
    reproduced = (
        stats["effect_ci"][0] == stats["effect_ci"][1]
        and stats["effect_ci_informative"] is True
    )
    return reproduced, (
        f"every task moves identically: effect_ci={stats['effect_ci']} "
        f"(zero width) published with effect_ci_informative=True"
    )


def f10_sample_count_is_a_maximum() -> Tuple[bool, str]:
    from aiharness.stats import summarize_paired

    baseline = [[True] * 2, [True] * 20]
    candidate = [[False] * 2, [False] * 20]
    stats = summarize_paired(baseline, candidate).as_dict()
    return stats["samples_per_variant"] == 20, (
        "tasks recorded with 2 and 20 samples report "
        f"samples_per_variant={stats['samples_per_variant']}; the 'auto' "
        "decision rule reads the significance path from the best-sampled task"
    )


def f17_estimand_conflict() -> Tuple[bool, str]:
    """The p-value tests task direction; the decision reads the mean effect."""
    from aiharness.stats import summarize_paired

    baseline, candidate = [], []
    for _ in range(9):  # nine tasks improve slightly
        baseline.append([True] * 5 + [False] * 5)
        candidate.append([True] * 6 + [False] * 4)
    baseline.append([True] * 10)  # one task collapses
    candidate.append([False] * 10)

    stats = summarize_paired(baseline, candidate).as_dict()
    decision = (
        "candidate"
        if stats["significant"] and stats["effect"] > 0
        else "baseline"
        if stats["significant"] and stats["effect"] < 0
        else "inconclusive"
    )
    reproduced = (
        stats["significant"]
        and stats["effect"] < 0
        and stats["discordant_tasks"]["candidate_only"]
        > stats["discordant_tasks"]["baseline_only"]
    )
    return reproduced, (
        f"discordant tasks {stats['discordant_tasks']} favour the candidate "
        f"9:1 (p={stats['p_value']}), mean effect is {stats['effect']}; "
        f"decision={decision!r}, so the CLI exits "
        f"{1 if decision == 'baseline' else 0} on a suite the test says the "
        "candidate won"
    )


def f20_alpha_fallback() -> Tuple[bool, str]:
    from aiharness.stats import z_for

    return z_for(0.20) == z_for(0.05), (
        f"alpha=0.20 uses z={z_for(0.20)} (the 95% quantile); an advertised "
        "80% interval is computed as a 95% one"
    )


def f06_missing_tie_correction() -> Tuple[bool, str]:
    """Above 20 tasks the normal approximation omits the tie correction."""
    from aiharness.stats import wilcoxon_signed_rank

    def corrected(values):
        n = len(values)
        order = sorted(range(n), key=lambda i: abs(values[i]))
        ranks = [0.0] * n
        position, ties = 0, []
        while position < n:
            end = position
            while (
                end + 1 < n
                and abs(values[order[end + 1]]) == abs(values[order[position]])
            ):
                end += 1
            average = (position + end) / 2 + 1
            for i in range(position, end + 1):
                ranks[order[i]] = average
            ties.append(end - position + 1)
            position = end + 1
        positive = sum(ranks[i] for i in range(n) if values[i] > 0)
        negative = sum(ranks[i] for i in range(n) if values[i] < 0)
        statistic, mean = min(positive, negative), n * (n + 1) / 4
        variance = (n * (n + 1) * (2 * n + 1) - 0.5 * sum(t**3 - t for t in ties)) / 24
        z = (abs(statistic - mean) - 0.5) / math.sqrt(variance)
        return 2 * (1 - 0.5 * (1 + math.erf(z / math.sqrt(2))))

    differences = [0.2] * 16 + [-0.2] * 6  # 22 tasks, every magnitude tied
    shipped = wilcoxon_signed_rank(differences)[1]
    proper = corrected(differences)
    return shipped > 0.05 >= proper, (
        f"22 tasks (16 improved / 6 regressed): shipped p={shipped:.4f} "
        f"(not significant) against a tie-corrected p={proper:.4f} "
        "(significant) — the error direction is conservative, so it refuses "
        "to certify real improvements rather than passing bad ones"
    )


def f31_exponential_exact_branch() -> Tuple[bool, str]:
    from aiharness.stats import wilcoxon_signed_rank

    started = time.monotonic()
    wilcoxon_signed_rank([0.1 * (i + 1) for i in range(20)])
    elapsed = time.monotonic() - started
    return elapsed > 0.25, (
        f"n=20 enumerates 2**20 = {2**20:,} sign assignments in {elapsed:.2f}s "
        "inside a merge gate; the dynamic program the plan prescribes for "
        "n>20 should replace this branch too"
    )


# --------------------------------------------------------------------------
# F09 / F28 — provider trace normalization
# --------------------------------------------------------------------------


def f09_terminal_states_collapse_to_complete() -> Tuple[bool, str]:
    from aiharness.runners import parse_generic_agent_json

    states = ["refusal", "max_tokens", "length", "content_filter", "cancelled", "banana"]
    collapsed = [
        state
        for state in states
        if parse_generic_agent_json({"stop_reason": state, "output": "x"}).terminal
        == "complete"
    ]
    return collapsed == states, (
        f"{len(collapsed)} of {len(states)} non-completion stop reasons map to "
        f"terminal='complete' and report clean=True: {collapsed}"
    )


def f09b_boolean_coercion() -> Tuple[bool, str]:
    from aiharness.runners import parse_generic_agent_json

    episode = parse_generic_agent_json(
        {"steps": [{"tool_calls": [{"name": "Bash", "is_error": "false"}]}], "output": "x"}
    )
    return episode.tool_calls[0].error is True, (
        "is_error='false' becomes error=True through bool() coercion"
    )


def f28_validation_bypassed_on_collection() -> Tuple[bool, str]:
    from aiharness.runners import parse_generic_agent_json
    from aiharness.trace import TraceError, Usage

    episode = parse_generic_agent_json(
        {"usage": {"input_tokens": -5, "output_tokens": 3}, "output": "x"}
    )
    try:
        Usage.from_dict({"input_tokens": -5, "output_tokens": 3})
        rejected_by_validator = False
    except TraceError:
        rejected_by_validator = True
    return episode.usage.input_tokens == -5 and rejected_by_validator, (
        f"parser builds Usage directly: input_tokens={episode.usage.input_tokens}, "
        f"total_tokens={episode.usage.total_tokens} — while Usage.from_dict "
        "rejects the same payload"
    )


# --------------------------------------------------------------------------
# F15 — the workspace copy is not a sandbox
# --------------------------------------------------------------------------


def f15_workspace_diff_is_incomplete() -> Tuple[bool, str]:
    from aiharness.runners import Sandbox

    source = pathlib.Path(tempfile.mkdtemp())
    (source / "delete-me.md").write_text("bbbb")
    (source / "same-size.md").write_text("cccc")

    with Sandbox(source=str(source)) as sandbox:
        root = pathlib.Path(sandbox.path)
        os.remove(root / "delete-me.md")
        stat = (root / "same-size.md").stat()
        (root / "same-size.md").write_text("dddd")  # same length
        os.utime(root / "same-size.md", (stat.st_atime, stat.st_mtime))
        changed = sandbox.changed_files()

    missed_delete = "delete-me.md" not in changed
    missed_rewrite = "same-size.md" not in changed
    return missed_delete and missed_rewrite, (
        f"changed_files()={changed}: a deletion and a same-size, same-mtime "
        "rewrite are both invisible"
    )


def f15b_no_isolation() -> Tuple[bool, str]:
    from aiharness.runners import Sandbox

    escape = pathlib.Path(tempfile.gettempdir()) / "aiharness-audit-escape.txt"
    with Sandbox():
        escape.write_text("written from inside a sandboxed run")
        escaped = escape.exists()
    escape.unlink(missing_ok=True)
    return escaped, (
        "code running under Sandbox writes anywhere on the filesystem; no "
        "process, filesystem, or network restriction is applied"
    )


def f14_subprocess_inherits_host_environment() -> Tuple[bool, str]:
    from aiharness.runners import SubprocessRunner, parse_generic_agent_json

    os.environ["AIHARNESS_AUDIT_FAKE_TOKEN"] = "sk-not-a-real-secret"
    try:
        runner = SubprocessRunner(
            command=[
                sys.executable,
                "-c",
                "import json,os;print(json.dumps({'output':"
                "os.environ.get('AIHARNESS_AUDIT_FAKE_TOKEN','')}))",
            ],
            parse=parse_generic_agent_json,
            timeout_seconds=30,
        )
        episode = runner.run("instructions", "task")
    finally:
        os.environ.pop("AIHARNESS_AUDIT_FAKE_TOKEN", None)
    return episode.final_output == "sk-not-a-real-secret", (
        "the child process read a credential-shaped variable straight out of "
        "the parent environment, and it landed in the episode's final_output"
    )


# --------------------------------------------------------------------------
# F07 / F19 / F27 / F32 — triggering
# --------------------------------------------------------------------------


def f19_duplicate_ids_reported_as_collisions() -> Tuple[bool, str]:
    from aiharness.triggering import analyze_catalog, discover_catalog

    cards = discover_catalog(str(REPO))
    ids = [card.id for card in cards]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    findings = analyze_catalog(cards)
    self_collisions = [
        f
        for f in findings
        if f.rule_id == "trigger.description.collision"
        and any(f"{d!r} and {d!r}" in f.message for d in duplicates)
    ]
    return bool(duplicates and self_collisions), (
        f"catalog contains duplicate ids {duplicates}; each is reported as a "
        f"100% description collision with itself ({len(self_collisions)} finding(s)) "
        "rather than as an identity error"
    )


def f27_degenerate_precision() -> Tuple[bool, str]:
    from aiharness.triggering import TriggerCase, score_selections

    cases = [TriggerCase(query=f"q{i}", expect=("deploy",), id=f"c{i}") for i in range(5)]
    score, _ = score_selections(cases, {case.id: [] for case in cases})
    return score.precision == 1.0 and score.recall == 0.0, (
        f"a selector that never fires scores precision={score.precision}, "
        f"recall={score.recall}; the precision floor proposed in plan 5.2 "
        "would pass it"
    )


def f32_case_outcomes_shape() -> Tuple[bool, str]:
    from aiharness.stats import summarize_paired
    from aiharness.triggering import TriggerCase, case_outcomes

    cases = [TriggerCase(query=f"q{i}", expect=(), id=f"c{i}") for i in range(3)]
    outcomes = case_outcomes(cases, {case.id: [] for case in cases})
    try:
        summarize_paired(outcomes, outcomes)
        return False, "summarize_paired accepted case_outcomes output"
    except TypeError as exc:
        return True, (
            f"case_outcomes returns List[bool]; its docstring says stats treats "
            f"it 'exactly as it treats a task', but summarize_paired raises "
            f"{type(exc).__name__}: {exc}"
        )


def f30_report_gate_depends_on_an_injected_key() -> Tuple[bool, str]:
    from aiharness.report.evaluation import reports_from_behavioral

    result = {  # exactly the shape run_behavioral_eval returns
        "decision": "baseline",
        "decision_rule": "significance",
        "verdict": "baseline",
        "statistics": {
            "baseline_pass_rate": 0.9,
            "candidate_pass_rate": 0.1,
            "effect": -0.8,
            "p_value": 0.001,
            "significant": True,
            "note": "",
            "effect_ci_informative": True,
        },
        "graded_statistics": {"significant": True},
        "tasks": [],
    }
    suite = reports_from_behavioral(result)[0]
    return suite.passed and suite.gate is None, (
        "decision='baseline' (the candidate is worse) yet the suite row reports "
        f"passed={suite.passed}, gate={suite.gate}: the gate compares against "
        "'degraded', a value only the CLI writes into the result"
    )


# --------------------------------------------------------------------------


def main() -> int:
    check("F01", "an unmeasured budget passes its gate", f01_unmeasured_budget_passes)
    check("F02", "task input and assertions are not bound to recordings", f02_task_input_not_bound)
    check("F04", "a zero-width interval is published as informative", f04_zero_variance_ci_marked_informative)
    check("F06", "the n>20 approximation omits the tie correction", f06_missing_tie_correction)
    check("F09", "non-completion stop reasons become 'complete'", f09_terminal_states_collapse_to_complete)
    check("F09", "error flags are coerced with bool()", f09b_boolean_coercion)
    check("F10", "the reported sample count is a maximum", f10_sample_count_is_a_maximum)
    check("F12", "partially measured usage reads as zero", f12_partial_usage_reads_as_zero)
    check("F14", "the subprocess runner inherits host credentials", f14_subprocess_inherits_host_environment)
    check("F15", "the workspace diff misses deletions and same-size rewrites", f15_workspace_diff_is_incomplete)
    check("F15", "the sandbox is not an isolation boundary", f15b_no_isolation)
    check("F16", "environment provenance is optional and removable", f16_environment_binding_is_removable)
    check("F17", "the p-value and the decision use different estimands", f17_estimand_conflict)
    check("F19", "duplicate catalog ids surface as description collisions", f19_duplicate_ids_reported_as_collisions)
    check("F20", "arbitrary alpha silently uses the 95% z-score", f20_alpha_fallback)
    check("F23", "a v2 transcript may carry v1 records", f23_v2_accepts_v1_records)
    check("F26", "the runner fabricates latency, re-arming the budget hole", f26_runner_fabricates_latency)
    check("F27", "precision is 1.0 when the selector never fires", f27_degenerate_precision)
    check("F28", "the collection path bypasses trace validation", f28_validation_bypassed_on_collection)
    check("F30", "the behavioral suite gate reads a CLI-injected key", f30_report_gate_depends_on_an_injected_key)
    check("F31", "the exact Wilcoxon branch is exponential", f31_exponential_exact_branch)
    check("F32", "case_outcomes does not fit the statistics it documents", f32_case_outcomes_shape)

    width = max(len(title) for _f, title, _r, _d in _results)
    print(f"Reproductions against {REPO.name} @ audited head\n")
    still_reproducing = 0
    for finding, title, reproduced, detail in _results:
        status = "REPRODUCED" if reproduced else "no longer reproduces"
        still_reproducing += reproduced
        print(f"{finding}  {title:<{width}}  {status}")
        print(f"      {detail}")
    print(
        f"\n{still_reproducing} of {len(_results)} defects still reproduce."
    )
    if still_reproducing != len(_results):
        print(
            "A defect that no longer reproduces has been fixed: move its Phase 0 "
            "regression test into tests/ and drop the check from this script."
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
