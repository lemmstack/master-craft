"""Every defect the PR #4 audit reproduced, pinned so it cannot return.

These began as a standalone reproduction script that demonstrated
twenty-two defects against the audited head. The script's job was to
give each fix an oracle instead of a description; once the fixes landed
it had done that job, and a check that lives outside the test suite is a
check nobody runs. This is that script, converted.

Each test names the finding it closes and states what the old behavior
was, because the reason a rule exists is the first thing lost when
someone later wonders whether it still matters.
"""
import json
import os
import sys
import time
from pathlib import Path

import pytest

from aiharness.behavioral import (
    TranscriptError,
    load_tasks,
    load_transcript,
    replay_model_fn,
)
from aiharness.graders import episode_passes, grade_episode
from aiharness.report.evaluation import reports_from_behavioral
from aiharness.runners import (
    ParseError,
    SubprocessRunner,
    WorkspaceCopy,
    parse_generic_agent_json,
)
from aiharness.stats import (
    ESTIMAND_MEAN_EFFECT,
    ESTIMAND_TASK_DIRECTION,
    summarize_paired,
    wilcoxon_signed_rank,
    z_for,
)
from aiharness.trace import Episode, Usage
from aiharness.triggering import TriggerCase, TriggerScore

AGENT = Path("benchmarks/corpus/agent")


def result_for(checks, check_id):
    return next(check for check in checks if check.id == check_id)


class TestBudgetsF01F12F26:
    def test_an_unmeasured_budget_does_not_pass(self):
        """F01: reported passed=True with a "skipped" message, so
        episode_passes was True on a budget nobody measured."""
        episode = Episode(final_output="done")
        checks = grade_episode(episode, {"max_total_tokens": 100, "max_cost_usd": 0.01})
        assert all(check.status == "skipped" for check in checks)
        assert episode_passes(episode, {"max_total_tokens": 100}) is False

    def test_partial_measurement_does_not_zero_the_rest(self):
        """F12: any usage at all made every absent field read as 0."""
        episode = Episode(final_output="x", usage=Usage(latency_ms=1200))
        checks = grade_episode(episode, {"max_total_tokens": 100})
        assert result_for(checks, "max_total_tokens").status == "skipped"

    def test_a_timed_out_run_does_not_pass_its_budgets(self):
        """F26: the timeout path fabricated a usage object whose zeros
        passed every token and cost budget."""
        runner = SubprocessRunner(
            command=[sys.executable, "-c", "import time; time.sleep(5)"],
            parse=parse_generic_agent_json,
            timeout_seconds=1,
        )
        episode = runner.run("i", "t")
        assert episode.usage.tokens_measured is False
        assert result_for(
            grade_episode(episode, {"max_total_tokens": 100}), "max_total_tokens"
        ).status == "skipped"


class TestProvenanceF02F16F23:
    def _corpus(self):
        suite = json.loads((AGENT / "tasks.json").read_text(encoding="utf-8"))
        transcript = json.loads((AGENT / "transcript.json").read_text(encoding="utf-8"))
        return (
            suite,
            transcript,
            (AGENT / "baseline.md").read_text(encoding="utf-8"),
            (AGENT / "candidate.md").read_text(encoding="utf-8"),
        )

    def _replay(self, suite, transcript, baseline, candidate):
        records, environment, version = load_transcript(transcript)
        tasks = load_tasks(suite["tasks"])
        return replay_model_fn(
            records, baseline, candidate, tasks,
            environment=environment, version=version,
            suite_sha256=suite.get("suite_sha256", ""),
        )

    def test_rewriting_a_task_invalidates_its_recordings(self):
        """F02: only the id was bound, so a rewritten input replayed
        answers to the question it used to ask."""
        suite, transcript, baseline, candidate = self._corpus()
        suite["tasks"][0]["input"] = "Do something entirely different."
        with pytest.raises(TranscriptError, match="different version of that task"):
            self._replay(suite, transcript, baseline, candidate)

    def test_the_environment_binding_cannot_be_deleted(self):
        """F16: deleting environment_sha256 restored acceptance, which
        made the binding advisory."""
        suite, transcript, baseline, candidate = self._corpus()
        for record in transcript["records"]:
            record.pop("environment_sha256")
        with pytest.raises(TranscriptError, match="missing key"):
            self._replay(suite, transcript, baseline, candidate)

    def test_a_v2_transcript_cannot_carry_v1_records(self):
        """F23: version: 2 claimed the v2 bindings while carrying record
        forms that have none of them."""
        suite, transcript, baseline, candidate = self._corpus()
        for record in transcript["records"]:
            record["output"] = "never recorded"
            record.pop("episodes")
        with pytest.raises(TranscriptError, match="instead of 'episodes'"):
            self._replay(suite, transcript, baseline, candidate)


