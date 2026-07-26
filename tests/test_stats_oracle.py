"""Reference values for the statistics, computed once and pinned here.

"The estimands are coherent" is checkable only against known-good
numbers. The package ships no numerical dependency and should not
acquire one — a merge gate that needs SciPy installed is a merge gate
that breaks on an offline runner — so the reference values live here as
constants, each with the closed form or reference implementation that
produced it.

Reviewed by reading is how the previous estimands shipped. These are the
tests that would have caught them.
"""
from __future__ import annotations

import math

import pytest

from aiharness.stats import (
    ESTIMAND_MEAN_EFFECT,
    ESTIMAND_TASK_DIRECTION,
    mcnemar_exact,
    paired_permutation_p,
    summarize_paired,
    validate_alpha,
    wilcoxon_signed_rank,
    wilson_interval,
    z_for,
)


class TestNormalQuantiles:
    """Two-sided z values, from the standard normal inverse CDF."""

    @pytest.mark.parametrize(
        "alpha,expected",
        [
            (0.05, 1.959963985),
            (0.01, 2.575829304),
            (0.10, 1.644853627),
            (0.20, 1.281551566),
            (0.50, 0.674489750),
        ],
    )
    def test_quantile_matches_the_reference_value(self, alpha, expected):
        assert z_for(alpha) == pytest.approx(expected, abs=1e-9)

    def test_an_uncommon_alpha_is_not_silently_the_95_percent_value(self):
        """A table lookup returned 1.96 for every alpha it did not know,
        so an advertised 80% interval was computed as a 95% one."""
        assert z_for(0.20) != z_for(0.05)

    @pytest.mark.parametrize("alpha", [0.0, 1.0, -0.1, 1.5, float("nan"), float("inf")])
    def test_impossible_alphas_are_rejected(self, alpha):
        with pytest.raises(ValueError):
            validate_alpha(alpha)

    def test_a_boolean_is_not_a_significance_level(self):
        with pytest.raises(ValueError):
            validate_alpha(True)


class TestExactSignTest:
    """Two-sided exact binomial, p = 2 * sum_{i<=k} C(n,i) / 2**n."""

    @pytest.mark.parametrize(
        "baseline_only,candidate_only,expected",
        [
            (0, 6, 2 * 1 / 64),
            (1, 5, 2 * 7 / 64),
            (0, 10, 2 * 1 / 1024),
            (1, 9, 2 * 11 / 1024),
            (3, 3, 1.0),
            (0, 0, 1.0),
        ],
    )
    def test_matches_the_closed_form(self, baseline_only, candidate_only, expected):
        assert mcnemar_exact(baseline_only, candidate_only) == pytest.approx(expected)

    def test_five_discordant_tasks_cannot_reach_alpha_0_05(self):
        """2 * 0.5**5 = 0.0625. The floor is six, and no number of extra
        samples on the same tasks moves it."""
        assert mcnemar_exact(0, 5) == pytest.approx(0.0625)
        assert mcnemar_exact(0, 5) > 0.05


