"""Optional judge adapter for semantic comparisons.

The deterministic core never calls a model. When an orchestrator wants a
semantic opinion ("which of these two prompts elicits better behavior?")
it supplies a judge callable — typically an LLM invocation at
temperature 0 — and wraps it in :class:`CachedJudge`.

Determinism and provenance model:

- The cache key is a SHA-256 over baseline, candidate, rubric, **and the
  judge's provenance** (model, version, settings, judge implementation
  version — whatever the caller declares). Changing the judge procedure
  therefore never reuses stale decisions.
- Each cache entry records the provenance it was produced under, so
  entries are auditable and can be migrated or invalidated offline.
- Malformed cache entries are treated as misses and recomputed, never
  silently accepted.
- A committed cache makes CI *replays* deterministic. It does not make
  the original model call reproducible or correct — temperature 0
  reduces but does not eliminate provider-side nondeterminism, which is
  why provenance is recorded and why merge-blocking judgments should use
  :meth:`CachedJudge.compare_debiased` and/or :func:`majority_vote` over
  multiple samples.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

from aiharness.determinism import content_hash

VALID_WINNERS = ("baseline", "candidate", "tie")
CACHE_SCHEMA_VERSION = 2
REQUIRED_JUDGE_PROVENANCE = frozenset(
    {"provider", "model", "settings", "judge_version"}
)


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

_SWAPPED = {"baseline": "candidate", "candidate": "baseline", "tie": "tie"}


class CachedJudge:
    """Wrap a judge callable with a provenance-aware, content-addressed
    decision cache."""

    def __init__(
        self,
        judge: JudgeFn,
        cache_path: str,
        provenance: Optional[dict] = None,
    ):
        if not isinstance(provenance, dict) or not provenance:
            raise ValueError(
                "judge provenance is required and must include provider, model, "
                "settings, and judge_version"
            )
        missing = sorted(REQUIRED_JUDGE_PROVENANCE - set(provenance))
        if missing:
            raise ValueError(f"judge provenance is missing required key(s) {missing}")
        for field in ("provider", "model", "judge_version"):
            if not isinstance(provenance[field], str) or not provenance[field]:
                raise ValueError(
                    f"judge provenance {field!r} must be a non-empty string"
                )
        if not isinstance(provenance["settings"], dict):
            raise ValueError("judge provenance 'settings' must be an object")
        try:
            canonical_provenance = json.loads(
                json.dumps(provenance, sort_keys=True, allow_nan=False)
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("judge provenance must be JSON-serializable") from exc
        self._judge = judge
        self._cache_path = Path(cache_path)
        self._provenance = canonical_provenance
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

    def _valid_entry(self, entry) -> bool:
        return (
            isinstance(entry, dict)
            and entry.get("winner") in VALID_WINNERS
            and isinstance(entry.get("rationale"), str)
            and entry.get("cache_schema_version") == CACHE_SCHEMA_VERSION
            and entry.get("provenance") == self._provenance
        )

    def compare(self, baseline: str, candidate: str, rubric: str) -> JudgeDecision:
        key = content_hash(
            {
                "baseline": baseline,
                "candidate": candidate,
                "rubric": rubric,
                "provenance": self._provenance,
                "cache_schema_version": CACHE_SCHEMA_VERSION,
            }
        )
        entry = self._cache.get(key)
        if entry is not None and self._valid_entry(entry):
            return JudgeDecision(winner=entry["winner"], rationale=entry["rationale"])
        decision = self._judge(baseline, candidate, rubric)
        self._cache[key] = {
            **decision.as_dict(),
            "provenance": self._provenance,
            "cache_schema_version": CACHE_SCHEMA_VERSION,
        }
        self._save()
        return decision

    def compare_debiased(
        self, baseline: str, candidate: str, rubric: str
    ) -> JudgeDecision:
        """Run the comparison in both presentation orders; a winner is
        only declared when the two orders agree (guards against position
        bias). Disagreement yields 'tie'."""
        forward = self.compare(baseline, candidate, rubric)
        backward = self.compare(candidate, baseline, rubric)
        backward_normalized = _SWAPPED[backward.winner]
        if forward.winner == backward_normalized:
            return forward
        return JudgeDecision(
            winner="tie",
            rationale=(
                "presentation orders disagree "
                f"(forward={forward.winner}, backward={backward_normalized}); "
                "possible position bias"
            ),
        )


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