class TestStatisticsF04F06F10F17F20F31:
    def test_the_decision_and_its_p_value_are_one_estimand(self):
        """F17: the p-value tested how many tasks moved while the
        direction came from the mean, so nine tasks improving and one
        collapsing reported a significant degradation and exit 1."""
        baseline, candidate = [], []
        for _ in range(9):
            baseline.append([True] * 5 + [False] * 5)
            candidate.append([True] * 6 + [False] * 4)
        baseline.append([True] * 10)
        candidate.append([False] * 10)

        for primary in (ESTIMAND_TASK_DIRECTION, ESTIMAND_MEAN_EFFECT):
            stats = summarize_paired(baseline, candidate, primary_estimand=primary)
            chosen = stats.estimand(primary)
            assert (stats.p_value, stats.direction, stats.significant) == (
                chosen.p_value,
                chosen.direction,
                chosen.significant,
            )
        assert (
            summarize_paired(baseline, candidate).direction == "candidate"
        ), "the sign test found for the candidate, so the decision must too"

    def test_a_zero_width_interval_is_not_called_informative(self):
        """F04: a suite where every task moved identically published a
        zero-width bootstrap interval as a real 95% CI."""
        payload = summarize_paired(
            [[False] * 5 for _ in range(8)], [[True] * 5 for _ in range(8)]
        ).as_dict()
        assert payload["effect_ci"] == [1.0, 1.0]
        assert payload["effect_ci_informative"] is False

    def test_the_sample_count_is_the_floor_not_the_maximum(self):
        """F10: the auto rule read its decision path from the single
        best-recorded task in the suite."""
        payload = summarize_paired(
            [[True] * 2, [True] * 2], [[False] * 2, [False] * 2]
        ).as_dict()
        assert payload["samples_per_variant"] == 2

    def test_unequal_sample_counts_are_rejected(self):
        """F10: truncating to the shorter side discarded recorded draws
        and made the binary and graded paths analyze different data."""
        with pytest.raises(ValueError, match="same number on both sides"):
            summarize_paired([[True, True, True]], [[False]])

    def test_an_arbitrary_alpha_is_not_silently_the_95_percent_value(self):
        """F20: a three-entry table returned 1.96 for everything else,
        so --alpha 0.20 advertised 80% and computed 95%."""
        assert z_for(0.20) == pytest.approx(1.2815515655, abs=1e-9)

    def test_the_exact_test_is_not_exponential(self):
        """F31: 2**20 sign assignments, seconds inside a merge gate."""
        started = time.monotonic()
        wilcoxon_signed_rank([0.1 * (i + 1) for i in range(20)])
        assert time.monotonic() - started < 0.5

    def test_the_tie_correction_applies_above_the_exact_range(self):
        """F06: the approximation omitted it, inflating the variance and
        so the p-value, and refused to certify real improvements."""
        _statistic, corrected, n = wilcoxon_signed_rank([0.2] * 150 + [-0.2] * 60)
        uncorrected_variance = n * (n + 1) * (2 * n + 1) / 24
        corrected_variance = (
            n * (n + 1) * (2 * n + 1) - 0.5 * (150**3 - 150 + 60**3 - 60)
        ) / 24
        assert corrected_variance < uncorrected_variance
        assert corrected < 0.05


class TestProviderTracesF09F28:
    @pytest.mark.parametrize(
        "raw", ["refusal", "max_tokens", "length", "content_filter", "cancelled"]
    )
    def test_a_non_completion_does_not_become_complete(self, raw):
        """F09: every one of these was laundered into a clean success."""
        assert parse_generic_agent_json({"stop_reason": raw}).terminal != "complete"

    def test_an_unknown_stop_reason_is_refused(self):
        with pytest.raises(ParseError, match="unknown terminal state"):
            parse_generic_agent_json({"stop_reason": "banana"})

    def test_a_string_false_is_not_truthy(self):
        """F09: bool("false") is True, so a provider spelling its error
        flag as a string marked every call errored."""
        episode = parse_generic_agent_json(
            {"steps": [{"tool_calls": [{"name": "B", "is_error": "false"}]}]}
        )
        assert episode.tool_calls[0].error is False

    def test_the_collection_path_validates_usage(self):
        """F28: the parser built dataclasses directly, so no validator
        ran and total_tokens could come out negative."""
        with pytest.raises(ParseError, match="non-negative"):
            parse_generic_agent_json({"usage": {"input_tokens": -5}})


