"""Uncertainty quantification.

These pin the properties that let a behavioral result be used as
evidence: that an interval is honest at the extremes, that a paired test
only counts the pairs that carry information, that a small suite is told
it is too small rather than given a confident answer, and that the whole
thing is reproducible.
"""
from __future__ import annotations

import json

import pytest

from aiharness.stats import (
    mcnemar_exact,
    ComparisonStatistics,
    benjamini_hochberg,
    minimum_discordant_pairs,
    summarize_paired_graded,
    summarize_sweep,
    task_level_outcomes,
    wilcoxon_signed_rank,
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

    def test_uneven_sample_counts_are_rejected(self):
        """Truncating to the shorter side discarded draws that were
        recorded and paid for, and changed which observations the binary
        and graded paths each analyzed."""
        with pytest.raises(ValueError, match="same number on both sides"):
            task_level_outcomes([[True, True, True]], [[False]])

    def test_tasks_without_samples_are_rejected_not_dropped(self):
        """Dropping the task removed it from the suite silently, so the
        reported task count no longer matched the suite that ran."""
        with pytest.raises(ValueError, match="no samples"):
            task_level_outcomes([[]], [[]])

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
        # Named for the test that actually runs: the values compared are
        # per-task pass rates, so this is an exact sign test over task
        # directions, not McNemar over paired binary outcomes.
        assert payload["test"] == "exact_sign_test_over_task_directions"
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


class TestWilcoxonSignedRank:
    """Validated against hand-computable exact values."""

    def test_all_differences_favouring_one_side_at_n_six(self):
        # W=0, exact two-sided p = 2 * (1/2**6) = 0.03125
        statistic, p_value, n = wilcoxon_signed_rank([1, 2, 3, 4, 5, 6])
        assert statistic == 0
        assert p_value == pytest.approx(0.03125)
        assert n == 6

    def test_five_tasks_cannot_reach_alpha(self):
        # 2 * (1/2**5) = 0.0625 -> above 0.05, same floor as the exact
        # binary test: six moved tasks is the minimum either way.
        _statistic, p_value, _n = wilcoxon_signed_rank([1, 2, 3, 4, 5])
        assert p_value == pytest.approx(0.0625)

    def test_zero_differences_are_dropped(self):
        """A task where nothing moved carries no directional information,
        the same reason McNemar discards concordant pairs."""
        with_zeros = wilcoxon_signed_rank([0, 0, 1, 2, 3, 4, 5, 6])
        without = wilcoxon_signed_rank([1, 2, 3, 4, 5, 6])
        assert with_zeros == without

    def test_a_symmetric_split_is_no_evidence(self):
        _statistic, p_value, _n = wilcoxon_signed_rank([1, -1, 2, -2, 3, -3])
        assert p_value == 1.0

    def test_tied_magnitudes_share_averaged_ranks(self):
        _statistic, p_value, n = wilcoxon_signed_rank([1, 1, 1, 1, 1, 1])
        assert n == 6
        assert p_value == pytest.approx(0.03125)

    def test_all_zero_differences_yield_no_test(self):
        statistic, p_value, n = wilcoxon_signed_rank([0, 0, 0])
        assert (statistic, p_value, n) == (0.0, 1.0, 0)

    def test_empty_input_yields_no_test(self):
        assert wilcoxon_signed_rank([]) == (0.0, 1.0, 0)

    def test_direction_does_not_change_the_p_value(self):
        forward = wilcoxon_signed_rank([1, 2, 3, 4, 5, 6])[1]
        reverse = wilcoxon_signed_rank([-1, -2, -3, -4, -5, -6])[1]
        assert forward == reverse


class TestGradedSummary:
    def test_partial_credit_is_visible_where_binary_grading_is_blind(self):
        """The case this exists for: every task improves on assertions but
        no task crosses the all-or-nothing line, so the binary test sees
        six concordant pairs and reports nothing."""
        baseline_scores = [0.4] * 6
        candidate_scores = [0.8] * 6
        graded = summarize_paired_graded(baseline_scores, candidate_scores)
        assert graded.effect == pytest.approx(0.4)
        assert graded.significant is True

        binary = summarize_paired(
            [[False] * 5 for _ in range(6)], [[False] * 5 for _ in range(6)]
        )
        assert binary.significant is False
        assert binary.effect == 0.0

    def test_the_test_is_named_in_the_payload(self):
        payload = summarize_paired_graded([0.1] * 6, [0.9] * 6).as_dict()
        assert payload["test"] == "wilcoxon_signed_rank_over_tasks"
        assert payload["unit_of_analysis"] == "task"

    def test_a_single_task_is_flagged_as_carrying_no_interval(self):
        graded = summarize_paired_graded([0.2], [0.9])
        assert graded.tasks == 1
        assert graded.effect_ci_informative is False
        assert graded.significant is False
        assert "supports no inference about tasks in general" in graded.note

    def test_no_movement_says_there_is_nothing_to_test(self):
        graded = summarize_paired_graded([0.5] * 4, [0.5] * 4)
        assert graded.significant is False
        assert "nothing to test" in graded.note

    def test_too_few_moved_tasks_is_reported_as_such(self):
        graded = summarize_paired_graded([0.1] * 3, [0.9] * 3)
        assert graded.sufficient_evidence is False
        assert "are needed" in graded.note

    def test_regression_produces_a_negative_effect(self):
        graded = summarize_paired_graded([0.9] * 6, [0.2] * 6)
        assert graded.effect < 0
        assert graded.significant is True

    def test_improved_and_degraded_task_counts_are_reported(self):
        graded = summarize_paired_graded([0.5, 0.5], [0.9, 0.1])
        assert graded.discordant_candidate == 1
        assert graded.discordant_baseline == 1

    def test_mismatched_task_counts_are_rejected(self):
        with pytest.raises(ValueError, match="same tasks"):
            summarize_paired_graded([0.1], [0.1, 0.2])

    def test_empty_input_does_not_divide_by_zero(self):
        graded = summarize_paired_graded([], [])
        assert graded.tasks == 0
        assert "no paired tasks" in graded.note


class TestMultiplicityControl:
    def test_uncorrected_testing_manufactures_winners(self):
        """Twenty resources swept, one real effect and two borderline
        nulls. Read individually all three clear 0.05; under FDR control
        only the real one survives."""
        p_values = [0.001, 0.04, 0.045] + [0.5] * 17
        uncorrected = sum(1 for value in p_values if value <= 0.05)
        survivors = benjamini_hochberg(p_values, alpha=0.05)
        assert uncorrected == 3
        assert survivors[0] is True
        assert sum(survivors) == 1

    def test_a_single_strong_result_survives_among_noise(self):
        survivors = benjamini_hochberg([0.0001] + [0.6] * 9)
        assert survivors == [True] + [False] * 9

    def test_nothing_survives_when_everything_is_noise(self):
        assert not any(benjamini_hochberg([0.5] * 10))

    def test_order_of_input_is_preserved(self):
        survivors = benjamini_hochberg([0.9, 0.0001, 0.9])
        assert survivors == [False, True, False]

    def test_empty_input_is_empty_output(self):
        assert benjamini_hochberg([]) == []

    def test_bh_is_less_conservative_than_bonferroni(self):
        """On a large catalog, family-wise control rejects nothing; FDR is
        the right error rate for deciding what to look at next."""
        p_values = [0.001, 0.002, 0.003, 0.004, 0.005]
        bh = sum(benjamini_hochberg(p_values, alpha=0.05))
        bonferroni = sum(1 for p in p_values if p <= 0.05 / len(p_values))
        assert bh >= bonferroni


class TestSweepSummary:
    def _stats(self, effect, p_value, significant):
        return ComparisonStatistics(
            tasks=8,
            samples_per_variant=5,
            baseline_rate=0.5,
            candidate_rate=0.5 + effect,
            effect=effect,
            effect_ci=(0.0, 0.0),
            baseline_ci=(0.0, 1.0),
            candidate_ci=(0.0, 1.0),
            discordant_baseline=0,
            discordant_candidate=8,
            p_value=p_value,
            alpha=0.05,
            significant=significant,
            sufficient_evidence=True,
            note="",
        )

    def test_both_verdicts_are_reported(self):
        """Showing the pair makes the cost of the sweep visible instead of
        silently changing an answer the reader already saw."""
        results = summarize_sweep(
            [
                ("skill-a", self._stats(0.4, 0.001, True)),
                ("skill-b", self._stats(0.1, 0.049, True)),
            ]
        )
        by_name = {result.name: result for result in results}
        assert by_name["skill-a"].significant_adjusted is True
        assert by_name["skill-b"].significant_alone is True

    def test_a_comparison_not_significant_alone_never_becomes_significant(self):
        results = summarize_sweep([("x", self._stats(0.4, 0.001, False))])
        assert results[0].significant_adjusted is False

    def test_input_order_is_preserved(self):
        results = summarize_sweep(
            [
                ("first", self._stats(0.1, 0.5, False)),
                ("second", self._stats(0.4, 0.001, True)),
            ]
        )
        assert [result.name for result in results] == ["first", "second"]

    def test_empty_sweep_is_empty(self):
        assert summarize_sweep([]) == []

    def test_payload_is_json_safe(self):
        result = summarize_sweep([("x", self._stats(0.4, 0.001, True))])[0]
        assert json.loads(json.dumps(result.as_dict()))["name"] == "x"
