"""Uncertainty quantification.

These pin the properties that let a behavioral result be used as
evidence: that an interval is honest at the extremes, that a paired test
only counts the pairs that carry information, that a small suite is told
it is too small rather than given a confident answer, and that the whole
thing is reproducible.
"""
from __future__ import annotations

import pytest

from aiharness.stats import (
    mcnemar_exact,
    minimum_discordant_pairs,
    task_level_outcomes,
    paired_bootstrap_ci,
    summarize_paired,
    wilson_interval,
)


class TestWilsonInterval:
    def test_perfect_score_does_not_claim_certainty(self):
        """The normal approximation reports a zero-width interval at 5/5 —
        infinite confidence from five samples. That is the case a small
        eval suite actually produces."""
        low, high = wilson_interval(5, 5)
        assert high == 1.0
        assert low < 1.0
        assert low < 0.9

    def test_zero_score_does_not_claim_certainty(self):
        low, high = wilson_interval(0, 5)
        assert low == 0.0
        assert high > 0.0

    def test_interval_stays_inside_zero_and_one(self):
        for successes in range(0, 11):
            low, high = wilson_interval(successes, 10)
            assert 0.0 <= low <= high <= 1.0

    def test_interval_narrows_as_samples_grow(self):
        small = wilson_interval(5, 10)
        large = wilson_interval(50, 100)
        assert (large[1] - large[0]) < (small[1] - small[0])

    def test_no_trials_is_maximally_uncertain(self):
        assert wilson_interval(0, 0) == (0.0, 1.0)


class TestMcNemar:
    def test_no_discordant_pairs_is_not_evidence(self):
        """When both revisions pass everything, nothing distinguishes
        them however many samples were recorded."""
        assert mcnemar_exact(0, 0) == 1.0

    def test_one_sided_evidence_reaches_significance_with_enough_pairs(self):
        assert mcnemar_exact(0, 10) < 0.05
        assert mcnemar_exact(10, 0) < 0.05

    def test_symmetric_in_its_arguments(self):
        assert mcnemar_exact(3, 7) == mcnemar_exact(7, 3)

    def test_balanced_disagreement_is_not_significant(self):
        assert mcnemar_exact(5, 5) == 1.0

    def test_tiny_lopsided_result_still_cannot_be_significant(self):
        """Four discordant pairs all favouring one side is p=0.125: the
        result looks unanimous and means nothing."""
        assert mcnemar_exact(0, 4) > 0.05

    def test_minimum_discordant_pairs_is_the_real_threshold(self):
        needed = minimum_discordant_pairs(0.05)
        assert mcnemar_exact(0, needed) <= 0.05
        assert mcnemar_exact(0, needed - 1) > 0.05


class TestBootstrap:
    def test_is_reproducible_across_calls(self):
        """A statistic that changes between runs cannot gate a merge."""
        values = [0.2, -0.1, 0.4, 0.0, 0.3]
        assert paired_bootstrap_ci(values) == paired_bootstrap_ci(values)

    def test_interval_contains_the_point_estimate(self):
        values = [0.2, 0.3, 0.25, 0.4, 0.1]
        low, high = paired_bootstrap_ci(values)
        mean = sum(values) / len(values)
        assert low <= mean <= high

    def test_single_task_yields_a_degenerate_interval(self):
        assert paired_bootstrap_ci([0.5]) == (0.5, 0.5)

    def test_empty_input_is_zero(self):
        assert paired_bootstrap_ci([]) == (0.0, 0.0)


class TestTaskLevelOutcomes:
    def test_samples_collapse_to_one_rate_per_task(self):
        rates = task_level_outcomes(
            [[True, False, False, False], [False, False]],
            [[True, True, True, False], [True, True]],
        )
        assert rates == [(0.25, 0.75), (0.0, 1.0)]

    def test_uneven_sample_counts_pair_on_the_shorter_side(self):
        rates = task_level_outcomes([[True, True, True]], [[False]])
        assert rates == [(1.0, 0.0)]

    def test_tasks_without_paired_samples_are_dropped(self):
        assert task_level_outcomes([[]], [[]]) == []

    def test_mismatched_task_counts_are_rejected(self):
        with pytest.raises(ValueError):
            task_level_outcomes([[True]], [[True], [True]])