class TestWilcoxonExactness:
    """The dynamic program must agree with brute-force enumeration."""

    @staticmethod
    def _enumerated_p(values):
        n = len(values)
        order = sorted(range(n), key=lambda i: abs(values[i]))
        ranks = [0.0] * n
        position = 0
        while position < n:
            end = position
            while (
                end + 1 < n
                and abs(values[order[end + 1]]) == abs(values[order[position]])
            ):
                end += 1
            average = (position + end) / 2 + 1
            for i in range(position, end + 1):
                ranks[order[i]] = average
            position = end + 1
        positive = sum(ranks[i] for i in range(n) if values[i] > 0)
        negative = sum(ranks[i] for i in range(n) if values[i] < 0)
        statistic = min(positive, negative)
        hits = sum(
            1
            for mask in range(1 << n)
            if sum(ranks[i] for i in range(n) if mask & (1 << i)) <= statistic
        )
        return min(1.0, 2.0 * hits / (1 << n))

    @pytest.mark.parametrize(
        "values",
        [
            [0.5],
            [0.5, -0.5],
            [0.2, 0.2, 0.2, -0.2],
            [1.0, 0.5, 0.25, -0.125, -0.0625],
            [0.2] * 6,
            [0.2] * 5 + [-0.2],
            [0.1, 0.1, 0.2, 0.2, 0.3, -0.3, -0.1, 0.4],
            [0.5, -0.5, 0.5, -0.5, 0.5, -0.5, 0.5, -0.5, 0.5, 0.5],
        ],
    )
    def test_dp_equals_enumeration(self, values):
        assert wilcoxon_signed_rank(values)[1] == pytest.approx(
            self._enumerated_p(values), abs=1e-12
        )

    def test_six_one_sided_differences_give_the_sign_test_floor(self):
        """Hand-computable: with every difference positive the smaller
        rank sum is 0, so p = 2 * 0.5**6."""
        _statistic, p_value, n = wilcoxon_signed_rank([0.3] * 6)
        assert n == 6
        assert p_value == pytest.approx(2 * 0.5**6)

    def test_zero_differences_are_dropped_from_the_count(self):
        _statistic, _p, n = wilcoxon_signed_rank([0.3, 0.0, -0.2, 0.0])
        assert n == 2

    def test_twenty_tasks_is_not_a_performance_cliff(self):
        """The old exact branch enumerated 2**n sign assignments — over a
        million at n=20, seconds inside a merge gate."""
        import time

        started = time.monotonic()
        wilcoxon_signed_rank([0.1 * (i + 1) for i in range(20)])
        assert time.monotonic() - started < 0.5

    def test_the_exact_range_extends_past_twenty(self):
        """21 tasks used to fall back to an approximation that omitted
        the tie correction; the exact distribution covers it now."""
        _statistic, p_value, n = wilcoxon_signed_rank([0.2] * 16 + [-0.2] * 6)
        assert n == 22
        # Exact value for this configuration, from the rank-sum
        # distribution: the approximations bracketed it at 0.064
        # (uncorrected) and 0.035 (tie-corrected), and neither was right.
        assert p_value == pytest.approx(0.05247, abs=5e-5)


class TestTieCorrection:
    """Above the exact range the approximation must correct for ties."""

    @staticmethod
    def _uncorrected(values):
        n = len(values)
        order = sorted(range(n), key=lambda i: abs(values[i]))
        ranks = [0.0] * n
        position = 0
        while position < n:
            end = position
            while (
                end + 1 < n
                and abs(values[order[end + 1]]) == abs(values[order[position]])
            ):
                end += 1
            average = (position + end) / 2 + 1
            for i in range(position, end + 1):
                ranks[order[i]] = average
            position = end + 1
        positive = sum(ranks[i] for i in range(n) if values[i] > 0)
        negative = sum(ranks[i] for i in range(n) if values[i] < 0)
        statistic = min(positive, negative)
        mean = n * (n + 1) / 4
        variance = n * (n + 1) * (2 * n + 1) / 24
        z = (abs(statistic - mean) - 0.5) / math.sqrt(variance)
        return min(1.0, 2.0 * (1.0 - 0.5 * (1 + math.erf(z / math.sqrt(2)))))

    def test_heavily_tied_data_differs_from_the_uncorrected_form(self):
        """All magnitudes equal is the maximum tie structure. Omitting
        the correction inflates the variance and so the p-value."""
        values = [0.2] * 150 + [-0.2] * 60
        _statistic, corrected, n = wilcoxon_signed_rank(values)
        assert n == 210  # past the exact range
        assert corrected < self._uncorrected(values)


class TestPermutationTest:
    """Sign-flip permutation over the per-task differences."""

    def test_exact_for_small_suites(self):
        """Every difference positive: only the all-positive and
        all-negative assignments are as extreme, so p = 2/2**n."""
        assert paired_permutation_p([0.4] * 5) == pytest.approx(2 / 32)
        assert paired_permutation_p([0.4] * 8) == pytest.approx(2 / 256)

    def test_a_single_dominant_difference_cannot_be_significant(self):
        """One task moving a lot among nine moving slightly the other
        way: every sign assignment that flips the big one is at least as
        extreme, so the mean is not distinguishable from noise."""
        assert paired_permutation_p([0.1] * 9 + [-1.0]) > 0.05

    def test_it_is_deterministic_across_runs(self):
        values = [0.3, -0.1, 0.2, 0.05, -0.4, 0.15, 0.25, -0.05, 0.1, 0.2] * 4
        assert paired_permutation_p(values) == paired_permutation_p(values)


