"""Tests for judge cache provenance, entry validation, and position-bias
debiasing (review finding 6)."""
import json

from aiharness.judge import CachedJudge, JudgeDecision


def make_judge(winner="candidate", calls=None):
    def judge(baseline, candidate, rubric):
        if calls is not None:
            calls.append((baseline, candidate, rubric))
        return JudgeDecision(winner=winner, rationale="stub")

    return judge


class TestProvenance:
    def test_different_provenance_gets_distinct_cache_entries(self, tmp_path):
        cache = tmp_path / "cache.json"
        j1 = CachedJudge(
            make_judge("baseline"), str(cache),
            provenance={"model": "claude-sonnet-5", "temperature": 0},
        )
        j1.compare("a", "b", "r")
        # Same inputs, different judge provenance: must NOT reuse the
        # stale decision.
        calls = []
        j2 = CachedJudge(
            make_judge("candidate", calls=calls), str(cache),
            provenance={"model": "claude-opus-5", "temperature": 0},
        )
        decision = j2.compare("a", "b", "r")
        assert decision.winner == "candidate"
        assert len(calls) == 1
        assert len(json.loads(cache.read_text())) == 2

    def test_provenance_recorded_in_cache_entry(self, tmp_path):
        cache = tmp_path / "cache.json"
        prov = {"model": "claude-sonnet-5", "judge_version": "2"}
        CachedJudge(make_judge(), str(cache), provenance=prov).compare("a", "b", "r")
        entry = next(iter(json.loads(cache.read_text()).values()))
        assert entry["provenance"] == prov
        assert entry["winner"] == "candidate"

    def test_no_provenance_still_works(self, tmp_path):
        cache = tmp_path / "cache.json"
        judge = CachedJudge(make_judge(), str(cache))
        assert judge.compare("a", "b", "r").winner == "candidate"


class TestEntryValidation:
    def test_malformed_cache_entry_is_recomputed(self, tmp_path):
        cache = tmp_path / "cache.json"
        judge = CachedJudge(make_judge("baseline"), str(cache))
        judge.compare("a", "b", "r")
        # Corrupt the stored winner.
        data = json.loads(cache.read_text())
        key = next(iter(data))
        data[key]["winner"] = "everyone"
        cache.write_text(json.dumps(data))
        fresh = CachedJudge(make_judge("baseline"), str(cache))
        decision = fresh.compare("a", "b", "r")
        assert decision.winner == "baseline"
        assert json.loads(cache.read_text())[key]["winner"] == "baseline"

    def test_non_dict_entry_is_recomputed(self, tmp_path):
        cache = tmp_path / "cache.json"
        judge = CachedJudge(make_judge(), str(cache))
        judge.compare("a", "b", "r")
        data = json.loads(cache.read_text())
        key = next(iter(data))
        data[key] = "garbage"
        cache.write_text(json.dumps(data))
        fresh = CachedJudge(make_judge(), str(cache))
        assert fresh.compare("a", "b", "r").winner == "candidate"


class TestDebiasedCompare:
    def test_position_biased_judge_yields_tie(self, tmp_path):
        # A judge that always favors whichever text is passed second
        # (pure position bias) must not produce a winner.
        def biased(baseline, candidate, rubric):
            return JudgeDecision(winner="candidate", rationale="second is best")

        judge = CachedJudge(biased, str(tmp_path / "c.json"))
        decision = judge.compare_debiased("text A", "text B", "r")
        assert decision.winner == "tie"
        assert "disagree" in decision.rationale

    def test_consistent_judge_keeps_winner(self, tmp_path):
        # A judge with a genuine preference for text B, whichever slot
        # it appears in.
        def prefers_b(baseline, candidate, rubric):
            if baseline == "text B":
                return JudgeDecision(winner="baseline", rationale="B")
            return JudgeDecision(winner="candidate", rationale="B")

        judge = CachedJudge(prefers_b, str(tmp_path / "c.json"))
        decision = judge.compare_debiased("text A", "text B", "r")
        assert decision.winner == "candidate"

    def test_consistent_tie_stays_tie(self, tmp_path):
        judge = CachedJudge(
            lambda b, c, r: JudgeDecision("tie", "equal"), str(tmp_path / "c.json")
        )
        assert judge.compare_debiased("a", "b", "r").winner == "tie"