class TestGradingF22:
    def test_a_path_assertion_is_not_a_substring_match(self):
        """F22: files_written ["report.md"] passed on report.md.bak."""
        episode = Episode(files_written=("docs/report.md.bak",))
        assert result_for(
            grade_episode(episode, {"files_written": ["report.md"]}),
            "files_written[0]",
        ).passed is False

    def test_a_structured_argument_expectation_cannot_crash_the_grader(self):
        """F22: reached the matcher and raised TypeError mid-run."""
        from aiharness.graders import validate_assertions

        with pytest.raises(ValueError, match="string, number, or boolean"):
            validate_assertions(
                {"tool_called_with": [{"name": "W", "arguments_contain": {"o": {}}}]}
            )


class TestWorkspaceF15:
    def test_deletions_and_same_size_rewrites_are_visible(self, tmp_path):
        """F15: mtime plus size missed both."""
        source = tmp_path / "src"
        source.mkdir()
        (source / "gone.md").write_text("bbbb", encoding="utf-8")
        (source / "same.md").write_text("cccc", encoding="utf-8")
        with WorkspaceCopy(source=str(source)) as workspace:
            root = Path(workspace.path)
            os.remove(root / "gone.md")
            stat = (root / "same.md").stat()
            (root / "same.md").write_text("dddd", encoding="utf-8")
            os.utime(root / "same.md", (stat.st_atime, stat.st_mtime))
            changes = workspace.diff()
        assert changes["deleted"] == ["gone.md"]
        assert changes["modified"] == ["same.md"]

    def test_it_no_longer_claims_to_be_a_sandbox(self):
        """F15: the name promised an isolation guarantee it never made.

        The class documents what it does and does not do; a temporary
        directory restricts nothing, and calling it a sandbox is how it
        gets used for something it cannot do.
        """
        assert "not a security boundary" in WorkspaceCopy.__doc__


class TestTriggeringF19F27F32:
    def test_a_silent_selector_cannot_pass_a_precision_floor(self):
        """F27: precision was 1.0 on a zero denominator."""
        score = TriggerScore(
            cases=5, true_positives=0, false_positives=0, false_negatives=5,
            exact_matches=0,
        )
        assert score.precision is None

    def test_case_outcomes_fits_the_statistics_it_documents(self):
        """F32: returned List[bool] and raised TypeError against the
        function its docstring named."""
        from aiharness.triggering import case_outcomes

        cases = [TriggerCase(query=f"q{i}", expect=(), id=f"c{i}") for i in range(6)]
        selections = {case.id: [] for case in cases}
        outcomes = case_outcomes(cases, selections)
        assert summarize_paired(outcomes, outcomes).tasks == 6

    def test_duplicate_catalog_ids_are_an_identity_error(self):
        """F19: reported as a description collision with itself."""
        from aiharness.triggering import SkillCard, analyze_catalog

        findings = analyze_catalog(
            [
                SkillCard(
                    id="x",
                    description="Deploy the service to the staging environment",
                    path="a/SKILL.md",
                ),
                SkillCard(
                    id="x",
                    description="Roll a failed production release back",
                    path="b/SKILL.md",
                ),
            ]
        )
        rule_ids = [finding.rule_id for finding in findings]
        assert "trigger.catalog.duplicate-id" in rule_ids
        assert "trigger.description.collision" not in rule_ids


class TestReportGateF30:
    def test_a_library_result_can_fail_the_suite_gate(self):
        """F30: the gate compared against "degraded", a value only the
        CLI wrote, so a library caller's suite row could never fail."""
        result = {
            "decision": "baseline",
            "decision_rule": "significance",
            "verdict": "baseline",
            "statistics": {
                "baseline_pass_rate": 0.9,
                "candidate_pass_rate": 0.1,
                "effect": -0.8,
                "p_value": 0.001,
                "significant": True,
                "note": "",
                "effect_ci_informative": True,
            },
            "graded_statistics": {"significant": True},
            "tasks": [],
        }
        suite = reports_from_behavioral(result)[0]
        assert suite.passed is False
        assert suite.gate == "behavioral"


class TestCorpusIndependenceF04:
    def test_the_agent_corpus_is_not_one_scenario_repeated(self):
        """F04: eight tasks differing only in a version number, counted
        as eight independent units, so the six-discordant-task floor was
        satisfied entirely by clones."""
        suite = json.loads((AGENT / "tasks.json").read_text(encoding="utf-8"))
        tasks = load_tasks(suite["tasks"])
        assert len(tasks) >= 10
        assert len({task.family for task in tasks}) >= 5
        # No two tasks ask the same thing.
        assert len({task.input for task in tasks}) == len(tasks)

    def test_identical_inputs_must_declare_a_shared_family(self):
        with pytest.raises(ValueError, match="share an identical input"):
            load_tasks(
                [
                    {"id": "a", "input": "same question"},
                    {"id": "b", "input": "same question"},
                ]
            )