class TestEstimandCoherence:
    """The reported p-value, estimate, and direction are one quantity."""

    @staticmethod
    def _conflict_suite():
        """Nine tasks improve 0.5 -> 0.6; one collapses 1.0 -> 0.0.

        The task count favours the candidate 9:1 while the mean falls.
        This is the shape that produced a significant *degradation* from
        a p-value testing the opposite direction.
        """
        baseline, candidate = [], []
        for _ in range(9):
            baseline.append([True] * 5 + [False] * 5)
            candidate.append([True] * 6 + [False] * 4)
        baseline.append([True] * 10)
        candidate.append([False] * 10)
        return baseline, candidate

    def test_task_direction_decides_in_its_own_direction(self):
        stats = summarize_paired(
            *self._conflict_suite(), primary_estimand=ESTIMAND_TASK_DIRECTION
        )
        assert stats.significant is True
        assert stats.direction == "candidate"
        assert stats.p_value == pytest.approx(2 * 11 / 1024)

    def test_mean_effect_decides_in_its_own_direction(self):
        stats = summarize_paired(
            *self._conflict_suite(), primary_estimand=ESTIMAND_MEAN_EFFECT
        )
        assert stats.direction == "baseline"
        # Not significant: one task carries the whole mean.
        assert stats.significant is False

    def test_the_significance_and_direction_never_come_from_different_tests(self):
        for primary in (ESTIMAND_TASK_DIRECTION, ESTIMAND_MEAN_EFFECT):
            stats = summarize_paired(*self._conflict_suite(), primary_estimand=primary)
            chosen = stats.estimand(primary)
            assert stats.p_value == chosen.p_value
            assert stats.direction == chosen.direction
            assert stats.significant == chosen.significant

    def test_both_estimands_are_always_reported(self):
        payload = summarize_paired(*self._conflict_suite()).as_dict()
        names = {estimand["name"] for estimand in payload["estimands"]}
        assert names == {ESTIMAND_TASK_DIRECTION, ESTIMAND_MEAN_EFFECT}
        assert payload["primary_estimand"] == ESTIMAND_TASK_DIRECTION

    def test_an_unknown_primary_estimand_is_rejected(self):
        with pytest.raises(ValueError, match="unknown primary estimand"):
            summarize_paired([[True]], [[False]], primary_estimand="vibes")


class TestDegenerateIntervals:
    def test_zero_between_task_variance_is_not_an_informative_interval(self):
        """Eight tasks all moving 0 -> 1 produce a zero-width bootstrap
        interval, which is exact and says nothing about other tasks."""
        baseline = [[False] * 5 for _ in range(8)]
        candidate = [[True] * 5 for _ in range(8)]
        payload = summarize_paired(baseline, candidate).as_dict()
        assert payload["effect_ci"] == [1.0, 1.0]
        assert payload["effect_ci_informative"] is False
        assert payload["interval_method"] == "degenerate_zero_variance_between_tasks"

    def test_a_single_task_is_never_informative(self):
        payload = summarize_paired([[True] * 4], [[False] * 4]).as_dict()
        assert payload["effect_ci_informative"] is False
        assert "wilson" in payload["interval_method"]


class TestSampleAccounting:
    def test_the_reported_sample_count_is_the_floor(self):
        """Reporting the maximum let the decision rule read its path from
        the single best-recorded task in the suite."""
        baseline = [[True] * 2, [True] * 20]
        candidate = [[False] * 2, [False] * 20]
        payload = summarize_paired(baseline, candidate).as_dict()
        assert payload["samples_per_variant"] == 2
        assert payload["samples_per_task"] == [2, 20]

    def test_float_noise_does_not_decide_a_task(self):
        """Rates are sums of fractions; three of nine and one of three
        are equal but need not be bit-identical."""
        baseline = [[True] * 1 + [False] * 2] * 6
        candidate = [[True] * 1 + [False] * 2] * 6
        payload = summarize_paired(baseline, candidate).as_dict()
        assert payload["discordant_tasks"] == {"baseline_only": 0, "candidate_only": 0}
        assert payload["direction"] == "tie"


class TestWilsonBounds:
    def test_extremes_are_exactly_zero_and_one(self):
        assert wilson_interval(0, 5)[0] == 0.0
        assert wilson_interval(5, 5)[1] == 1.0

    def test_reference_value(self):
        """Wilson 95% for 5/10, from the closed form."""
        low, high = wilson_interval(5, 10)
        assert low == pytest.approx(0.2365, abs=1e-4)
        assert high == pytest.approx(0.7635, abs=1e-4)
