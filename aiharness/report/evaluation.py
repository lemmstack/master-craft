"""Export behavioral and triggering results through the report model.

The static layers already model each *resource* as a test case, which is
what lets a pipeline show "this file failed" per file instead of a wall
of log output. Behavioral and triggering results have the same shape at a
different granularity: the unit is a task or a query, and the question a
reviewer asks is which one regressed.

Mapping onto :class:`ResourceReport` rather than inventing a second
export path means SARIF, Code Quality, and JUnit all keep working
unchanged, and one reader learns one output format.

Naming is deliberate. A task becomes ``task/<id>`` and a query becomes
``query/<id>``, so a CI test widget listing both alongside file paths
stays unambiguous about which layer produced a row.
"""
from __future__ import annotations

from typing import Dict, List

from aiharness.gate import GateDecision
from aiharness.report.model import ReportItem, ResourceReport

#: How a behavioral decision reads as a direction of travel. Derived
#: here rather than read from a key the caller is trusted to have set:
#: the exporter used to compare ``result["direction"]`` against
#: "degraded", a value only the CLI wrote, so a library caller's suite
#: row could never fail however badly the candidate did.
_DIRECTION_BY_DECISION = {
    "candidate": "improved",
    "baseline": "degraded",
    "tie": "neutral",
    "inconclusive": "inconclusive",
}


def _direction_from_decision(result: Dict) -> str:
    return _DIRECTION_BY_DECISION.get(result.get("decision", ""), "unknown")


def _metric(value) -> str:
    """Render a metric that may be undefined rather than zero."""
    return "undefined" if value is None else str(value)


def behavioral_gate(result: Dict) -> GateDecision:
    """The one decision every surface renders for a behavioral run.

    Only a degradation closes the gate. An inconclusive result is an
    absence of evidence rather than a failure, and failing on it would
    block every suite too small to reach significance — which is most
    suites before anyone has invested in them.
    """
    direction = result.get("direction") or _direction_from_decision(result)
    statistics = result.get("statistics", {})
    thresholds = {
        "alpha": statistics.get("alpha"),
        "primary_estimand": statistics.get("primary_estimand"),
        "decision_rule": result.get("decision_rule"),
    }
    if direction == "degraded":
        return GateDecision.failed(
            "behavioral",
            f"the candidate performed worse on the recorded tasks "
            f"(p={statistics.get('p_value')}, "
            f"effect={statistics.get('effect')})",
            **thresholds,
        )
    if direction == "inconclusive":
        return GateDecision.inconclusive(
            statistics.get("note", "the evidence does not decide the comparison"),
            **thresholds,
        )
    return GateDecision.ok(
        f"no behavioral regression ({direction})",
        **thresholds,
    )


def reports_from_behavioral(result: Dict) -> List[ResourceReport]:
    """One report per task, plus a suite-level row carrying the verdict.

    The suite row exists because a per-task view cannot express "the
    difference was not significant": every individual task can look
    improved while the comparison as a whole supports no claim. That
    verdict is the thing a merge gate acts on, so it gets its own row.
    """
    reports: List[ResourceReport] = []
    statistics = result.get("statistics", {})
    graded = result.get("graded_statistics", {})
    decision = behavioral_gate(result)
    direction = result.get("direction") or _direction_from_decision(result)

    suite_messages = [
        f"decision: {result.get('decision')} (rule {result.get('decision_rule')})",
        f"pass rate {statistics.get('baseline_pass_rate')} → "
        f"{statistics.get('candidate_pass_rate')} "
        f"(effect {statistics.get('effect')}, p={statistics.get('p_value')})",
        f"evidence: {statistics.get('note', '')}",
    ]
    if graded and graded.get("significant") != statistics.get("significant"):
        suite_messages.append(
            f"graded score {graded.get('baseline_pass_rate')} → "
            f"{graded.get('candidate_pass_rate')} "
            f"(Wilcoxon p={graded.get('p_value')}): partial credit moved "
            "where the pass/fail test saw none"
        )
    if not statistics.get("effect_ci_informative", True):
        suite_messages.append(
            "effect interval is a point estimate, not a confidence "
            "interval — add tasks"
        )

    reports.append(
        ResourceReport(
            path="behavioral/suite",
            status="behavioral",
            passed=decision.passed,
            direction=direction,
            verdict=result.get("verdict"),
            gate=decision.gate,
            scored=False,
            messages=suite_messages + [f"gate: {decision.status} — {decision.reason}"],
        )
    )

    for task in result.get("tasks", []):
        baseline = task.get("baseline_pass_rate", 0.0)
        candidate = task.get("candidate_pass_rate", 0.0)
        regressed = candidate < baseline
        messages = [
            f"winner: {task.get('winner')} (decided by {task.get('decided_by')})",
            f"assertions {baseline} → {candidate} over {task.get('samples')} sample(s)",
        ]
        trace = task.get("trace")
        if trace:
            base_trace, cand_trace = trace["baseline"], trace["candidate"]
            messages.append(
                f"steps {base_trace['mean_steps']} → {cand_trace['mean_steps']}, "
                f"tool calls {base_trace['mean_tool_calls']} → "
                f"{cand_trace['mean_tool_calls']}"
            )
            if base_trace["tools_used"] or cand_trace["tools_used"]:
                messages.append(
                    f"tools {base_trace['tools_used']} → {cand_trace['tools_used']}"
                )
            # Tokens and cost are measured independently, so a runner may
            # report one and not the other. Each line appears only when
            # both revisions measured that metric; anything else would be
            # comparing a number against an absence.
            if "mean_total_tokens" in cand_trace and "mean_total_tokens" in base_trace:
                messages.append(
                    f"tokens {base_trace['mean_total_tokens']} → "
                    f"{cand_trace['mean_total_tokens']}"
                )
            if "mean_cost_usd" in cand_trace and "mean_cost_usd" in base_trace:
                messages.append(
                    f"cost {base_trace['mean_cost_usd']} → "
                    f"{cand_trace['mean_cost_usd']}"
                )
            unclean = cand_trace["clean_episodes"]
            terminals = cand_trace["terminal_states"]
            if terminals != ["complete"]:
                messages.append(f"terminal states: {terminals}")
            messages.append(f"clean episodes: {unclean}")

        path = f"task/{task.get('task_id')}"
        items: List[ReportItem] = []
        if regressed:
            items.append(
                ReportItem(
                    path=path,
                    rule_id="behavioral.task.regressed",
                    severity="error",
                    message=(
                        f"assertion pass rate fell from {baseline} to {candidate}"
                    ),
                    analysis_type="behavioral",
                    remediation="Inspect the recorded outputs for this task",
                )
            )
        reports.append(
            ResourceReport(
                path=path,
                status="behavioral",
                passed=not regressed,
                verdict=task.get("winner"),
                gate="behavioral.task" if regressed else None,
                score=round(candidate * 100, 2),
                quality_decision=None,
                scored=True,
                items=items,
                messages=messages,
            )
        )
    return reports


