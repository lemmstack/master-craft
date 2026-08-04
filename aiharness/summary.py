"""The surface a TUI or GUI renders.

Everything underneath this module can be scrupulous and a summary can
still lie, because a summary is where detail gets dropped. So this one is
built to make the two dangerous compressions impossible.

The first is collapsing "nothing checked this" into "this is fine". Every
G-05 dimension appears in every summary, and a dimension nothing
implements reports ``not_assessed`` with its reason attached — never an
omission, never a pass.

The second is losing the evidence grade. A number produced by lexical
metrics and a fact produced by resolving a link render identically once
they are both "92", so the grade travels beside the value and every
renderer prints it next to the number rather than beside the decision.

The third is a blocking reason that lands on no row. Scorecard critical
failures do not travel as findings, so nothing routed them into a
dimension and a summary could print nine passing rows under a ``fail``
gate with the cause shown nowhere — an all-clear table for a resource
the gate had just rejected. They are mapped and blocking now.

Two answers come out, deliberately:

``overall``  the honest state — ``pass`` needs every dimension assessed
             and passing, which nothing currently achieves, because
             purpose alignment and goal attainment are unimplemented.
``gate``     what the selected policy did, which is the binary a merge
             check reads. Advisory policy exits 0 on an inconclusive.

Reporting only the first makes the tool unusable; reporting only the
second is the overclaim this project exists to avoid.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

from aiharness.categories import (
    CAT_FAIL,
    CAT_INCONCLUSIVE,
    CAT_NOT_ASSESSED,
    CAT_PASS,
    CAT_UNSUPPORTED,
    COVERAGE_NONE,
    Dimension,
    dimension_for_critical,
    dimension_for_rule,
    ordered,
    security_relevant,
)

#: The honest answer about the resource.
OVERALL_PASS = "pass"
OVERALL_FAIL = "fail"
OVERALL_INCONCLUSIVE = "inconclusive"

#: Severity that makes a dimension fail.
_BLOCKING = "error"

#: Rank used to aggregate dimensions. Non-compensable: the worst
#: dimension decides, and a run of passes never buys back a failure.
_RANK = {
    CAT_FAIL: 3,
    CAT_INCONCLUSIVE: 2,
    CAT_NOT_ASSESSED: 2,
    # Ranked with the other non-answers, never with `pass`. A dimension
    # whose result would not apply to this stratum has not cleared it.
    CAT_UNSUPPORTED: 2,
    CAT_PASS: 1,
}

_OVERALL_FOR_RANK = {
    3: OVERALL_FAIL,
    2: OVERALL_INCONCLUSIVE,
    1: OVERALL_PASS,
}


def _weighted(metrics: Sequence[dict], ids: Sequence[str]) -> Optional[float]:
    """Weighted mean of the named metrics, or ``None`` if none are present.

    Weights come from the scorecard so a dimension's number is the same
    number the scorecard would produce over that subset — a second
    weighting scheme here would be a second opinion nobody asked for.
    """
    wanted = [m for m in metrics if m.get("id") in ids]
    total_weight = sum(float(m.get("weight") or 0.0) for m in wanted)
    if not wanted or total_weight <= 0:
        return None
    return round(
        sum(float(m["score"]) * float(m.get("weight") or 0.0) for m in wanted)
        / total_weight,
        1,
    )


def _findings_for(dim: Dimension, findings: Sequence[dict]) -> List[dict]:
    """Findings this dimension owns.

    ``security`` owns no prefix of its own — a script that escapes its
    resource is an ``offload.*`` rule by id and a containment fact by
    meaning. Both readings are true, so the finding is counted in both
    rather than moved out of the dimension whose namespace it carries.
    """
    if dim.key == "security":
        # Both channels: its own `safety.*` rules plus the containment
        # findings that live under another dimension's namespace.
        return [
            f for f in findings
            if security_relevant(f.get("rule_id", ""))
            or f.get("rule_id", "").split(".", 1)[0] in dim.rule_prefixes
        ]
    owned = []
    for finding in findings:
        # A pre-routed entry (a critical failure) states its dimension
        # outright; the prefix mapping would file `critical.broken_links`
        # under clarity rather than references.
        routed = finding.get("dimension")
        if routed is not None:
            if routed == dim.key:
                owned.append(finding)
            continue
        mapped = dimension_for_rule(finding.get("rule_id", ""))
        if mapped is not None and mapped.key == dim.key:
            owned.append(finding)
    return owned


def _decide(dim: Dimension, owned: Sequence[dict]) -> tuple[str, str]:
    """A dimension's decision and the one-line reason for it."""
    # Coverage NONE means nothing produces evidence here *by default*. If
    # something did — a replayed comparison emitting `behavioral.*` — the
    # dimension is assessable after all, and reporting `not_assessed` over
    # real evidence would be its own kind of dishonesty.
    if dim.coverage == COVERAGE_NONE and not owned:
        return CAT_NOT_ASSESSED, dim.limitation
    blocking = [f for f in owned if f.get("severity") == _BLOCKING]
    if blocking:
        ids = sorted({f.get("rule_id", "?") for f in blocking})
        return CAT_FAIL, f"{len(blocking)} error(s): {', '.join(ids[:3])}"
    # Checked before the advisory-findings branch, not after it. A
    # dimension that cannot read for a whole class of problem is no more
    # certain because the narrow checks it *does* run produced a warning,
    # so `security` must not reach `pass` by way of one advisory
    # containment finding when silence alone leaves it `inconclusive`.
    # Only a blocking finding, handled above, is strong enough to move it.
    if dim.silence_means != CAT_PASS:
        # Still inconclusive, but say what was seen. Reporting only the
        # limitation hid the warnings entirely, so a resource with four
        # heuristic safety hits read identically to one with none.
        if owned:
            ids = sorted({f.get("rule_id", "?") for f in owned})
            return dim.silence_means, (
                f"{len(owned)} heuristic signal(s): {', '.join(ids[:3])} "
                f"— {dim.limitation}"
            )
        return dim.silence_means, dim.limitation
    if owned:
        return CAT_PASS, f"{len(owned)} advisory finding(s), no errors"
    return CAT_PASS, "no findings"


