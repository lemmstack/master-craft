"""Tests for the optional judge adapter.

The harness core never requires an LLM. When an orchestrator wants
semantic judgment it plugs a judge callable into CachedJudge, which
makes results replay-deterministic via a content-addressed cache.
"""
import json

from aiharness.judge import CachedJudge, JudgeDecision, majority_vote

PROVENANCE = {
    "provider": "fixture",
    "model": "scripted-judge",
    "settings": {"temperature": 0},
    "judge_version": "1",
}


def make_judge(winner="candidate", calls=None):
    def judge(baseline, candidate, rubric):
        if calls is not None:
            calls.append((baseline, candidate, rubric))
        return JudgeDecision(winner=winner, rationale="stub rationale")

    return judge


class TestJudgeDecision:
    def test_invalid_winner_rejected(self):
        import pytest

        with pytest.raises(ValueError):
            JudgeDecision(winner="both", rationale="x")

    def test_as_dict(self):
        d = JudgeDecision(winner="tie", rationale="equal").as_dict()
        assert d == {"winner": "tie", "rationale": "equal"}


class TestCachedJudge:
    def test_first_call_invokes_judge_and_caches(self, tmp_path):
        calls = []
        cache = tmp_path / "judge-cache.json"
        judge = CachedJudge(
            make_judge(calls=calls), str(cache), provenance=PROVENANCE
        )
        d1 = judge.compare("base text", "cand text", "which is clearer?")
        d2 = judge.compare("base text", "cand text", "which is clearer?")
        assert d1.winner == d2.winner == "candidate"
        assert len(calls) == 1  # second call served from cache
        assert cache.exists()

    def test_cache_survives_new_instance(self, tmp_path):
        cache = tmp_path / "judge-cache.json"
        CachedJudge(
            make_judge(winner="baseline"), str(cache), provenance=PROVENANCE
        ).compare("a", "b", "r")
        calls = []
        # A different underlying judge would answer differently, but the
        # cache pins the original decision: replay-deterministic.
        judge2 = CachedJudge(
            make_judge(winner="candidate", calls=calls),
            str(cache),
            provenance=PROVENANCE,
        )
        decision = judge2.compare("a", "b", "r")
        assert decision.winner == "baseline"
        assert calls == []

    def test_different_inputs_get_different_cache_entries(self, tmp_path):
        cache = tmp_path / "judge-cache.json"
        judge = CachedJudge(make_judge(), str(cache), provenance=PROVENANCE)
        judge.compare("a", "b", "r1")
        judge.compare("a", "b", "r2")
        data = json.loads(cache.read_text())
        assert len(data) == 2

    def test_corrupt_cache_is_rebuilt(self, tmp_path):
        cache = tmp_path / "judge-cache.json"
        cache.write_text("{corrupt")
        judge = CachedJudge(make_judge(), str(cache), provenance=PROVENANCE)
        decision = judge.compare("a", "b", "r")
        assert decision.winner == "candidate"
        assert json.loads(cache.read_text())


class TestMajorityVote:
    def test_clear_majority(self):
        decisions = [
            JudgeDecision("candidate", "1"),
            JudgeDecision("candidate", "2"),
            JudgeDecision("baseline", "3"),
        ]
        assert majority_vote(decisions) == "candidate"

    def test_tie_returns_tie(self):
        decisions = [JudgeDecision("candidate", "1"), JudgeDecision("baseline", "2")]
        assert majority_vote(decisions) == "tie"

    def test_empty_returns_tie(self):
        assert majority_vote([]) == "tie"
