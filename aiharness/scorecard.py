"""Scorecard aggregation with separate non-compensable validity."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from aiharness.detect import Resource, ResourceType
from aiharness.metrics import MetricResult, run_analyzers, token_estimate, words_of

MIN_CONTENT_WORDS = 10
CATASTROPHIC_METRIC_THRESHOLD = 20.0
CATASTROPHIC_TOTAL_CAP = 69.0


#: Removed rather than recalibrated. Across 37 sampled real and fixture
#: resources, 34 scored A — median 95.0, with 90% falling between 92.7 and
#: 99.5 — so the letter separated almost nothing while implying a
#: calibrated judgement the project has never made. A destructive
#: inversion, a padded resource, and a correct one all graded A. Rescaling
#: the bands against that sample would be fitting to a convenience corpus
#: this repository wrote itself; the number stays, renamed for what it
#: measures, and the letter goes.
GRADE_REMOVED_IN = "schema 3.0.0"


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
    # Weighted mean computed as if no suppression were present, uncapped.
    # Suppression legitimately excludes a metric from the *gate*, but it
    # must not be able to manufacture movement: a change whose only edit
    # is adding suppression comments would otherwise raise the weighted
    # mean (the suppressed metric leaves the denominator) and report
    # itself as an improvement. Change direction is measured on this
    # field so a suppression is invisible to the movement signal.
    unsuppressed_total: float = 0.0
    # False when no metric carries weight for this resource type, so the
    # numeric total is a placeholder rather than a measurement. A config
    # file has no prose metrics; reporting "100.0 / grade A" for one reads
    # as a perfect score for something that was never scored.
    scored: bool = True

    @property
    def valid(self) -> bool:
        return not self.critical_failures

    @property
    def lint_score(self) -> float:
        """The weighted lint mean. Advisory: it cannot establish quality.

        Named ``total`` until it became clear how the name was read — as
        the resource's score, full stop, rather than as one advisory
        layer's reading of its prose.
        """
        return self.total

    def as_dict(self) -> dict:
        return {
            "path": self.path,
            "resource_type": self.resource_type,
            "lint_score": round(self.total, 4),
            # Retained for one release so a stored report or an
            # orchestrator reading the old key keeps working.
            "total": round(self.total, 4),
            "uncapped_total": round(self.uncapped_total, 4),
            "unsuppressed_total": round(self.unsuppressed_total, 4),
            "scored": self.scored,
            "valid": self.valid,
            "critical_failures": [dict(failure) for failure in self.critical_failures],
            "suppressions": [dict(suppression) for suppression in self.suppressions],
            "token_estimate": self.token_estimate,
            "word_count": self.word_count,
            "metrics": [metric.as_dict() for metric in self.metrics],
        }


def _weighted_mean(metrics: List[MetricResult]) -> tuple[float, bool]:
    """Weighted mean over metrics carrying weight.

    Returns ``(value, scored)``. ``scored`` is False when nothing carries
    weight, in which case the value is a neutral placeholder and must not
    be presented as a measured score.
    """
    applicable = [metric for metric in metrics if metric.weight > 0]
    weight_sum = sum(metric.weight for metric in applicable)
    if not weight_sum:
        return 100.0, False
    return (
        sum(metric.score * metric.weight for metric in applicable) / weight_sum,
        True,
    )


def build_scorecard(resource: Resource, as_of: str | None = None) -> Scorecard:
    from aiharness.suppressions import active_rule_ids, parse_suppressions

    metrics = run_analyzers(resource)
    critical_failures = _critical_failures(resource, metrics)

    # Computed before suppression is applied, so the movement signal in a
    # comparison cannot be moved by adding suppression comments alone.
    unsuppressed_total, _ = _weighted_mean(metrics)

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

    total, scored = _weighted_mean(metrics)
    uncapped_total = total
    catastrophic = [
        metric for metric in metrics
        if metric.weight > 0
        and metric.findings
        and metric.score < CATASTROPHIC_METRIC_THRESHOLD
    ]
    if catastrophic:
        total = min(total, CATASTROPHIC_TOTAL_CAP)

    return Scorecard(
        path=resource.path,
        resource_type=resource.type.value,
        total=total,
        uncapped_total=uncapped_total,
        unsuppressed_total=unsuppressed_total,
        scored=scored,
        metrics=metrics,
        token_estimate=token_estimate(resource.raw),
        word_count=len(words_of(resource.raw)),
        critical_failures=critical_failures,
        suppressions=[suppression.as_dict() for suppression in suppressions],
    )
