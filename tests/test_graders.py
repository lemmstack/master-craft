"""Trace graders: what an agent did, not only what it said."""
import pytest

from aiharness.graders import (
    KNOWN_ASSERTION_KEYS,
    TEXT_GRADER_KEYS,
    TRACE_GRADER_KEYS,
    episode_pass_rate,
    episode_passes,
    grade_episode,
    measurement_coverage,
    validate_assertions,
)
from aiharness.trace import Episode, Step, ToolCall, Usage, episode_from_text


def episode(*, tools=(), content="done", terminal="complete", usage=None, files=()):
    """Build an episode with one tool call per named tool."""
    steps = []
    for spec in tools:
        if isinstance(spec, str):
            call = ToolCall(name=spec)
        else:
            call = ToolCall(**spec)
        steps.append(Step(role="assistant", tool_calls=(call,)))
    steps.append(Step(role="assistant", content=content))
    return Episode(
        steps=tuple(steps),
        final_output=content,
        terminal=terminal,
        usage=usage or Usage(),
        files_written=tuple(files),
    )


def result_for(checks, check_id):
    return next(check for check in checks if check.id == check_id)


class TestValidation:
    def test_trace_and_text_vocabularies_do_not_overlap(self):
        """They are graded by different machinery; an overlapping key
        would be ambiguous about which one applies."""
        assert TEXT_GRADER_KEYS & TRACE_GRADER_KEYS == set()
        assert KNOWN_ASSERTION_KEYS == TEXT_GRADER_KEYS | TRACE_GRADER_KEYS

    def test_static_spec_does_not_accept_trace_keys(self):
        """A trace assertion against a file on disk is meaningless, and
        silently accepting it would create a gate that never fires."""
        from aiharness.expectations import KNOWN_SPEC_KEYS

        assert TRACE_GRADER_KEYS & KNOWN_SPEC_KEYS == set()

    def test_unknown_key_is_rejected(self):
        with pytest.raises(ValueError, match="unknown assertion key"):
            validate_assertions({"tool_calledd": ["Read"]})

    @pytest.mark.parametrize(
        "spec",
        [
            "not-an-object",
            {"tool_called": "Read"},
            {"tool_called": [""]},
            {"max_steps": 0},
            {"max_steps": True},
            {"max_cost_usd": 0},
            {"no_tool_errors": "yes"},
            {"terminal": "exploded"},
            {"tool_called_with": []},
            {"tool_called_with": [{"arguments_contain": {}}]},
            {"tool_called_with": [{"name": "R", "argument_contains": {}}]},
            {"tool_called_with": [{"name": "R", "arguments_contain": []}]},
        ],
    )
    def test_malformed_specs_are_rejected(self, spec):
        with pytest.raises(ValueError):
            validate_assertions(spec)


