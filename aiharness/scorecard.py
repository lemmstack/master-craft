"""Scorecard aggregation: weighted quality total plus a separate,
non-compensable validity status.

The weighted total is a *quality* signal. Validity is computed
independently from critical rules — an unresolved placeholder or broken
link cannot be offset by good prose elsewhere. An invalid resource's
grade is capped at F regardless of its numeric total.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from aiharness.detect import Resource
from aiharness.metrics import (
    MetricResult,
    run_analyzers,
    token_estimate,
    words_of,
)

MIN_CONTENT_WORDS = 10


def grade_for(total: float) -> str:
    if total >= 90:
        return "A"
    if total >= 80:
        return "B"
    if total >= 70:
        return "C"
    if total >= 60:
        return "D"
    return "F"


def _critical_failures(resource: Resource, metrics: List[MetricResult]) -> List[dict]:
    """Non-compensable validity rules. Each failure is a dict with a
    stable id and a human-readable message."""
    failures: List[dict] = []
    by_id = {m.id: m for m in metrics}

    body_words = len(words_of(resource.body))
    if body_words < MIN_CONTENT_WORDS:
        failures.append(
            {
                "id": "critical.insufficient_content",
                "message": (
                    f"body has only {body_words} words (minimum {MIN_CONTENT_WORDS}); "
                    "too little content to assess"
                ),
            }
        )

    fm = by_id.get("structure.frontmatter")
    if fm is not None and fm.weight > 0 and fm.score <= 20:
        failures.append(
            {
                "id": "critical.frontmatter_invalid",
                "message": "frontmatter is missing or fails to parse: "
                + "; ".join(fm.findings),
            }
        )

    # Contradiction detection is deliberately NOT critical: the
    # always/never heuristic can misread conditional rules ("Always X in
    # production" / "Never X in tests"), so it stays a scored warning.
    for metric_id, crit_id, label in (
        ("robustness.placeholders", "critical.placeholders", "unresolved placeholder"),
        ("robustness.links", "critical.broken_links", "broken internal link"),
    ):
        metric = by_id.get(metric_id)
        if metric is not None and metric.findings:
            failures.append(
                {
                    "id": crit_id,
                    "message": f"{len(metric.findings)} {label}(s): "
                    + "; ".join(metric.findings),
                }
            )
    failures.sort(key=lambda f: f["id"])
    return failures


@dataclass
class Scorecard:
    path: str
    resource_type: str
    total: float
    metrics: List[MetricResult]
    token_estimate: int
    word_count: int
    critical_failures: List[dict] = field(default_factory=list)
    suppressions: List[dict] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.critical_failures

    @property
    def grade(self) -> str:
        if not self.valid:
            return "F"
        return grade_for(self.total)

    def as_dict(self) -> dict:
        return {
            "path": self.path,
            "resource_type": self.resource_type,
            "total": round(self.total, 4),
            "grade": self.grade,
            "valid": self.valid,
            "critical_failures": [dict(f) for f in self.critical_failures],
            "suppressions": [dict(s) for s in self.suppressions],
            "token_estimate": self.token_estimate,
            "word_count": self.word_count,
            "metrics": [m.as_dict() for m in self.metrics],
        }


def build_scorecard(resource: Resource, as_of: str | None = None) -> Scorecard:
    from aiharness.suppressions import active_rule_ids, parse_suppressions

    metrics = run_analyzers(resource)
    suppressions = parse_suppressions(resource.raw, as_of=as_of)
    suppressed_ids = active_rule_ids(suppressions)
    if suppressed_ids:
        for m in metrics:
            if m.id in suppressed_ids:
                m.score = 100.0
                m.findings = []
    applicable = [m for m in metrics if m.weight > 0]
    weight_sum = sum(m.weight for m in applicable)
    total = (
        sum(m.score * m.weight for m in applicable) / weight_sum
        if weight_sum
        else 100.0
    )
    return Scorecard(
        path=resource.path,
        resource_type=resource.type.value,
        total=total,
        metrics=metrics,
        token_estimate=token_estimate(resource.raw),
        word_count=len(words_of(resource.raw)),
        critical_failures=_critical_failures(resource, metrics),
        suppressions=[s.as_dict() for s in suppressions],
    )
