"""Markdown report rendering for reviews and comparisons.

Reports are pure functions of their inputs (no timestamps, no
environment) so the same analysis always renders byte-identical
markdown. Comparison reports render the *final gated* verdict — the
markdown can never disagree with the JSON payload or the exit code.
"""
from __future__ import annotations

from typing import List, Optional

from aiharness.comparison import Comparison
from aiharness.expectations import CheckResult
from aiharness.scorecard import Scorecard


def _metric_table(metrics) -> List[str]:
    lines = [
        "| Metric | Score | Weight |",
        "|---|---:|---:|",
    ]
    for m in metrics:
        weight = f"{m.weight:g}" if m.weight > 0 else "n/a"
        lines.append(f"| {m.id} | {m.score:.1f} | {weight} |")
    return lines


def _checks_section(checks: List[CheckResult]) -> List[str]:
    lines = ["", "## Expectation Checks", ""]
    for c in checks:
        status = "PASS" if c.passed else "FAIL"
        lines.append(f"- [{status}] `{c.id}` — {c.message}")
    return lines


def _findings_section(findings) -> List[str]:
    lines = ["", "## Structured Findings", ""]
    for f in findings:
        location = f":{f.line}" if f.line else ""
        lines.append(
            f"- **{f.severity.upper()}** `{f.rule_id}` "
            f"({f.analysis_type}, confidence {f.confidence:g}){location} — {f.message}"
        )
        if f.remediation:
            lines.append(f"  - remediation: {f.remediation}")
    return lines


def render_review(
    card: Scorecard,
    checks: Optional[List[CheckResult]] = None,
    findings=None,
    provider: Optional[dict] = None,
    policy: Optional[dict] = None,
) -> str:
    """Render the initial-creation analysis review as markdown."""
    validity = "valid" if card.valid else "INVALID"
    provider_label = "generic"
    if provider and provider.get("name") != "generic":
        provider_label = f"{provider['standard']} ({provider['kind']})"
    # A resource type with no weighted metrics was never scored. Printing
    # "100.0 / 100 (grade A)" for it reads as a perfect result rather than
    # an absent one, and a reader has no way to tell the difference.
    score_line = (
        f"**Lint score:** {card.lint_score:.1f} / 100 (advisory)  "
        if card.scored
        else "**Score:** not scored — no lint metric applies to this resource type; "
        "it is governed by schema and repository validation only  "
    )
    lines = [
        "# AI Resource Review",
        "",
        f"**Resource:** `{card.path}`  ",
        f"**Type:** {card.resource_type}  ",
        f"**Provider:** {provider_label}  ",
        score_line,
        f"**Validity:** {validity}  ",
        f"**Size:** ~{card.token_estimate} tokens (chars/4 approximation), "
        f"{card.word_count} words",
        "",
    ]
    if policy:
        policy_status = "PASS" if policy["passed"] else "FAIL"
        lines.insert(
            7,
            f"**Policy:** {policy['name']} — {policy_status} "
            f"(minimum {policy['min_score']:.1f}, "
            f"require valid: {str(policy['require_valid']).lower()})  ",
        )
        if policy["failures"]:
            lines += ["## Policy Failures (non-compensable)", ""]
            lines.extend(f"- {failure}" for failure in policy["failures"])
            lines.append("")
    if card.critical_failures:
        lines += ["## Critical Failures (non-compensable)", ""]
        for failure in card.critical_failures:
            lines.append(f"- **{failure['id']}**: {failure['message']}")
        lines.append("")
    lines += ["## Metrics", ""]
    lines.extend(_metric_table(card.metrics))

    metric_findings = [
        (m.id, f) for m in card.metrics for f in m.findings if m.weight > 0
    ]
    lines += ["", "## Findings", ""]
    if metric_findings:
        for metric_id, finding in metric_findings:
            lines.append(f"- **{metric_id}**: {finding}")
    else:
        lines.append("No findings — all applicable metrics are clean.")

    lines += ["", "## Recommendations", ""]
    weak = sorted(
        (m for m in card.metrics if m.weight > 0 and m.score < 100),
        key=lambda m: (m.score * m.weight, m.id),
    )[:5]
    if weak:
        for m in weak:
            lines.append(
                f"- Improve **{m.name}** ({m.id}: {m.score:.1f}/100, weight {m.weight:g})"
            )
    else:
        lines.append("Nothing actionable — the resource scores 100 on every applicable metric.")

    if findings:
        lines.extend(_findings_section(findings))
    if card.suppressions:
        lines += ["", "## Suppressions", ""]
        for s in card.suppressions:
            status = "applied" if s["applied"] else f"NOT applied ({s['note']})"
            lines.append(f"- `{s['rule_id']}` — {status}; reason: {s['reason'] or '(none)'}")
    if checks:
        lines.extend(_checks_section(checks))

    return "\n".join(lines) + "\n"