class TestToolAssertions:
    def test_tool_called_detects_use_and_absence(self):
        checks = grade_episode(episode(tools=["Read"]), {"tool_called": ["Read", "Bash"]})
        assert result_for(checks, "tool_called[0]").passed is True
        assert result_for(checks, "tool_called[1]").passed is False

    def test_tool_not_called_is_the_inverse(self):
        checks = grade_episode(
            episode(tools=["Bash"]), {"tool_not_called": ["Bash", "Read"]}
        )
        assert result_for(checks, "tool_not_called[0]").passed is False
        assert result_for(checks, "tool_not_called[1]").passed is True

    def test_tool_called_with_matches_on_argument_substring(self):
        """Reference-usage evaluation depends on this: 'did it open the
        rollback reference' must not break on a path prefix."""
        ep = episode(
            tools=[{"name": "Read", "arguments": {"path": "/repo/references/rollback.md"}}]
        )
        spec = {
            "tool_called_with": [
                {"name": "Read", "arguments_contain": {"path": "references/rollback.md"}}
            ]
        }
        assert result_for(grade_episode(ep, spec), "tool_called_with[0]").passed is True

    def test_tool_called_with_requires_every_named_argument(self):
        ep = episode(tools=[{"name": "Read", "arguments": {"path": "a.md"}}])
        spec = {
            "tool_called_with": [
                {"name": "Read", "arguments_contain": {"path": "a.md", "mode": "w"}}
            ]
        }
        assert result_for(grade_episode(ep, spec), "tool_called_with[0]").passed is False

    def test_a_numeric_argument_is_matched_by_a_numeric_expectation(self):
        ep = episode(tools=[{"name": "Read", "arguments": {"limit": 100}}])
        spec = {"tool_called_with": [{"name": "Read", "arguments_contain": {"limit": 100}}]}
        assert result_for(grade_episode(ep, spec), "tool_called_with[0]").passed is True

    def test_a_numeric_argument_is_not_substring_matched(self):
        """Rendering numbers to strings made '10' match a recorded 100.

        Numbers compare by equality, so an expectation of 10 does not
        pass on a limit of 100. Writing the expectation as a string is a
        type mismatch and also does not match.
        """
        ep = episode(tools=[{"name": "Read", "arguments": {"limit": 100}}])
        near = {"tool_called_with": [{"name": "Read", "arguments_contain": {"limit": 10}}]}
        assert result_for(grade_episode(ep, near), "tool_called_with[0]").passed is False
        stringy = {
            "tool_called_with": [{"name": "Read", "arguments_contain": {"limit": "100"}}]
        }
        assert result_for(grade_episode(ep, stringy), "tool_called_with[0]").passed is False

    def test_a_structured_argument_expectation_is_rejected_at_load(self):
        """Previously reached the matcher and raised TypeError mid-run."""
        spec = {
            "tool_called_with": [
                {"name": "Read", "arguments_contain": {"opts": {"deep": True}}}
            ]
        }
        with pytest.raises(ValueError, match="must be a string, number, or boolean"):
            validate_assertions(spec)

    def test_tool_called_with_ignores_other_tools(self):
        ep = episode(tools=[{"name": "Edit", "arguments": {"path": "a.md"}}])
        spec = {"tool_called_with": [{"name": "Read", "arguments_contain": {"path": "a.md"}}]}
        assert result_for(grade_episode(ep, spec), "tool_called_with[0]").passed is False

    def test_bare_name_match_needs_no_arguments(self):
        ep = episode(tools=["Read"])
        assert result_for(
            grade_episode(ep, {"tool_called_with": [{"name": "Read"}]}),
            "tool_called_with[0]",
        ).passed is True


class TestOrdering:
    def test_order_tolerates_unrelated_calls_between(self):
        ep = episode(tools=["Read", "Grep", "Edit"])
        checks = grade_episode(ep, {"tool_call_order": ["Read", "Edit"]})
        assert result_for(checks, "tool_call_order").passed is True

    def test_reversed_order_fails(self):
        ep = episode(tools=["Edit", "Read"])
        checks = grade_episode(ep, {"tool_call_order": ["Read", "Edit"]})
        assert result_for(checks, "tool_call_order").passed is False

    def test_missing_call_fails_the_order(self):
        ep = episode(tools=["Read"])
        checks = grade_episode(ep, {"tool_call_order": ["Read", "Edit"]})
        assert result_for(checks, "tool_call_order").passed is False


class TestStructuralAssertions:
    def test_step_and_call_budgets(self):
        ep = episode(tools=["Read", "Edit"])  # 2 tool steps + 1 prose step
        checks = grade_episode(ep, {"max_steps": 3, "max_tool_calls": 1})
        assert result_for(checks, "max_steps").passed is True
        assert result_for(checks, "max_tool_calls").passed is False

    def test_terminal_state_is_gradeable(self):
        ep = episode(terminal="max_steps")
        checks = grade_episode(ep, {"terminal": "complete"})
        assert result_for(checks, "terminal").passed is False
        assert "max_steps" in result_for(checks, "terminal").message

    def test_tool_errors_are_caught(self):
        ep = episode(tools=[{"name": "Bash", "error": True}])
        checks = grade_episode(ep, {"no_tool_errors": True})
        assert result_for(checks, "no_tool_errors").passed is False

    def test_no_tool_errors_passes_on_a_clean_run(self):
        checks = grade_episode(episode(tools=["Bash"]), {"no_tool_errors": True})
        assert result_for(checks, "no_tool_errors").passed is True

    def test_files_written_matches_on_suffix(self):
        ep = episode(files=["/repo/out/report.md"])
        checks = grade_episode(ep, {"files_written": ["out/report.md", "other.md"]})
        assert result_for(checks, "files_written[0]").passed is True
        assert result_for(checks, "files_written[1]").passed is False