def reports_from_triggering(payload: Dict) -> List[ResourceReport]:
    """One report per catalog resource and per scored query.

    Catalog findings attach to the file that carries the description, so
    a code-scanning view points at the text to edit. Query outcomes are
    separate rows because a selection failure is not a property of any
    single file — it is a property of the catalog as a whole.
    """
    reports: List[ResourceReport] = []
    findings_by_path: Dict[str, List[dict]] = {}
    for finding in payload.get("findings", []):
        findings_by_path.setdefault(finding.get("path") or "catalog", []).append(
            finding
        )

    for path, findings in sorted(findings_by_path.items()):
        items = [
            ReportItem(
                path=path,
                rule_id=finding["rule_id"],
                severity=finding["severity"],
                message=finding["message"],
                analysis_type=finding.get("analysis_type", "repository"),
                line=finding.get("line"),
                remediation=finding.get("remediation"),
            )
            for finding in findings
        ]
        has_error = any(item.severity == "error" for item in items)
        reports.append(
            ResourceReport(
                path=path,
                status="triggering",
                passed=not has_error,
                gate="trigger.catalog" if has_error else None,
                scored=False,
                items=items,
                messages=[finding["message"] for finding in findings],
            )
        )

    score = payload.get("score")
    gate = payload.get("gate")
    if score:
        # The suite row used to be hardcoded to passed=True, so a scored
        # run that missed every floor still published a green suite row
        # beside its red query rows. It renders the run's decision now.
        passed = True if gate is None else bool(gate.get("passed", True))
        gate_name = None if gate is None else gate.get("gate")
        f1 = score.get("f1")
        messages = [
            f"precision {_metric(score.get('precision'))}, "
            f"recall {_metric(score.get('recall'))}, "
            f"F1 {_metric(f1)}, exact match {score['exact_match_rate']} "
            f"over {score['cases']} query(ies)"
        ]
        if score.get("fired_nothing"):
            messages.append(
                "the selector fired nothing: precision is undefined rather "
                "than perfect, and no precision floor can be met"
            )
        if gate is not None:
            messages.append(f"gate: {gate['status']} — {gate['reason']}")
        reports.append(
            ResourceReport(
                path="triggering/suite",
                status="triggering",
                passed=passed,
                gate=gate_name,
                scored=f1 is not None,
                score=None if f1 is None else round(f1 * 100, 2),
                messages=messages,
            )
        )

    # Whether an individual wrong query is a *failure* depends on the
    # suite's own gate. The floors are what the run was asked to meet;
    # a suite that met them with one query wrong has passed, and marking
    # that query red would leave JUnit failing beside a zero exit code.
    # When the gate did fail, the wrong queries are exactly what a
    # reviewer needs pointed at, so they become failures.
    queries_gate = bool(gate is not None and not gate.get("passed", True))

    for case in payload.get("cases", []):
        correct = case["correct"]
        path = f"query/{case['id']}"
        items = []
        # Under-triggering and over-triggering are separate defects with
        # separate fixes, and one query can exhibit both. Collapsing them
        # into a single finding would hide half the problem.
        if case["missed"]:
            items.append(
                ReportItem(
                    path=path,
                    rule_id="trigger.selection.missed",
                    severity="warning",
                    message=f"expected {case['missed']} to fire, and none did",
                    analysis_type="behavioral",
                    remediation=(
                        "Name the triggering situation in the skill's "
                        "description, or relabel the query if the expectation "
                        "is wrong"
                    ),
                )
            )
        if case["spurious"]:
            items.append(
                ReportItem(
                    path=path,
                    rule_id="trigger.selection.spurious",
                    severity="warning",
                    message=f"{case['spurious']} fired on a query it should not match",
                    analysis_type="behavioral",
                    remediation=(
                        "Narrow the description to exclude this class of query"
                    ),
                )
            )
        failing = bool(not correct and queries_gate)
        messages = [
            f"query: {case['query']}",
            f"expected {case['expected']}, selected {case['selected']}",
        ]
        if not correct and not queries_gate:
            messages.append(
                "advisory: the suite met its floors, so this query does not "
                "fail the run"
            )
        reports.append(
            ResourceReport(
                path=path,
                status="triggering",
                passed=not failing,
                gate="trigger.selection" if failing else None,
                scored=False,
                items=items,
                messages=messages,
            )
        )
    return reports
