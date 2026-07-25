"""Tests for scorecard comparison and verdicts."""
from aiharness.comparison import Verdict, compare_resources
from aiharness.detect import resource_from_text


CLEAN = """Summarize the document in three bullet points.

Use plain language. Keep each bullet under 20 words. Never invent facts.
"""

DEGRADED = """You might possibly want to summarize things appropriately as needed etc.
TODO: add more instructions here.
You might possibly want to summarize things appropriately as needed etc.
"""

SLIGHTLY_EDITED = """Summarize the document in three bullet points.

Use plain language. Keep every bullet under 20 words. Never invent facts.
"""


def compare(baseline_text, candidate_text, path="prompts/p.txt"):
    baseline = resource_from_text(path, baseline_text)
    candidate = resource_from_text(path, candidate_text)
    return compare_resources(baseline, candidate)


class TestVerdicts:
    def test_clear_improvement(self):
        result = compare(DEGRADED, CLEAN)
        assert result.verdict == Verdict.IMPROVED
        assert result.total_delta > 0

    def test_clear_degradation(self):
        result = compare(CLEAN, DEGRADED)
        assert result.verdict == Verdict.DEGRADED
        assert result.total_delta < 0

    def test_no_change_is_neutral(self):
        result = compare(CLEAN, CLEAN)
        assert result.verdict == Verdict.NEUTRAL
        assert result.total_delta == 0.0

    def test_cosmetic_edit_is_neutral(self):
        result = compare(CLEAN, SLIGHTLY_EDITED)
        assert result.verdict == Verdict.NEUTRAL

    def test_symmetric(self):
        forward = compare(CLEAN, DEGRADED)
        backward = compare(DEGRADED, CLEAN)
        assert forward.total_delta == -backward.total_delta


class TestComparisonPayload:
    def test_metric_deltas_reported(self):
        result = compare(CLEAN, DEGRADED)
        deltas = {d.id: d for d in result.metric_deltas}
        assert "robustness.placeholders" in deltas
        assert deltas["robustness.placeholders"].delta < 0

    def test_regressions_and_improvements_listed(self):
        result = compare(CLEAN, DEGRADED)
        assert result.regressions
        assert not result.improvements
        reverse = compare(DEGRADED, CLEAN)
        assert reverse.improvements
        assert not reverse.regressions

    def test_as_dict_round_trip(self):
        d = compare(CLEAN, DEGRADED).as_dict()
        assert d["verdict"] == "degraded"
        assert d["baseline"]["total"] > d["candidate"]["total"]
        assert isinstance(d["metric_deltas"], list)

    def test_deterministic(self):
        a = compare(CLEAN, DEGRADED).as_dict()
        b = compare(CLEAN, DEGRADED).as_dict()
        assert a == b


class TestThresholds:
    def test_custom_threshold_widens_neutral_band(self):
        # Non-critical degradation only (hedging/vagueness, no
        # placeholders): the widened band absorbs the total delta.
        hedgy = (
            "You might possibly want to summarize things appropriately "
            "as needed and handle stuff properly somehow.\n"
        )
        baseline = resource_from_text("prompts/p.txt", CLEAN)
        candidate = resource_from_text("prompts/p.txt", hedgy)
        result = compare_resources(baseline, candidate, neutral_band=1000.0)
        assert result.verdict in (Verdict.NEUTRAL, Verdict.MIXED)

    def test_mixed_verdict_when_metrics_move_both_ways(self):
        # Candidate fixes the placeholder but introduces heavy hedging &
        # redundancy: some metrics rise, others fall, total stays in band.
        base = "Do the task. TODO: define the task.\n"
        cand = (
            "You might perhaps possibly maybe probably generally usually do it.\n"
            "You might perhaps possibly maybe probably generally usually do it.\n"
        )
        baseline = resource_from_text("prompts/p.txt", base)
        candidate = resource_from_text("prompts/p.txt", cand)
        result = compare_resources(baseline, candidate, neutral_band=1000.0)
        assert result.verdict == Verdict.MIXED
        assert result.improvements and result.regressions