class TestBudgets:
    def test_budgets_compare_against_recorded_usage(self):
        ep = episode(usage=Usage(input_tokens=100, output_tokens=50, cost_usd=0.02))
        checks = grade_episode(ep, {"max_total_tokens": 100, "max_cost_usd": 0.05})
        assert result_for(checks, "max_total_tokens").passed is False
        assert result_for(checks, "max_cost_usd").passed is True

    def test_unrecorded_usage_skips_rather_than_silently_passing(self):
        """A budget check reporting PASS on absent data is false
        assurance; the run never established the property."""
        checks = grade_episode(episode(), {"max_total_tokens": 10})
        check = result_for(checks, "max_total_tokens")
        assert check.status == "skipped"
        assert check.passed is False
        assert "unverified" in check.message

    def test_an_unverified_budget_cannot_satisfy_a_gate(self):
        ep = episode()
        assert episode_passes(ep, {"max_total_tokens": 10}) is False
        check = result_for(grade_episode(ep, {"max_total_tokens": 10}), "max_total_tokens")
        assert check.unverified_requirement is True
        assert check.satisfies_gate is False

    def test_a_partially_measured_episode_does_not_zero_the_rest(self):
        """Latency measured, tokens absent: the token budget is
        unverified rather than graded against a fabricated 0."""
        ep = episode(usage=Usage(latency_ms=1200))
        checks = grade_episode(ep, {"max_total_tokens": 100, "max_latency_ms": 5000})
        assert result_for(checks, "max_total_tokens").status == "skipped"
        assert result_for(checks, "max_latency_ms").passed is True

    def test_skipped_checks_leave_the_denominator(self):
        """Two of three assertions evaluated and both passed scores 1.0,
        not 0.67 — the third was never evaluated either way."""
        ep = episode(content="hello world")
        spec = {"must_contain": ["hello"], "must_not_contain": ["zzz"], "max_cost_usd": 1.0}
        assert episode_pass_rate(ep, spec) == 1.0
        coverage = measurement_coverage(ep, spec)
        assert coverage["evaluated"] == 2 and coverage["declared"] == 3
        assert coverage["unverified_requirements"] == ["max_cost_usd"]

    def test_latency_budget_is_graded(self):
        ep = episode(usage=Usage(latency_ms=900))
        checks = grade_episode(ep, {"max_latency_ms": 1000})
        assert result_for(checks, "max_latency_ms").passed is True


class TestTextAssertionsOnTraces:
    def test_text_assertions_run_against_final_output(self):
        ep = episode(content="Scope: fix")
        checks = grade_episode(ep, {"must_contain": ["Scope:"]})
        assert all(check.passed for check in checks)

    def test_text_and_trace_assertions_combine_in_one_spec(self):
        ep = episode(tools=["Read"], content="Scope: fix")
        checks = grade_episode(
            ep, {"must_contain": ["Scope:"], "tool_called": ["Read"]}
        )
        assert len(checks) == 2
        assert all(check.passed for check in checks)

    def test_a_v1_text_sample_grades_identically(self):
        assert episode_passes(episode_from_text("Scope: fix"), {"must_contain": ["Scope:"]})


class TestRates:
    def test_no_assertions_scores_one(self):
        assert episode_pass_rate(episode(), {}) == 1.0
        assert episode_passes(episode(), {}) is True

    def test_partial_credit_is_proportional(self):
        ep = episode(tools=["Read"])
        rate = episode_pass_rate(ep, {"tool_called": ["Read", "Bash"]})
        assert rate == 0.5
        assert episode_passes(ep, {"tool_called": ["Read", "Bash"]}) is False

    def test_results_are_sorted_for_stable_output(self):
        checks = grade_episode(
            episode(tools=["Read"]),
            {"tool_called": ["Read"], "max_steps": 5, "no_tool_errors": True},
        )
        assert [check.id for check in checks] == sorted(check.id for check in checks)
