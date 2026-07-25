"""Optional judge adapter for semantic comparisons.

The deterministic core never calls a model. When an orchestrator wants a
semantic opinion ("which of these two prompts elicits better behavior?")
it supplies a judge callable — typically an LLM invocation at
temperature 0 — and wraps it in :class:`CachedJudge`. The cache is
content-addressed (SHA-256 over baseline, candidate, and rubric), so:

- a repeated evaluation of the same pair never re-queries the model, and
- committing the cache file to the repository makes CI replays of past
  judgments fully deterministic.

``majority_vote`` aggregates several decisions (e.g. N samples or N
distinct rubrics) into one winner, biasing toward "tie" on ambiguity.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List

from aiharness.determinism import content_hash

VALID_WINNERS = ("baseline", "candidate", "tie")


@dataclass
class JudgeDecision:
    winner: str
    rationale: str

    def __post_init__(self):
        if self.winner not in VALID_WINNERS:
            raise ValueError(
                f"winner must be one of {VALID_WINNERS}, got {self.winner!r}"
            )

    def as_dict(self) -> dict:
        return {"winner": self.winner, "rationale": self.rationale}


JudgeFn = Callable[[str, str, str], JudgeDecision]


class CachedJudge:
    """Wrap a judge callable with a content-addressed decision cache."""

    def __init__(self, judge: JudgeFn, cache_path: str):
        self._judge = judge
        self._cache_path = Path(cache_path)
        self._cache = self._load()

    def _load(self) -> dict:
        if self._cache_path.exists():
            try:
                data = json.loads(self._cache_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except json.JSONDecodeError:
                pass
        return {}

    def _save(self) -> None:
        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        self._cache_path.write_text(
            json.dumps(self._cache, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )

    def compare(self, baseline: str, candidate: str, rubric: str) -> JudgeDecision:
        key = content_hash(
            {"baseline": baseline, "candidate": candidate, "rubric": rubric}
        )
        if key in self._cache:
            entry = self._cache[key]
            return JudgeDecision(winner=entry["winner"], rationale=entry["rationale"])
        decision = self._judge(baseline, candidate, rubric)
        self._cache[key] = decision.as_dict()
        self._save()
        return decision


def majority_vote(decisions: List[JudgeDecision]) -> str:
    """Aggregate decisions into a single winner; ambiguity yields 'tie'."""
    if not decisions:
        return "tie"
    counts = {w: 0 for w in VALID_WINNERS}
    for d in decisions:
        counts[d.winner] += 1
    if counts["candidate"] > counts["baseline"]:
        return "candidate"
    if counts["baseline"] > counts["candidate"]:
        return "baseline"
    return "tie"
