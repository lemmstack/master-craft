"""Tests for scorecard aggregation."""
from aiharness.detect import resource_from_text
from aiharness.scorecard import Scorecard, build_scorecard

GOOD_PROMPT = """Summarize the document in three bullet points.

Use plain language. Keep each bullet under 20 words. Never invent facts.
"""

BAD_PROMPT = """You might possibly want to summarize things appropriately as needed etc.
TODO: add more instructions here. Insert {{tone}} placeholder.
You might possibly want to summarize things appropriately as needed etc.
"""


class TestBuildScorecard:
    def test_scorecard_shape(self):
        card = build_scorecard(resource_from_text("prompts/p.txt", GOOD_PROMPT))
        assert isinstance(card, Scorecard)
        assert card.resource_type == "prompt"
        assert 0.0 <= card.total <= 100.0
        assert card.token_estimate > 0
        assert card.word_count > 0
        assert len(card.metrics) >= 10

    def test_total_is_weighted_average_of_applicable_metrics(self):
        card = build_scorecard(resource_from_text("prompts/p.txt", GOOD_PROMPT))
        applicable = [m for m in card.metrics if m.weight > 0]
        expected = sum(m.score * m.weight for m in applicable) / sum(
            m.weight for m in applicable
        )
        assert abs(card.total - expected) < 1e-9

    def test_good_prompt_outscores_bad_prompt(self):
        good = build_scorecard(resource_from_text("prompts/p.txt", GOOD_PROMPT))
        bad = build_scorecard(resource_from_text("prompts/p.txt", BAD_PROMPT))
        assert good.total > bad.total

    def test_as_dict_is_canonical_friendly(self):
        card = build_scorecard(resource_from_text("prompts/p.txt", GOOD_PROMPT))
        d = card.as_dict()
        assert d["resource_type"] == "prompt"
        assert d["path"] == "prompts/p.txt"
        assert isinstance(d["metrics"], list)
        assert [m["id"] for m in d["metrics"]] == sorted(m["id"] for m in d["metrics"])
        assert "total" in d and "grade" in d

    def test_grades(self):
        from aiharness.scorecard import grade_for

        assert grade_for(95.0) == "A"
        assert grade_for(85.0) == "B"
        assert grade_for(75.0) == "C"
        assert grade_for(65.0) == "D"
        assert grade_for(30.0) == "F"

    def test_scorecard_deterministic(self):
        r = resource_from_text("prompts/p.txt", BAD_PROMPT)
        assert build_scorecard(r).as_dict() == build_scorecard(r).as_dict()