def render_comparison(
    comp: Comparison,
    final_verdict: Optional[str] = None,
    checks: Optional[List[CheckResult]] = None,
    gate: Optional[str] = None,
    findings=None,
    policy: Optional[dict] = None,
    direction: Optional[str] = None,
    assessment=None,
    gaps=None,
) -> str:
    """Render a baseline-vs-candidate comparison as markdown.

    ``final_verdict``/``gate`` reflect post-gate outcomes (expectation
    failures, critical failures) so the report always matches the
    machine-readable verdict. ``direction`` is the movement between the
    two revisions, rendered alongside the verdict so a reader can tell
    an improvement that still fails its gate from an actual regression.

    ``direction`` is labelled for what it measures. It used to be printed
    as bare "**IMPROVED**", which reads as a claim that the resource got
    better; it is movement in a lexical prose score, and a reader who
    takes it for more than that is the failure this heading prevents.
    ``evidence`` names what the movement rests on.
    """
    verdict = (final_verdict or comp.verdict.value).upper()
    change = (direction or comp.verdict.value).upper()
    lines = [
        "# AI Resource Change Evaluation",
        "",
        f"**Resource:** `{comp.candidate.path}`  ",
        f"**Prose-signal movement:** **{change}**  ",
    ]
    if assessment is not None:
        # The three questions, in the order a reader needs them: what the
        # prose layer saw, what the layers concluded together, and what
        # the gate did about it.
        lines.append(
            f"**Quality direction:** **{assessment.direction.upper()}**  "
        )
        lines.append(
            f"**Policy decision:** **{assessment.decision.upper()}**"
            f"{' (advisory)' if assessment.advisory else ''}  "
        )
        for reason in assessment.reasons:
            lines.append(f"- {reason}")
    lines += [
        f"**Verdict:** **{verdict}**  ",
        f"**Lint score:** {comp.baseline.total:.1f} → {comp.candidate.total:.1f} "
        f"({comp.total_delta:+.1f}, advisory)",
    ]
    for gap in gaps or []:
        lines.append(
            f"**Gap `{gap.gap_id}`** ({gap.kind}): {gap.summary}. "
            f"Resolved by: {', '.join(gap.resolves_with)}."
        )
    if abs(comp.uncapped_delta - comp.total_delta) >= 0.05:
        lines.append(
            f"**Uncapped total:** {comp.baseline.uncapped_total:.1f} → "
            f"{comp.candidate.uncapped_total:.1f} ({comp.uncapped_delta:+.1f}) "
            "— the reported total is held at the catastrophic cap"
        )
    if abs(comp.unsuppressed_delta - comp.uncapped_delta) >= 0.05:
        # The reported total moved for a reason other than the text: a
        # suppression removed a metric from the weighted mean. Say so,
        # rather than letting the reader read it as improved writing.
        lines.append(
            f"**Measured movement:** {comp.unsuppressed_delta:+.1f} before "
            "suppression — the direction is measured with suppressions "
            "ignored, so a suppression cannot register as an improvement"
        )
    if not comp.comparable:
        lines.append(
            f"**Warning:** resource type changed "
            f"({comp.baseline.resource_type} → {comp.candidate.resource_type}); "
            "the two revisions were scored against different weight profiles, "
            "so the delta is not a like-for-like measurement"
        )
    if gate:
        lines.append(f"**Gate:** {gate} (non-compensable)")
    if policy:
        status = "PASS" if policy["passed"] else "FAIL"
        lines.append(
            f"**Policy:** {policy['name']} — {status} "
            f"(minimum {policy['min_score']:.1f}, "
            f"require valid: {str(policy['require_valid']).lower()})"
        )
    lines += [
        "",
        "## Metric deltas",
        "",
        "| Metric | Baseline | Candidate | Delta |",
        "|---|---:|---:|---:|",
    ]
    for d in comp.metric_deltas:
        marker = " ⚠" if d in comp.regressions else ""
        lines.append(
            f"| {d.id} | {d.baseline_score:.1f} | {d.candidate_score:.1f} "
            f"| {d.delta:+.1f}{marker} |"
        )
    if comp.critical_regressions:
        lines += ["", "## Critical regressions (non-compensable)", ""]
        by_id = {f["id"]: f for f in comp.candidate.critical_failures}
        for crit_id in comp.critical_regressions:
            message = by_id.get(crit_id, {}).get("message", "")
            lines.append(f"- **{crit_id}**: {message}")
    if policy and policy["failures"]:
        lines += ["", "## Policy failures (non-compensable)", ""]
        lines.extend(f"- {failure}" for failure in policy["failures"])
    if comp.regressions:
        lines += ["", "## Regressions", ""]
        for d in comp.regressions:
            lines.append(f"- **{d.id}** fell {abs(d.delta):.1f} points")
    if comp.improvements:
        lines += ["", "## Improvements", ""]
        for d in comp.improvements:
            lines.append(f"- **{d.id}** rose {d.delta:.1f} points")
    if comp.resolved_criticals:
        lines += ["", "## Resolved critical failures", ""]
        for crit_id in comp.resolved_criticals:
            lines.append(f"- **{crit_id}** no longer fails")
    if findings:
        lines.extend(_findings_section(findings))
    if checks:
        lines.extend(_checks_section(checks))
    return "\n".join(lines) + "\n"
