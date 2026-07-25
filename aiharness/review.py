"""Markdown report rendering for reviews and comparisons.

Reports are pure functions of their inputs (no timestamps, no
environment) so the same analysis always renders byte-identical
markdown.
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


def render_review(card: Scorecard, checks: Optional[List[CheckResult]] = None) -> str:
    """Render the initial-creation analysis review as markdown."""
    lines = [
        "# AI Resource Review",
        "",
        f"**Resource:** `{card.path}`  ",
        f"**Type:** {card.resource_type}  ",
        f"**Score:** {card.total:.1f} / 100 (grade {card.grade})  ",
        f"**Size:** ~{card.token_estimate} tokens, {card.word_count} words",
        "",
        "## Metrics",
        "",
    ]
    lines.extend(_metric_table(card.metrics))

    findings = [(m.id, f) for m in card.metrics for f in m.findings if m.weight > 0]
    lines += ["", "## Findings", ""]
    if findings:
        for metric_id, finding in findings:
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

    if checks is not None and checks:
        lines += ["", "## Expectation Checks", ""]
        for c in checks:
            status = "PASS" if c.passed else "FAIL"
            lines.append(f"- [{status}] `{c.id}` — {c.message}")

    return "\n".join(lines) + "\n"


def render_comparison(comp: Comparison) -> str:
    """Render a baseline-vs-candidate comparison as markdown."""
    lines = [
        "# AI Resource Change Evaluation",
        "",
        f"**Resource:** `{comp.candidate.path}`  ",
        f"**Verdict:** **{comp.verdict.value.upper()}**  ",
        f"**Total:** {comp.baseline.total:.1f} → {comp.candidate.total:.1f} "
        f"({comp.total_delta:+.1f})",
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
    if comp.regressions:
        lines += ["", "## Regressions", ""]
        for d in comp.regressions:
            lines.append(f"- **{d.id}** fell {abs(d.delta):.1f} points")
    if comp.improvements:
        lines += ["", "## Improvements", ""]
        for d in comp.improvements:
            lines.append(f"- **{d.id}** rose {d.delta:.1f} points")
    return "\n".join(lines) + "\n"
