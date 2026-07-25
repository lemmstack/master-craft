"""Compare two versions of a resource and reach a verdict.

The verdict is a pure function of the two scorecards:

- ``improved``  — weighted total rose beyond the neutral band
- ``degraded``  — weighted total fell beyond the neutral band
- ``mixed``     — total stayed within the band but individual metrics
                  moved significantly in both directions
- ``neutral``   — nothing moved significantly
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import List

from aiharness.detect import Resource
from aiharness.scorecard import Scorecard, build_scorecard

NEUTRAL_BAND = 1.0  # total-delta magnitude considered "no real change"
SIGNIFICANT_METRIC_DELTA = 5.0  # per-metric movement worth reporting


class Verdict(str, enum.Enum):
    IMPROVED = "improved"
    DEGRADED = "degraded"
    MIXED = "mixed"
    NEUTRAL = "neutral"


@dataclass
class MetricDelta:
    id: str
    name: str
    baseline_score: float
    candidate_score: float
    delta: float
    weight: float

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "baseline_score": round(self.baseline_score, 4),
            "candidate_score": round(self.candidate_score, 4),
            "delta": round(self.delta, 4),
            "weight": self.weight,
        }


@dataclass
class Comparison:
    verdict: Verdict
    total_delta: float
    baseline: Scorecard
    candidate: Scorecard
    metric_deltas: List[MetricDelta] = field(default_factory=list)
    improvements: List[MetricDelta] = field(default_factory=list)
    regressions: List[MetricDelta] = field(default_factory=list)
    critical_regressions: List[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "verdict": self.verdict.value,
            "total_delta": round(self.total_delta, 4),
            "baseline": self.baseline.as_dict(),
            "candidate": self.candidate.as_dict(),
            "metric_deltas": [d.as_dict() for d in self.metric_deltas],
            "improvements": [d.id for d in self.improvements],
            "regressions": [d.id for d in self.regressions],
            "critical_regressions": list(self.critical_regressions),
        }


def compare_scorecards(
    baseline: Scorecard,
    candidate: Scorecard,
    neutral_band: float = NEUTRAL_BAND,
    significant_metric_delta: float = SIGNIFICANT_METRIC_DELTA,
) -> Comparison:
    by_id = {m.id: m for m in baseline.metrics}
    deltas: List[MetricDelta] = []
    for cand_metric in candidate.metrics:
        base_metric = by_id.get(cand_metric.id)
        if base_metric is None:
            continue
        weight = max(base_metric.weight, cand_metric.weight)
        deltas.append(
            MetricDelta(
                id=cand_metric.id,
                name=cand_metric.name,
                baseline_score=base_metric.score,
                candidate_score=cand_metric.score,
                delta=cand_metric.score - base_metric.score,
                weight=weight,
            )
        )
    deltas.sort(key=lambda d: d.id)
    significant = [
        d for d in deltas if d.weight > 0 and abs(d.delta) >= significant_metric_delta
    ]
    improvements = [d for d in significant if d.delta > 0]
    regressions = [d for d in significant if d.delta < 0]

    # Non-compensable gate: a critical failure present in the candidate
    # but not in the baseline forces DEGRADED regardless of totals.
    baseline_criticals = {f["id"] for f in baseline.critical_failures}
    critical_regressions = sorted(
        f["id"]
        for f in candidate.critical_failures
        if f["id"] not in baseline_criticals
    )

    total_delta = candidate.total - baseline.total
    if critical_regressions:
        verdict = Verdict.DEGRADED
    elif total_delta >= neutral_band:
        verdict = Verdict.IMPROVED
    elif total_delta <= -neutral_band:
        verdict = Verdict.DEGRADED
    elif improvements and regressions:
        verdict = Verdict.MIXED
    else:
        verdict = Verdict.NEUTRAL

    return Comparison(
        verdict=verdict,
        total_delta=total_delta,
        baseline=baseline,
        candidate=candidate,
        metric_deltas=deltas,
        improvements=improvements,
        regressions=regressions,
        critical_regressions=critical_regressions,
    )


def compare_resources(
    baseline: Resource,
    candidate: Resource,
    neutral_band: float = NEUTRAL_BAND,
    significant_metric_delta: float = SIGNIFICANT_METRIC_DELTA,
) -> Comparison:
    return compare_scorecards(
        build_scorecard(baseline),
        build_scorecard(candidate),
        neutral_band=neutral_band,
        significant_metric_delta=significant_metric_delta,
    )

