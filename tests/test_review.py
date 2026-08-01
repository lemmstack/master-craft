"""Tests for the initial-creation analysis review renderer."""
from aiharness.detect import resource_from_text
from aiharness.expectations import run_expectation_checks
from aiharness.review import render_comparison, render_review
from aiharness.scorecard import build_scorecard


DOC = """---
name: deploy
description: Deploy the app to staging with health checks
---
# Deploy

Run the deploy script. Verify the health endpoint. TODO: add rollback.
"""


class TestRenderReview:
    def test_review_contains_score_grade_and_findings(self):
        r = resource_from_text("skills/deploy/SKILL.md", DOC)
        card = build_scorecard(r)
        report = render_review(card)
        assert "# AI Resource Review" in report
        assert "skills/deploy/SKILL.md" in report
        assert f"{card.total:.1f}" in report
        assert f"{card.lint_score:.1f}" in report
        assert "TODO" in report  # placeholder finding surfaces
        assert "Recommendations" in report

    def test_review_includes_check_results_when_given(self):
        r = resource_from_text("skills/deploy/SKILL.md", DOC)
        card = build_scorecard(r)
        checks = run_expectation_checks(r, {"must_contain": ["rollback plan"]})
        report = render_review(card, checks=checks)
        assert "Expectation Checks" in report
        assert "FAIL" in report

    def test_review_is_deterministic(self):
        r = resource_from_text("skills/deploy/SKILL.md", DOC)
        assert render_review(build_scorecard(r)) == render_review(build_scorecard(r))

    def test_perfect_metrics_section_lists_no_findings_header_gracefully(self):
        r = resource_from_text("prompts/p.txt", "Summarize the text in three bullets.")
        report = render_review(build_scorecard(r))
        assert "# AI Resource Review" in report


class TestRenderComparison:
    def test_comparison_report_shows_verdict_and_deltas(self):
        from aiharness.comparison import compare_resources

        base = resource_from_text("prompts/p.txt", "Summarize the text in three bullets.")
        cand = resource_from_text(
            "prompts/p.txt", "You might maybe summarize things as needed. TODO: fix."
        )
        comp = compare_resources(base, cand)
        report = render_comparison(comp)
        assert "DEGRADED" in report
        assert "Lint score" in report
        assert "robustness.placeholders" in report