def _critical_findings(scorecard: dict) -> List[dict]:
    """Scorecard critical failures, shaped like the findings they join.

    ``card.valid`` is false whenever this list is non-empty, which fails
    the repository layer and the gate. Giving them a ``rule_id`` and an
    ``error`` severity is what lets the existing per-dimension logic
    report *why* instead of leaving the table unanimously green.
    """
    out: List[dict] = []
    for failure in scorecard.get("critical_failures") or []:
        failure_id = failure.get("id", "critical.unknown")
        out.append(
            {
                "rule_id": failure_id,
                "severity": _BLOCKING,
                "message": failure.get("message", ""),
                "dimension": dimension_for_critical(failure_id).key,
            }
        )
    return out


def build_summary(
    payload: dict, path: str = "", fail_on: Optional[str] = None
) -> dict:
    """Condense a review or comparison payload into the reporting surface.

    Accepts either shape. A comparison carries ``policy_decision`` and
    per-layer decisions; a review carries ``quality_decision``. Both carry
    findings and a scorecard, which is what the dimensions read.
    """
    findings: List[dict] = list(payload.get("findings") or [])
    # A review carries one scorecard; a comparison carries two, and the
    # candidate's is the one being judged. Falling back to `scorecard`
    # alone silently dropped every number from comparison summaries.
    scorecard: dict = payload.get("scorecard") or payload.get("candidate") or {}
    metrics: List[dict] = list(scorecard.get("metrics") or [])
    resource_path = path or scorecard.get("path") or payload.get("path") or ""
    # Appended rather than merged into `findings`: they arrive on a
    # different channel and carry their own routing, but from here down
    # they are ordinary blocking evidence and every dimension counts them.
    findings.extend(_critical_findings(scorecard))

    # A stratum nothing declared support for cannot be judged by rules
    # validated on another one. G-03 forbids the silent generalization
    # that produced six passing dimensions for a resource naming an
    # unknown runtime and an unknown model.
    support = payload.get("support") or {}
    unsupported_reason = (
        "; ".join(support.get("reasons") or [])
        if support and not support.get("supported", True)
        else ""
    )

    categories: List[dict] = []
    for dim in ordered():
        owned = _findings_for(dim, findings)
        decision, detail = _decide(dim, owned)
        # An authoritative *failure* still stands: a broken link is broken
        # whatever runtime the resource claims. Only a clean result is
        # downgraded, because that is the one being generalized.
        if unsupported_reason and decision == CAT_PASS:
            decision, detail = CAT_UNSUPPORTED, unsupported_reason
        score = (
            None
            if decision == CAT_NOT_ASSESSED
            else _weighted(metrics, dim.metric_ids)
        )
        entry = dim.as_dict()
        entry.update(
            {
                "decision": decision,
                "detail": detail,
                "score": score,
                # Every number in this summary comes from the scorecard,
                # and the scorecard is lexical. `evidence` describes what
                # backs the *decision*; without this second field a
                # heuristic number inherits an authoritative label.
                "score_evidence": None if score is None else "lint",
                "findings": len(owned),
                "errors": sum(
                    1 for f in owned if f.get("severity") == _BLOCKING
                ),
            }
        )
        categories.append(entry)

    worst = max(_RANK[entry["decision"]] for entry in categories)
    overall = _OVERALL_FOR_RANK[worst]

    assessed = [
        entry["key"] for entry in categories
        if entry["decision"] in (CAT_PASS, CAT_FAIL)
    ]
    not_assessed = [
        entry["key"] for entry in categories
        if entry["decision"] in (
            CAT_INCONCLUSIVE, CAT_NOT_ASSESSED, CAT_UNSUPPORTED
        )
    ]

    return {
        "schema_version": "1.0.0",
        "path": resource_path,
        "overall": overall,
        # G-01's two decisions, surfaced side by side on purpose. A
        # resource can be impeccably built and aimed at the wrong thing,
        # and one field cannot say so.
        "workmanship": payload.get("workmanship_decision"),
        "goal_attainment": payload.get("goal_attainment_decision"),
        "gate": gate_decision(payload, fail_on),
        "categories": categories,
        # Named `dimension_scope`, not `claim_scope`. The payload already
        # carries a top-level `claim_scope` that G-01 names, and it speaks
        # in decision *layers* — schema, repository, lint, semantic —
        # while this one speaks in G-05 *dimensions*. Two objects, one
        # name, disjoint vocabularies, and `schema` meaning something
        # different in each is a trap for any consumer reading both.
        "dimension_scope": {
            "assessed": assessed,
            "not_assessed": not_assessed,
            "statement": _scope_statement(assessed, not_assessed),
        },
        "counts": {
            "dimensions": len(categories),
            "assessed": len(assessed),
            "failed": sum(
                1 for entry in categories if entry["decision"] == CAT_FAIL
            ),
        },
        "lint_score": scorecard.get("lint_score"),
        "support": support,
        "gaps": list(payload.get("gaps") or []),
    }


