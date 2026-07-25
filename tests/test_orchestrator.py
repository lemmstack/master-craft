"""Tests for the orchestrator embedding API (pure-Python entry points)."""
from aiharness.orchestrator import evaluate_change, review_resource, run_expectations


CLEAN = "Summarize the document in three bullet points. Never invent facts.\n"
MESSY = (
    "You might possibly summarize things appropriately as needed etc.\n"
    "TODO: write the actual instructions. {{placeholder}}\n"
)


class TestReviewResource:
    def test_review_from_text(self):
        result = review_resource(text=CLEAN, name="prompts/p.txt")
        assert result["scorecard"]["resource_type"] == "prompt"
        assert 0 <= result["scorecard"]["total"] <= 100
        assert "# AI Resource Review" in result["report_markdown"]
        assert result["checks"] == []

    def test_review_from_file(self, tmp_path):
        p = tmp_path / "prompts" / "p.txt"
        p.parent.mkdir()
        p.write_text(CLEAN)
        result = review_resource(path=str(p))
        assert result["scorecard"]["path"] == str(p)

    def test_review_requires_text_or_path(self):
        import pytest

        with pytest.raises(ValueError):
            review_resource()

    def test_review_applies_expectations_from_spec(self):
        result = review_resource(
            text=CLEAN, name="prompts/p.txt", spec={"must_contain": ["three bullet"]}
        )
        assert result["checks"][0]["passed"] is True
        assert result["checks_passed"] is True


class TestEvaluateChange:
    def test_improvement_detected(self):
        result = evaluate_change(
            baseline_text=MESSY, candidate_text=CLEAN, name="prompts/p.txt"
        )
        assert result["verdict"] == "improved"
        assert result["total_delta"] > 0
        assert "report_markdown" in result

    def test_degradation_detected(self):
        result = evaluate_change(
            baseline_text=CLEAN, candidate_text=MESSY, name="prompts/p.txt"
        )
        assert result["verdict"] == "degraded"

    def test_expectation_failure_forces_degraded(self):
        result = evaluate_change(
            baseline_text=CLEAN,
            candidate_text=CLEAN + "\nAlso mention pricing.\n",
            name="prompts/p.txt",
            spec={"must_not_contain": ["pricing"]},
        )
        assert result["verdict"] == "degraded"
        assert result["gate"] == "expectation_failure"

    def test_expectation_pass_does_not_override(self):
        result = evaluate_change(
            baseline_text=CLEAN,
            candidate_text=CLEAN,
            name="prompts/p.txt",
            spec={"must_contain": ["three bullet"]},
        )
        assert result["verdict"] == "neutral"
        assert result["gate"] is None

    def test_deterministic_output(self):
        a = evaluate_change(baseline_text=CLEAN, candidate_text=MESSY, name="p.txt")
        b = evaluate_change(baseline_text=CLEAN, candidate_text=MESSY, name="p.txt")
        assert a == b


class TestRunExpectations:
    def test_run_expectations_from_text(self):
        results = run_expectations(
            text=CLEAN, name="prompts/p.txt", spec={"must_contain": ["bullet"]}
        )
        assert results["passed"] is True
        assert results["checks"][0]["id"] == "must_contain[0]"

    def test_run_expectations_failure(self):
        results = run_expectations(
            text=CLEAN, name="prompts/p.txt", spec={"must_contain": ["nonexistent"]}
        )
        assert results["passed"] is False