class TestSummarizePaired:
    def test_clear_improvement_over_enough_tasks_is_significant(self):
        """Six discordant tasks is the smallest suite that can reach
        alpha=0.05, because the exact two-sided floor is 2 * 0.5**n."""
        baseline = [[False] * 6 for _ in range(6)]
        candidate = [[True] * 6 for _ in range(6)]
        stats = summarize_paired(baseline, candidate)
        assert stats.effect == pytest.approx(1.0)
        assert stats.significant is True
        assert stats.sufficient_evidence is True
        assert stats.p_value < 0.05

    def test_four_tasks_cannot_reach_significance_however_many_samples(self):
        """Regression guard for the unit-of-analysis bug: 4 tasks with 50
        consistent samples each is still only 4 discordant tasks, and the
        exact floor for 4 is 2 * 0.5**4 = 0.125."""
        baseline = [[False] * 50 for _ in range(4)]
        candidate = [[True] * 50 for _ in range(4)]
        stats = summarize_paired(baseline, candidate)
        assert stats.effect == pytest.approx(1.0)
        assert stats.p_value == pytest.approx(0.125)
        assert stats.significant is False
        assert stats.sufficient_evidence is False

    def test_single_sample_per_task_is_reported_as_such(self):
        """The honest answer to a two-draw comparison is that it supports
        no inference, not a verdict."""
        stats = summarize_paired([[False], [False]], [[True], [True]])
        assert stats.samples_per_variant == 1
        assert stats.significant is False
        assert "supports no inference" in stats.note

    def test_small_suite_is_told_how_much_more_it_needs(self):
        stats = summarize_paired(
            [[False, False], [False, False]], [[True, True], [True, True]]
        )
        assert stats.sufficient_evidence is False
        assert "are needed" in stats.note
        assert "task(s)" in stats.note

    def test_single_task_is_flagged_as_carrying_no_interval(self):
        """A one-task suite must not present a zero-width bootstrap range
        as if it were a tight confidence interval."""
        stats = summarize_paired([[False] * 20], [[True] * 20])
        assert stats.tasks == 1
        assert stats.effect_ci_informative is False
        assert stats.significant is False
        assert stats.sufficient_evidence is False
        assert "supports no inference about tasks in general" in stats.note
        assert stats.interval_method == "wilson_score_within_single_task"

    def test_pass_rates_weight_every_task_equally(self):
        """A task with more recorded samples must not count for more."""
        baseline = [[False] * 20, [False] * 2]
        candidate = [[False] * 20, [True] * 2]
        stats = summarize_paired(baseline, candidate)
        # One of two tasks went 0 -> 1, so the mean per-task effect is 0.5
        # regardless of the 10x sample imbalance between them.
        assert stats.effect == pytest.approx(0.5)

    def test_noise_is_not_reported_as_a_difference(self):
        baseline = [[True, False, True, False] for _ in range(3)]
        candidate = [[False, True, False, True] for _ in range(3)]
        stats = summarize_paired(baseline, candidate)
        assert stats.effect == pytest.approx(0.0)
        assert stats.significant is False

    def test_identical_outcomes_produce_no_discordant_pairs(self):
        outcomes = [[True, True], [False, False]]
        stats = summarize_paired(outcomes, [list(row) for row in outcomes])
        assert stats.discordant_baseline == 0
        assert stats.discordant_candidate == 0
        assert stats.p_value == 1.0

    def test_regression_is_detected_with_a_negative_effect(self):
        stats = summarize_paired(
            [[True] * 6 for _ in range(6)], [[False] * 6 for _ in range(6)]
        )
        assert stats.effect < 0
        assert stats.significant is True

    def test_mismatched_task_counts_are_rejected(self):
        with pytest.raises(ValueError):
            summarize_paired([[True]], [[True], [True]])

    def test_payload_is_json_safe_and_names_its_methods(self):
        payload = summarize_paired([[True] * 4], [[False] * 4]).as_dict()
        assert payload["test"] == "mcnemar_exact_paired_over_tasks"
        assert payload["unit_of_analysis"] == "task"
        assert "wilson" in payload["interval_method"]
        assert isinstance(payload["effect_ci"], list)
        assert payload["effect_ci_informative"] is False
        assert set(payload["discordant_tasks"]) == {
            "baseline_only",
            "candidate_only",
        }


class TestBehavioralIntegration:
    """The corpus that runs in CI must exercise the statistical path."""

    def test_committed_corpus_records_repeated_samples(self):
        import json
        from pathlib import Path

        transcript = json.loads(
            Path("benchmarks/corpus/behavioral/transcript.json").read_text(
                encoding="utf-8"
            )
        )
        for record in transcript["records"]:
            assert len(record["samples"]) >= 5, record["task_id"]

    def test_corpus_replay_reports_a_significant_improvement(self):
        from pathlib import Path

        from aiharness.behavioral import (
            TaskCase,
            replay_model_fn,
            run_behavioral_eval,
        )
        from aiharness.jsonutil import load_json_file

        root = Path("benchmarks/corpus/behavioral")
        suite = load_json_file(str(root / "tasks.json"))
        transcript = load_json_file(str(root / "transcript.json"))
        baseline = (root / "baseline.md").read_text(encoding="utf-8")
        candidate = (root / "candidate.md").read_text(encoding="utf-8")
        tasks = [TaskCase.from_dict(task) for task in suite["tasks"]]
        result = run_behavioral_eval(
            baseline_instructions=baseline,
            candidate_instructions=candidate,
            tasks=tasks,
            model_fn=replay_model_fn(
                transcript["records"], baseline, candidate, tasks
            ),
            provenance=suite["provenance"],
        )
        assert result["decision"] == "candidate"
        assert result["decision_rule"] == "significance"
        assert result["statistics"]["significant"] is True
        assert result["statistics"]["effect"] > 0
        low, _high = result["statistics"]["effect_ci"]
        assert low > 0

    def test_replay_is_deterministic_including_its_statistics(self):
        from pathlib import Path

        from aiharness.behavioral import (
            TaskCase,
            replay_model_fn,
            run_behavioral_eval,
        )
        from aiharness.determinism import content_hash
        from aiharness.jsonutil import load_json_file

        root = Path("benchmarks/corpus/behavioral")
        suite = load_json_file(str(root / "tasks.json"))
        transcript = load_json_file(str(root / "transcript.json"))
        baseline = (root / "baseline.md").read_text(encoding="utf-8")
        candidate = (root / "candidate.md").read_text(encoding="utf-8")
        tasks = [TaskCase.from_dict(task) for task in suite["tasks"]]

        def run():
            return run_behavioral_eval(
                baseline_instructions=baseline,
                candidate_instructions=candidate,
                tasks=tasks,
                model_fn=replay_model_fn(
                    transcript["records"], baseline, candidate, tasks
                ),
                provenance=suite["provenance"],
            )

        assert content_hash(run()) == content_hash(run())
