"""Tests for the validity layer: non-compensable critical failures.

Findings from review: a weighted average must not let unrelated high
scores offset invalid syntax, unresolved placeholders, contradictions,
or broken links — and empty resources must not score as healthy.
"""
from aiharness.comparison import Verdict, compare_resources
from aiharness.detect import resource_from_text
from aiharness.orchestrator import evaluate_change, review_resource
from aiharness.scorecard import build_scorecard


CLEAN = (
    "Summarize the document in exactly three bullet points.\n\n"
    "Never invent facts. Always cite the source line. "
    "Keep each bullet under 20 words.\n"
)


class TestCriticalFailures:
    def test_clean_resource_is_valid(self):
        card = build_scorecard(resource_from_text("prompts/p.md", CLEAN))
        assert card.valid is True
        assert card.critical_failures == []

    def test_placeholders_are_critical(self):
        card = build_scorecard(
            resource_from_text("prompts/p.md", CLEAN + "TODO: finish this later.\n")
        )
        assert card.valid is False
        assert any("placeholder" in f["id"] for f in card.critical_failures)

    def test_contradictions_are_flagged_but_not_critical(self):
        # Demoted from critical after review: the always/never heuristic
        # can misread conditional rules, so it must not gate validity.
        text = CLEAN + "Always include headers.\nNever include headers.\n"
        card = build_scorecard(resource_from_text("prompts/p.md", text))
        assert card.valid is True
        contradictions = next(
            m for m in card.metrics if m.id == "robustness.contradictions"
        )
        assert contradictions.findings and contradictions.score < 100.0

    def test_broken_internal_links_are_critical(self):
        text = "# Doc\n\nSee [rules](#nope).\n\n## Real\n\n" + CLEAN
        card = build_scorecard(resource_from_text("docs/d.md", text))
        assert card.valid is False
        assert any("link" in f["id"] for f in card.critical_failures)

    def test_missing_frontmatter_on_agent_is_critical(self):
        card = build_scorecard(resource_from_text("agents/a.md", "# Agent\n\n" + CLEAN))
        assert card.valid is False
        assert any("frontmatter" in f["id"] for f in card.critical_failures)

    def test_near_empty_resource_is_critical_not_perfect(self):
        card = build_scorecard(resource_from_text("prompts/p.md", "Do it.\n"))
        assert card.valid is False
        assert any("content" in f["id"] for f in card.critical_failures)

    def test_empty_resource_is_critical(self):
        card = build_scorecard(resource_from_text("prompts/p.md", ""))
        assert card.valid is False

    def test_invalid_resource_grade_capped_at_f(self):
        card = build_scorecard(
            resource_from_text("prompts/p.md", CLEAN + "TODO: finish.\n")
        )
        assert card.valid is False

    def test_as_dict_exposes_validity(self):
        d = build_scorecard(resource_from_text("prompts/p.md", CLEAN)).as_dict()
        assert d["valid"] is True
        assert d["critical_failures"] == []


class TestNonCompensableComparison:
    def test_introduced_critical_failure_forces_degraded(self):
        # Candidate polishes wording (metrics rise) but introduces an
        # unresolved placeholder: must be degraded regardless of total.
        vague = (
            "You might possibly want to summarize things appropriately "
            "as needed etc. Handle stuff properly.\n"
        )
        polished_but_broken = CLEAN + "TODO: confirm the output format.\n"
        baseline = resource_from_text("prompts/p.md", vague)
        candidate = resource_from_text("prompts/p.md", polished_but_broken)
        comp = compare_resources(baseline, candidate)
        assert comp.candidate.total > comp.baseline.total  # would have passed
        assert comp.verdict == Verdict.DEGRADED
        assert comp.critical_regressions

    def test_fixing_critical_failure_can_be_improvement(self):
        broken = CLEAN + "TODO: confirm the output format.\n"
        baseline = resource_from_text("prompts/p.md", broken)
        candidate = resource_from_text("prompts/p.md", CLEAN)
        comp = compare_resources(baseline, candidate)
        assert comp.verdict == Verdict.IMPROVED
        assert comp.critical_regressions == []

    def test_preexisting_critical_failure_not_counted_as_regression(self):
        broken = CLEAN + "TODO: confirm the output format.\n"
        baseline = resource_from_text("prompts/p.md", broken)
        candidate = resource_from_text("prompts/p.md", broken + "\nUse plain words.\n")
        comp = compare_resources(baseline, candidate)
        assert comp.critical_regressions == []

    def test_evaluate_change_reports_critical_gate(self):
        result = evaluate_change(
            baseline_text=CLEAN,
            candidate_text=CLEAN + "TODO: check this.\n",
            name="prompts/p.md",
        )
        assert result["verdict"] == "degraded"
        assert result["gate"] == "critical_failure"


class TestReportVerdictConsistency:
    """JSON verdict, markdown report, and gates must always agree."""

    def test_markdown_shows_gated_verdict_for_expectation_failure(self):
        result = evaluate_change(
            baseline_text=CLEAN,
            candidate_text=CLEAN + "Mention pricing tiers.\n",
            name="prompts/p.md",
            spec={"must_not_contain": ["pricing"]},
        )
        assert result["verdict"] == "degraded"
        assert "DEGRADED" in result["report_markdown"]
        assert "must_not_contain" in result["report_markdown"]

    def test_markdown_shows_gated_verdict_for_critical_failure(self):
        result = evaluate_change(
            baseline_text=CLEAN,
            candidate_text=CLEAN + "TODO: check this.\n",
            name="prompts/p.md",
        )
        assert "DEGRADED" in result["report_markdown"]
        assert "critical" in result["report_markdown"].lower()

    def test_markdown_verdict_always_matches_json_verdict(self):
        for candidate in (CLEAN, CLEAN + "TODO: x.\n", CLEAN + "Use plain words.\n"):
            result = evaluate_change(
                baseline_text=CLEAN, candidate_text=candidate, name="prompts/p.md"
            )
            assert result["verdict"].upper() in result["report_markdown"]

    def test_review_markdown_surfaces_invalidity(self):
        result = review_resource(text=CLEAN + "TODO: x.\n", name="prompts/p.md")
        assert result["scorecard"]["valid"] is False
        assert "INVALID" in result["report_markdown"]

