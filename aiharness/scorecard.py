"""Scorecard aggregation with separate non-compensable validity."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from aiharness.detect import Resource, ResourceType
from aiharness.metrics import MetricResult, run_analyzers, token_estimate, words_of

MIN_CONTENT_WORDS = 10
CATASTROPHIC_METRIC_THRESHOLD = 20.0
CATASTROPHIC_TOTAL_CAP = 69.0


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
    failures: List[dict] = []
    by_id = {metric.id: metric for metric in metrics}
    body_words = len(words_of(resource.body))
    if resource.type is not ResourceType.CONFIG and body_words < MIN_CONTENT_WORDS:
        failures.append(
            {
                "id": "critical.insufficient_content",
                "message": (
                    f"body has only {body_words} words (minimum {MIN_CONTENT_WORDS}); "
                    "too little content to assess"
                ),
            }
        )

    frontmatter = by_id.get("structure.frontmatter")
    if frontmatter is not None and frontmatter.weight > 0 and frontmatter.score <= 20:
        failures.append(
            {
                "id": "critical.frontmatter_invalid",
                "message": "frontmatter is missing or fails to parse: "
                + "; ".join(frontmatter.findings),
            }
        )

    for metric_id, critical_id, label in (
        ("robustness.placeholders", "critical.placeholders", "unresolved placeholder"),
        ("robustness.links", "critical.broken_links", "broken internal link"),
    ):
        metric = by_id.get(metric_id)
        if metric is not None and metric.findings:
            failures.append(
                {
                    "id": critical_id,
                    "message": f"{len(metric.findings)} {label}(s): "
                    + "; ".join(metric.findings),
                }
            )
    failures.sort(key=lambda failure: failure["id"])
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
    # Weighted mean before the catastrophic cap. ``total`` saturates at
    # CATASTROPHIC_TOTAL_CAP, so two revisions that both carry the same
    # catastrophic metric report an identical ``total`` however much the
    # rest of the resource changed. Comparisons read this field instead,
    # which keeps a real improvement visible while the cap still governs
    # the reported score and grade.
    uncapped_total: float = 0.0

    @property
    def valid(self) -> bool:
        return not self.critical_failures

    @property
    def grade(self) -> str:
        return "F" if not self.valid else grade_for(self.total)

    def as_dict(self) -> dict:
        return {
            "path": self.path,
            "resource_type": self.resource_type,
            "total": round(self.total, 4),
            "uncapped_total": round(self.uncapped_total, 4),
            "grade": self.grade,
            "valid": self.valid,
            "critical_failures": [dict(failure) for failure in self.critical_failures],
            "suppressions": [dict(suppression) for suppression in self.suppressions],
            "token_estimate": self.token_estimate,
            "word_count": self.word_count,
            "metrics": [metric.as_dict() for metric in self.metrics],
        }


def build_scorecard(resource: Resource, as_of: str | None = None) -> Scorecard:
    from aiharness.suppressions import active_rule_ids, parse_suppressions

    metrics = run_analyzers(resource)
    critical_failures = _critical_failures(resource, metrics)
    suppressions = parse_suppressions(resource.raw, as_of=as_of)
    suppressed_ids = active_rule_ids(suppressions)
    if suppressed_ids:
        for metric in metrics:
            if metric.id in suppressed_ids:
                metric.details = dict(metric.details)
                metric.details.update(
                    {
                        "suppressed": True,
                        "original_score": metric.score,
                        "original_weight": metric.weight,
                    }
                )
                metric.weight = 0.0

    applicable = [metric for metric in metrics if metric.weight > 0]
    weight_sum = sum(metric.weight for metric in applicable)
    total = (
        sum(metric.score * metric.weight for metric in applicable) / weight_sum
        if weight_sum
        else 100.0
    )
    uncapped_total = total
    catastrophic = [
        metric for metric in applicable
        if metric.findings and metric.score < CATASTROPHIC_METRIC_THRESHOLD
    ]
    if catastrophic:
        total = min(total, CATASTROPHIC_TOTAL_CAP)

    return Scorecard(
        path=resource.path,
        resource_type=resource.type.value,
        total=total,
        uncapped_total=uncapped_total,
        metrics=metrics,
        token_estimate=token_estimate(resource.raw),
        word_count=len(words_of(resource.raw)),
        critical_failures=critical_failures,
        suppressions=[suppression.as_dict() for suppression in suppressions],
    )
