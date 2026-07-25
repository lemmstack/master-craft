"""Scorecard aggregation: run every analyzer and compute a weighted total."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from aiharness.detect import Resource
from aiharness.metrics import MetricResult, run_analyzers, token_estimate, words_of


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


@dataclass
class Scorecard:
    path: str
    resource_type: str
    total: float
    metrics: List[MetricResult]
    token_estimate: int
    word_count: int

    @property
    def grade(self) -> str:
        return grade_for(self.total)

    def as_dict(self) -> dict:
        return {
            "path": self.path,
            "resource_type": self.resource_type,
            "total": round(self.total, 4),
            "grade": self.grade,
            "token_estimate": self.token_estimate,
            "word_count": self.word_count,
            "metrics": [m.as_dict() for m in self.metrics],
        }


def build_scorecard(resource: Resource) -> Scorecard:
    metrics = run_analyzers(resource)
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
    )