def gate_decision(payload: dict, fail_on: Optional[str] = None) -> dict:
    """What the selected policy decided, and under which name.

    G-09 requires the API, the CLI, CI, and every exporter to reach the
    same gate result from the same decision object. They did not: the CLI
    folded ``policy_decision`` together with the lexical ``verdict`` and
    ``fail_on`` inside its own helper, so an API consumer reading
    ``policy_decision`` alone got ``pass`` on a resource the CLI exited 1
    on. The acceptance test for A-15 is what surfaced it.

    This is now the single implementation. The CLI calls it for its exit
    code and :func:`build_summary` calls it for the reported gate, so the
    two cannot drift.

    Kept separate from ``overall`` and never merged into it. A gate that
    exits 0 because the policy is advisory has not established that the
    resource is good, and a summary that prints one number cannot say so.
    """
    policy = payload.get("policy") or {}
    effective_fail_on = fail_on or policy.get("fail_on") or "degraded"
    reasons = list(payload.get("reasons") or [])
    reasons.extend(
        reason for reason in (policy.get("failures") or []) if reason not in reasons
    )

    # ``never`` is the advisory contract — "reports without ever failing" —
    # and it predates the decision layer. Letting a policy decision
    # override it would silently change what every advisory pipeline does.
    if payload.get("checks_passed") is False and "expectation check(s) failed" not in reasons:
        reasons.append("expectation check(s) failed")

    if effective_fail_on == "never":
        passed = True
    elif payload.get("policy_decision") == "fail":
        passed = False
    elif policy.get("passed") is False:
        passed = False
    # A declared expectation that failed. `policy.passed` covers the score
    # floor and validation errors but never the checks, so a review whose
    # `passed` was already false for this reason still gated `pass` here —
    # the same API/CLI disagreement A-15 caught, on the `analyze` path.
    elif payload.get("checks_passed") is False:
        passed = False
    else:
        failing = {"degraded"}
        if effective_fail_on == "mixed":
            failing.add("mixed")
        passed = payload.get("verdict", "neutral") not in failing

    return {
        "decision": "pass" if passed else "fail",
        "policy": policy.get("name", "default"),
        "fail_on": effective_fail_on,
        "advisory": bool(payload.get("advisory", False)),
        "reasons": reasons,
    }


def _scope_statement(assessed: Sequence[str], not_assessed: Sequence[str]) -> str:
    if not not_assessed:
        return "covers every quality dimension"
    return (
        f"covers {len(assessed)} of {len(assessed) + len(not_assessed)} "
        f"dimensions; says nothing about " + ", ".join(not_assessed)
    )


_LABEL = {
    CAT_PASS: "pass",
    CAT_FAIL: "FAIL",
    CAT_INCONCLUSIVE: "inconclusive",
    CAT_NOT_ASSESSED: "not assessed",
    CAT_UNSUPPORTED: "unsupported",
}


