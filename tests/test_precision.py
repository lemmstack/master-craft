"""Precision tests: hard negatives and inline suppressions.

Review finding: making heuristic matches critical raises the cost of
false positives. These tests pin the fixes — placeholders in code
regions are documentation, conditional always/never rules must not
invalidate a resource, and remaining false positives have a governed
suppression path with mandatory rationale.
"""
from pathlib import Path

from aiharness.detect import resource_from_text
from aiharness.metrics import analyze_placeholders
from aiharness.scorecard import build_scorecard
from aiharness.suppressions import parse_suppressions

NEGATIVES = Path(__file__).resolve().parent.parent / "benchmarks" / "corpus" / "negatives"


class TestHardNegatives:
    def test_template_syntax_in_code_regions_is_not_a_placeholder(self):
        text = (NEGATIVES / "template-docs-prompt.md").read_text()
        r = resource_from_text("prompts/template-docs.md", text)
        assert analyze_placeholders(r).score == 100.0
        card = build_scorecard(r)
        assert card.valid is True

    def test_conditional_always_never_rules_do_not_invalidate(self):
        text = (NEGATIVES / "conditional-rules-prompt.md").read_text()
        card = build_scorecard(
            resource_from_text("prompts/conditional-rules.md", text)
        )
        # The lexical heuristic may still *warn* (known limitation), but
        # a conditional rule pair must never gate validity.
        assert card.valid is True

    def test_operative_placeholder_still_critical(self):
        r = resource_from_text(
            "prompts/p.md",
            "Summarize the document in three bullets for the reader.\n"
            "TODO: decide the exact format later.\n",
        )
        card = build_scorecard(r)
        assert card.valid is False


class TestSuppressionParsing:
    def test_valid_suppression_parsed(self):
        sups = parse_suppressions(
            '<!-- aiharness-ignore clarity.hedging reason="conditional guidance" -->'
        )
        assert sups[0].applied is True
        assert sups[0].rule_id == "clarity.hedging"

    def test_missing_reason_not_applied(self):
        sups = parse_suppressions("<!-- aiharness-ignore clarity.hedging -->")
        assert sups[0].applied is False
        assert "reason is required" in sups[0].note

    def test_expiry_enforced_only_with_as_of(self):
        text = (
            '<!-- aiharness-ignore clarity.hedging reason="x" expires="2026-01-01" -->'
        )
        assert parse_suppressions(text)[0].applied is True
        assert parse_suppressions(text, as_of="2026-06-01")[0].applied is False
        assert parse_suppressions(text, as_of="2025-06-01")[0].applied is True


class TestSuppressionApplication:
    HEDGY = (
        "You might perhaps want to consider the optional steps.\n\n"
        "Summarize the document in three bullet points. Never invent facts.\n"
    )

    def test_suppressed_metric_neutralized_and_recorded(self):
        text = (
            '<!-- aiharness-ignore clarity.hedging reason="conditional guidance" -->\n'
            + self.HEDGY
        )
        card = build_scorecard(resource_from_text("prompts/p.md", text))
        hedging = next(m for m in card.metrics if m.id == "clarity.hedging")
        assert hedging.score == 100.0
        assert hedging.findings == []
        assert card.suppressions[0]["applied"] is True

    def test_unsuppressed_baseline_scores_lower(self):
        with_sup = (
            '<!-- aiharness-ignore clarity.hedging reason="ok" -->\n' + self.HEDGY
        )
        without = build_scorecard(resource_from_text("prompts/p.md", self.HEDGY))
        with_s = build_scorecard(resource_from_text("prompts/p.md", with_sup))
        assert with_s.total > without.total

    def test_reasonless_suppression_not_applied(self):
        text = "<!-- aiharness-ignore clarity.hedging -->\n" + self.HEDGY
        card = build_scorecard(resource_from_text("prompts/p.md", text))
        hedging = next(m for m in card.metrics if m.id == "clarity.hedging")
        assert hedging.score < 100.0
        assert card.suppressions[0]["applied"] is False

    def test_suppression_can_restore_validity_for_false_positive(self):
        text = (
            '<!-- aiharness-ignore robustness.placeholders '
            'reason="prose documents literal TODO marker semantics" -->\n'
            "Explain to the reader that a literal TODO marker in their "
            "notes file is preserved by the sync tool.\n"
        )
        card = build_scorecard(resource_from_text("prompts/p.md", text))
        assert card.valid is True
