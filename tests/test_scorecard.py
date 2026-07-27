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
        assert "lint_score" in d and "total" in d

    def test_the_letter_grade_is_gone(self):
        """34 of 37 sampled resources scored A.

        The letter separated almost nothing while implying a calibration
        the project has never made, and it was the field most likely to be
        quoted as "the tool says this skill is an A". The number stays,
        renamed for the advisory signal it is.
        """
        import aiharness.scorecard as scorecard

        assert not hasattr(scorecard, "grade_for")
        card = build_scorecard(resource_from_text("prompts/p.txt", GOOD_PROMPT))
        assert not hasattr(card, "grade")
        assert card.lint_score == card.total

    def test_scorecard_deterministic(self):
        r = resource_from_text("prompts/p.txt", BAD_PROMPT)
        assert build_scorecard(r).as_dict() == build_scorecard(r).as_dict()