def _wrap(text: str, width: int, indent: str = "  ") -> List[str]:
    """Wrap on word boundaries.

    Slicing to ``width`` truncated the scope line mid-word, and the scope
    line is the one sentence stating what the decision does not cover —
    the last thing that should be cut off.
    """
    words = text.split()
    if not words:
        return []
    lines, current = [], indent + words[0]
    for word in words[1:]:
        if len(current) + 1 + len(word) <= width:
            current = f"{current} {word}"
        else:
            lines.append(current)
            current = indent + "  " + word
    lines.append(current)
    return lines


def render_text(summary: dict, width: int = 78) -> str:
    """Fixed-width rendering for a terminal.

    No colour and no box-drawing: this has to survive a pipe, a CI log,
    and a narrow pane. The columns are ordered so the eye lands on the
    decision before the number, because the number is the part that
    tempts a reader into a conclusion the evidence does not support.
    """
    lines: List[str] = []
    head = f"{summary['overall'].upper()}"
    if summary.get("path"):
        head = f"{head}  {summary['path']}"
    lines.append(head[:width])

    gate = summary.get("gate") or {}
    gate_line = f"gate: {gate.get('decision', '?')} (policy: {gate.get('policy', '?')}"
    gate_line += ", advisory)" if gate.get("advisory") else ")"
    lines.append(gate_line[:width])

    if summary.get("workmanship") or summary.get("goal_attainment"):
        lines.append(
            f"workmanship: {summary.get('workmanship') or '-'}"
            f"    goal attainment: {summary.get('goal_attainment') or '-'}"[:width]
        )
    lines.append("")

    lines.append(f"  {'CATEGORY':<26}{'DECISION':<14}{'EVIDENCE':<15}{'SCORE':>12}")
    lines.append("  " + "-" * (26 + 14 + 15 + 12))
    for entry in summary["categories"]:
        decision = _LABEL.get(entry["decision"], entry["decision"])
        # The number's own grade, not the row's. Every score here comes
        # from the scorecard and is lexical, so a bare "100" printed on a
        # row whose EVIDENCE column reads `authoritative` invites exactly
        # the reading G-05 forbids: a lint metric taken for a semantic
        # fact. The grade rides with the value.
        score = (
            "-"
            if entry["score"] is None
            else f"{entry['score']:.0f} ({entry['score_evidence']})"
        )
        evidence = entry["evidence"]
        if entry.get("coverage") == "partial" and evidence != "none":
            evidence = f"{evidence}*"
        lines.append(
            f"  {entry['title'][:25]:<26}{decision:<14}{evidence:<15}{score:>12}"
        )

    # Why each row that did not pass came out that way. The table has
    # room for a decision and a number, not a reason, and a reader who
    # can see `FAIL` but not what caused it has to go and run something
    # else — which for a blocking critical failure meant the cause
    # appeared on no surface this module renders.
    #
    # Inconclusive rows carrying findings are included for the same
    # reason. `security` stays inconclusive under heuristic signals by
    # design, so without this a resource with four safety hits rendered
    # identically to one with none: same word, same blank score column.
    notable = [
        e for e in summary["categories"]
        if e["decision"] == CAT_FAIL
        or (e["decision"] == CAT_INCONCLUSIVE and e["findings"])
    ]
    if notable:
        lines.append("")
        for entry in notable:
            lines.extend(_wrap(f"{entry['title']}: {entry['detail']}", width))

    lines.append("")
    scope = summary["dimension_scope"]
    lines.extend(_wrap(f"scope: {scope['statement']}", width))
    if any(entry.get("coverage") == "partial" for entry in summary["categories"]):
        lines.append("  * partial coverage - see limitation for what is excluded")
    if summary.get("lint_score") is not None:
        lines.append(
            f"  lint score {summary['lint_score']:.1f} (heuristic, advisory)"
        )
    return "\n".join(lines)


def render_rows(summary: dict) -> List[Dict[str, object]]:
    """Flat rows for a GUI table.

    Deliberately not the same structure as ``categories``: a table wants
    display strings and a sort key, and a GUI that has to re-derive
    "should this row be red" from four fields will eventually get it
    wrong in a way the tests here cannot see.
    """
    rows: List[Dict[str, object]] = []
    for entry in summary["categories"]:
        rows.append(
            {
                "key": entry["key"],
                "label": entry["title"],
                "decision": entry["decision"],
                "severity": _RANK[entry["decision"]],
                "blocking": entry["decision"] == CAT_FAIL,
                "assessed": entry["decision"] in (CAT_PASS, CAT_FAIL),
                "evidence": entry["evidence"],
                "score": entry["score"],
                "score_evidence": entry["score_evidence"],
                "detail": entry["detail"],
                "limitation": entry["limitation"],
            }
        )
    return rows
