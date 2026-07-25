"""Precision tests: hard negatives and governed inline suppressions."""
from pathlib import Path

from aiharness.detect import resource_from_text
from aiharness.metrics import analyze_placeholders
from aiharness.scorecard import build_scorecard
from aiharness.suppressions import parse_suppressions

NEGATIVES = Path(__file__).resolve().parent.parent / "benchmarks" / "corpus" / "negatives"


class TestHardNegatives:
    def test_template_syntax_in_code_regions_is_not_a_placeholder(self):
        text = (NEGATIVES / "template-docs-prompt.md").read_text()
        resource = resource_from_text("prompts/template-docs.md", text)
        assert analyze_placeholders(resource).score == 100.0
        assert build_scorecard(resource).valid is True

    def test_conditional_always_never_rules_do_not_invalidate(self):
        text = (NEGATIVES / "conditional-rules-prompt.md").read_text()
        card = build_scorecard(
            resource_from_text("prompts/conditional-rules.md", text)
        )
        assert card.valid is True

    def test_operative_placeholder_still_critical(self):
        resource = resource_from_text(
            "prompts/p.md",
            "Summarize the document in three bullets for the reader.\n"
            "TODO: decide the exact format later.\n",
        )
        assert build_scorecard(resource).valid is False


class TestSuppressionParsing:
    def test_valid_suppression_parsed(self):
        suppressions = parse_suppressions(
            '<!-- aiharness-ignore clarity.hedging reason="conditional guidance" -->'
        )
        assert suppressions[0].applied is True
        assert suppressions[0].rule_id == "clarity.hedging"

    def test_missing_reason_not_applied(self):
        suppressions = parse_suppressions("<!-- aiharness-ignore clarity.hedging -->")
        assert suppressions[0].applied is False
        assert "reason is required" in suppressions[0].note

    def test_expiry_enforced_only_with_as_of(self):
        text = '<!-- aiharness-ignore clarity.hedging reason="x" expires="2026-01-01" -->'
        assert parse_suppressions(text)[0].applied is True
        assert parse_suppressions(text, as_of="2026-06-01")[0].applied is False
        assert parse_suppressions(text, as_of="2025-06-01")[0].applied is True


class TestSuppressionApplication:
    HEDGY = (
        "You might perhaps want to consider the optional steps.\n\n"
        "Summarize the document in three bullet points. Never invent facts.\n"
    )

    def test_suppressed_metric_excluded_and_recorded(self):
        text = (
            '<!-- aiharness-ignore clarity.hedging reason="conditional guidance" -->\n'
            + self.HEDGY
        )
        card = build_scorecard(resource_from_text("prompts/p.md", text))
        hedging = next(metric for metric in card.metrics if metric.id == "clarity.hedging")
        assert hedging.score < 100.0
        assert hedging.weight == 0.0
        assert hedging.findings
        assert hedging.details["suppressed"] is True
        assert hedging.details["original_score"] == hedging.score
        assert card.suppressions[0]["applied"] is True

    def test_suppression_excludes_instead_of_awarding_perfect_score(self):
        with_suppression = (
            '<!-- aiharness-ignore clarity.hedging reason="ok" -->\n' + self.HEDGY
        )
        card = build_scorecard(resource_from_text("prompts/p.md", with_suppression))
        hedging = next(metric for metric in card.metrics if metric.id == "clarity.hedging")
        assert hedging.weight == 0.0
        assert hedging.score != 100.0

    def test_reasonless_suppression_not_applied(self):
        text = "<!-- aiharness-ignore clarity.hedging -->\n" + self.HEDGY
        card = build_scorecard(resource_from_text("prompts/p.md", text))
        hedging = next(metric for metric in card.metrics if metric.id == "clarity.hedging")
        assert hedging.score < 100.0
        assert hedging.weight > 0.0
        assert card.suppressions[0]["applied"] is False

    def test_suppression_cannot_restore_critical_validity(self):
        text = (
            '<!-- aiharness-ignore robustness.placeholders '
            'reason="prose documents literal TODO marker semantics" -->\n'
            "Explain to the reader that a literal TODO marker in their "
            "notes file is preserved by the sync tool.\n"
        )
        card = build_scorecard(resource_from_text("prompts/p.md", text))
        assert card.valid is False
        assert any(
            failure["id"] == "critical.placeholders"
            for failure in card.critical_failures
        )

