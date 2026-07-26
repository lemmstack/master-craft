"""Compare two versions of a resource and reach a verdict.

The verdict is a pure function of the two scorecards, and it answers one
question only: *which way did the weighted prose score move?* It is not a
statement about whether the candidate passes policy — a change that
repairs three of four defects moves upward even though the resource still
fails its gate. :func:`aiharness.orchestrator.evaluate_change` keeps the
two separate as ``direction`` and ``verdict``.

- ``improved``  — weighted total rose beyond the neutral band
- ``degraded``  — weighted total fell beyond the neutral band
- ``mixed``     — total stayed within the band but individual metrics
                  moved significantly in both directions
- ``neutral``   — nothing moved significantly

It is also not a statement that the resource got better, and this module
used to say it was. The metrics are lexical: rewriting every instruction
in a skill into its destructive opposite leaves the token distribution
almost untouched and reports ``neutral``, which in a gate is a pass.
:mod:`aiharness.churn` measures the other half — how much of the operative
instruction set the edit actually touched — and
:func:`aiharness.orchestrator.evaluate_change` reports the two together, so
a movement of nothing across a wholesale rewrite is declared rather than
returned as a result.

Movement is measured on the uncapped weighted total so that a defect the
change did not fix cannot flatten the signal (see ``uncapped_total``).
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
    resolved_criticals: List[str] = field(default_factory=list)
    uncapped_delta: float = 0.0
    unsuppressed_delta: float = 0.0
    comparable: bool = True

    def as_dict(self) -> dict:
        return {
            "verdict": self.verdict.value,
            "total_delta": round(self.total_delta, 4),
            "uncapped_delta": round(self.uncapped_delta, 4),
            "unsuppressed_delta": round(self.unsuppressed_delta, 4),
            "comparable": self.comparable,
            "resolved_criticals": list(self.resolved_criticals),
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
    # but not in the baseline forces DEGRADED regardless of totals. The
    # reverse — a critical failure the change resolved — is reported so
    # that repairing a defect is visible rather than merely "not a
    # regression".
    baseline_criticals = {f["id"] for f in baseline.critical_failures}
    candidate_criticals = {f["id"] for f in candidate.critical_failures}
    critical_regressions = sorted(candidate_criticals - baseline_criticals)
    resolved_criticals = sorted(baseline_criticals - candidate_criticals)

    total_delta = candidate.total - baseline.total
    # ``total`` saturates at the catastrophic cap, so an unfixed
    # catastrophic metric would flatten every other movement to a delta of
    # zero and report a genuine improvement as neutral.
    uncapped_delta = candidate.uncapped_total - baseline.uncapped_total
    # Direction reads the *unsuppressed* uncapped totals. Suppression
    # removes a metric from the weighted mean, which raises the mean
    # whenever the suppressed metric scored below average — so a change
    # whose only edit is adding suppression comments would otherwise
    # report itself as an improvement, and an agent optimizing against
    # this harness would learn to write suppressions instead of better
    # instructions. Suppression still governs the reported score and the
    # policy gate; it is simply invisible to the movement signal.
    unsuppressed_delta = (
        candidate.unsuppressed_total - baseline.unsuppressed_total
    )

    # Two revisions classified as different resource types were scored
    # against different weight profiles and budgets, so the delta between
    # them is not a measurement of the change.
    comparable = baseline.resource_type == candidate.resource_type

    if critical_regressions:
        verdict = Verdict.DEGRADED
    elif unsuppressed_delta >= neutral_band:
        verdict = Verdict.IMPROVED
    elif unsuppressed_delta <= -neutral_band:
        verdict = Verdict.DEGRADED
    elif improvements and regressions:
        verdict = Verdict.MIXED
    elif resolved_criticals:
        verdict = Verdict.IMPROVED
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
        resolved_criticals=resolved_criticals,
        uncapped_delta=uncapped_delta,
        unsuppressed_delta=unsuppressed_delta,
        comparable=comparable,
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

