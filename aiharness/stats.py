"""Uncertainty quantification for behavioral comparisons.

A single recorded output per task measures one draw from a stochastic
process. Declaring "the candidate improved performance" from two such
draws is not a measurement, it is a coin flip with a narrative. This
module supplies the pieces needed to say how much of an observed
difference is signal:

- :func:`wilson_interval` — a confidence interval for a pass rate that
  behaves at the extremes, where the normal approximation produces
  intervals extending past 0 or 1 and reports zero width at 0/n and n/n;
- :func:`mcnemar_exact` — the exact paired test for binary outcomes.
  Baseline and candidate answer the *same* tasks, so the pairing is real
  and only the discordant pairs carry information about which is better;
- :func:`paired_bootstrap_ci` — an interval for the mean paired
  difference, resampling *tasks* rather than individual samples because
  the task is the unit a claim generalizes over.

**Unit of analysis.** Repeated samples of one task are correlated draws
on the same problem, not independent trials. Feeding sample-level
discordant counts to a paired test treats those pseudo-replicates as
independent and inflates significance — on a 3-task suite with 5
consistent samples each it reports p=6e-5 where the task-level ceiling
is 2*0.5**3 = 0.25. Every test here therefore aggregates each task to a
single outcome *first* (:func:`task_level_outcomes`) and tests over
tasks. Sample counts still matter: they sharpen each task's own estimate
and decide ties, and they are reported, but they never enter the
degrees of freedom of the test.

Everything is pure Python: no numerical dependency to pin, and the
bootstrap is seeded from the data itself so a rerun on another machine
produces the same interval. A statistic that changes between runs cannot
be used in a merge gate.
"""
from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass
from statistics import NormalDist
from typing import List, Optional, Sequence, Tuple

#: Above this many non-tied tasks the exact distribution is still cheap
#: by dynamic programming, but the rank lattice grows quadratically, so
#: the normal approximation with tie correction takes over.
EXACT_WILCOXON_MAX_N = 200

DEFAULT_ALPHA = 0.05
DEFAULT_BOOTSTRAP_ITERATIONS = 2000

#: Difference below which two per-task rates are treated as equal.
#: Rates are sums of fractions, so two tasks that genuinely tied can
#: differ in the last bit; comparing with bare ``>`` let that decide a
#: task's winner and, through the win/loss tally, the verdict.
RATE_EPSILON = 1e-9


def validate_alpha(alpha: float, context: str = "alpha") -> float:
    """Reject a significance level that cannot mean anything.

    Silently substituting a default for a nonsense value is how a run
    ends up reporting an interval at a confidence nobody chose.
    """
    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
        raise ValueError(f"{context} must be a number, got {type(alpha).__name__}")
    alpha = float(alpha)
    if not math.isfinite(alpha) or not 0.0 < alpha < 1.0:
        raise ValueError(f"{context} must be strictly between 0 and 1, got {alpha!r}")
    return alpha


def validate_unit_interval(value: float, context: str) -> float:
    """Reject a threshold outside [0, 1]."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{context} must be a number, got {type(value).__name__}")
    value = float(value)
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(f"{context} must be between 0 and 1 inclusive, got {value!r}")
    return value


def z_for(alpha: float) -> float:
    """Two-sided normal quantile for ``alpha``.

    Computed rather than looked up. The previous table covered three
    levels and silently returned the 95% value for anything else, so
    ``--alpha 0.20`` advertised an 80% interval and computed a 95% one.
    """
    alpha = validate_alpha(alpha)
    return NormalDist().inv_cdf(1.0 - alpha / 2.0)


def wilson_interval(
    successes: int, trials: int, alpha: float = DEFAULT_ALPHA
) -> Tuple[float, float]:
    """Wilson score interval for a binomial proportion.

    Preferred over the normal approximation because a pass rate of 0/5 or
    5/5 is exactly the case a small eval suite produces, and the normal
    approximation reports a zero-width interval there — infinite
    confidence from five samples.
    """
    if trials <= 0:
        return (0.0, 1.0)
    z = z_for(alpha)
    phat = successes / trials
    denominator = 1 + z * z / trials
    center = (phat + z * z / (2 * trials)) / denominator
    margin = (
        z
        * math.sqrt(phat * (1 - phat) / trials + z * z / (4 * trials * trials))
        / denominator
    )
    low = max(0.0, center - margin)
    high = min(1.0, center + margin)
    # At the extremes the bound is exactly 0 or 1 analytically, and only
    # floating-point residue puts it a fraction away. Reporting a lower
    # bound of 2.8e-17 for zero successes is noise pretending to be a
    # measurement.
    if successes <= 0:
        low = 0.0
    if successes >= trials:
        high = 1.0
    return (low, high)


def _binomial_cdf(k: int, n: int, p: float = 0.5) -> float:
    """P(X <= k) for X ~ Binomial(n, p), computed exactly."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    total = 0.0
    for i in range(0, k + 1):
        total += math.comb(n, i) * (p ** i) * ((1 - p) ** (n - i))
    return min(1.0, total)


def mcnemar_exact(baseline_only: int, candidate_only: int) -> float:
    """Two-sided exact binomial (sign) test over discordant units.

    Named ``mcnemar_exact`` for the case it was written for — paired
    binary outcomes, where this *is* McNemar's exact test. Callers that
    pass counts of per-task *rate* directions are running an exact sign
    test, which is equally valid and differently named; see
    ``ComparisonStatistics.test`` for what a given result reports.

    ``baseline_only`` counts pairs the baseline passed and the candidate
    failed; ``candidate_only`` the reverse. Pairs where both passed or
    both failed carry no information about which revision is better and
    are correctly excluded — which is also why a suite where both
    revisions pass everything can never reach significance no matter how
    many samples are recorded.
    """
    discordant = baseline_only + candidate_only
    if discordant == 0:
        return 1.0
    smaller = min(baseline_only, candidate_only)
    return min(1.0, 2.0 * _binomial_cdf(smaller, discordant, 0.5))


def paired_permutation_p(
    differences: Sequence[float], iterations: int = 10000
) -> float:
    """Two-sided p-value for the mean paired difference.

    Under the null that the revision changed nothing, the sign attached
    to each task's difference is arbitrary, so the reference
    distribution is the mean under every reassignment of signs. That is
    the right test for *this* estimand: it asks about the mean, which is
    what the effect and its interval report, rather than about how many
    tasks moved.

    Exact by enumeration while the sign space is small, and otherwise a
    Monte Carlo sample of it, seeded from the data so a rerun on another
    machine produces the same p-value. A statistic that changes between
    runs cannot be used in a merge gate.
    """
    values = [value for value in differences if value != 0.0]
    n = len(values)
    if n == 0:
        return 1.0
    observed = abs(sum(values))
    # A tolerance, because summing the same floats in a different order
    # is exactly what a permutation does.
    tolerance = 1e-12 * max(1.0, sum(abs(value) for value in values))

    if n <= 22:
        at_least_as_extreme = 0
        for mask in range(1 << n):
            total = 0.0
            for index, value in enumerate(values):
                total += -value if mask & (1 << index) else value
            if abs(total) >= observed - tolerance:
                at_least_as_extreme += 1
        return min(1.0, at_least_as_extreme / (1 << n))

    rng = random.Random(_seed_from(values))
    at_least_as_extreme = 1  # the observed assignment is one of them
    for _ in range(iterations):
        total = sum(
            -value if rng.getrandbits(1) else value for value in values
        )
        if abs(total) >= observed - tolerance:
            at_least_as_extreme += 1
    return min(1.0, at_least_as_extreme / (iterations + 1))


def _seed_from(values: Sequence[float]) -> int:
    """Derive a deterministic seed from the data being resampled."""
    digest = hashlib.sha256(
        ",".join(f"{value:.10f}" for value in values).encode("utf-8")
    ).hexdigest()
    return int(digest[:16], 16)


def _bootstrap_mean_ci(
    values: Sequence[float],
    alpha: float = DEFAULT_ALPHA,
    iterations: int = DEFAULT_BOOTSTRAP_ITERATIONS,
) -> Tuple[float, float]:
    """Percentile bootstrap interval for the mean of per-task values."""
    values = list(values)
    if not values:
        return (0.0, 0.0)
    if len(values) == 1:
        # One task supports no resampling. The point estimate is returned,
        # but callers must not read this as a tight interval: it is a
        # zero-width placeholder, and ``effect_ci_informative`` says so.
        return (values[0], values[0])
    rng = random.Random(_seed_from(values))
    n = len(values)
    means: List[float] = []
    for _ in range(max(1, iterations)):
        resample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(sum(resample) / n)
    means.sort()
    lower_index = int((alpha / 2) * len(means))
    upper_index = min(len(means) - 1, int((1 - alpha / 2) * len(means)))
    return (means[lower_index], means[upper_index])


def paired_bootstrap_ci(
    differences: Sequence[float],
    alpha: float = DEFAULT_ALPHA,
    iterations: int = DEFAULT_BOOTSTRAP_ITERATIONS,
) -> Tuple[float, float]:
    """Percentile bootstrap interval for the mean paired difference.

    The sequence is one difference per *task*. Resampling tasks (rather
    than individual samples) is what makes the interval a statement about
    performance on tasks like these, instead of a statement about the
    particular tasks in the suite.
    """
    return _bootstrap_mean_ci(differences, alpha=alpha, iterations=iterations)


def _build_estimands(
    task_differences: Sequence[float],
    baseline_only: int,
    candidate_only: int,
    alpha: float,
    task_count: int,
) -> Tuple[Estimand, ...]:
    """Compute every estimand over the same per-task differences.

    Each one carries its own test and its own direction. Reporting them
    side by side is deliberate: when they disagree, that disagreement is
    the finding — a change that helps most tasks a little while breaking
    one badly is a real pattern, and collapsing it into a single verdict
    hides it.
    """
    needed = minimum_discordant_tasks(alpha)
    discordant = baseline_only + candidate_only

    sign_p = mcnemar_exact(baseline_only, candidate_only)
    sign_sufficient = discordant >= needed and task_count >= 2
    sign_estimate = float(candidate_only - baseline_only)
    sign_direction = _direction_of(sign_estimate, epsilon=0.0)

    mean_effect = (
        sum(task_differences) / len(task_differences) if task_differences else 0.0
    )
    mean_p = paired_permutation_p(task_differences)
    moved = sum(1 for value in task_differences if abs(value) > RATE_EPSILON)
    mean_sufficient = moved >= needed and task_count >= 2
    ci_informative = task_count >= 2

    return (
        Estimand(
            name=ESTIMAND_TASK_DIRECTION,
            description="On how many tasks did each revision do better?",
            estimate=sign_estimate,
            test="exact_sign_test_over_task_directions",
            p_value=sign_p,
            direction=sign_direction,
            significant=sign_p <= alpha and sign_direction != "tie" and sign_sufficient,
            sufficient_evidence=sign_sufficient,
        ),
        Estimand(
            name=ESTIMAND_MEAN_EFFECT,
            description="By how much did the mean per-task score move?",
            estimate=mean_effect,
            test="paired_sign_permutation_over_tasks",
            p_value=mean_p,
            direction=_direction_of(mean_effect),
            significant=(
                mean_p <= alpha
                and _direction_of(mean_effect) != "tie"
                and mean_sufficient
            ),
            sufficient_evidence=mean_sufficient,
            interval=paired_bootstrap_ci(task_differences, alpha=alpha),
            interval_informative=ci_informative,
        ),
    )


def task_level_outcomes(
    baseline_outcomes: Sequence[Sequence[bool]],
    candidate_outcomes: Sequence[Sequence[bool]],
) -> List[Tuple[float, float]]:
    """Reduce each task's samples to one ``(baseline_rate, candidate_rate)``.

    This is the aggregation that makes the paired test honest. Samples
    within a task are correlated draws on the same problem; collapsing
    them to a per-task pass rate before testing means the test's unit of
    analysis is the task — the same unit the bootstrap resamples and the
    same unit a claim about "tasks like these" generalizes over.
    """
    if len(baseline_outcomes) != len(candidate_outcomes):
        raise ValueError("paired outcomes must cover the same tasks")
    rates: List[Tuple[float, float]] = []
    for index, (baseline_task, candidate_task) in enumerate(
        zip(baseline_outcomes, candidate_outcomes, strict=True)
    ):
        # Unequal sample counts are a recording defect, not something to
        # paper over. Truncating to the shorter side silently discarded
        # draws that were paid for and changed which observations the
        # analysis saw; dropping an empty task removed it from the suite
        # without saying so.
        if len(baseline_task) != len(candidate_task):
            raise ValueError(
                f"task {index} recorded {len(baseline_task)} baseline sample(s) "
                f"and {len(candidate_task)} candidate sample(s); a paired "
                "comparison needs the same number on both sides — re-record "
                "the transcript or drop the task"
            )
        if not baseline_task:
            raise ValueError(
                f"task {index} recorded no samples for either revision; "
                "remove it from the suite rather than leaving it unrecorded"
            )
        paired = len(baseline_task)
        base_hits = sum(1 for value in baseline_task if value)
        cand_hits = sum(1 for value in candidate_task if value)
        rates.append((base_hits / paired, cand_hits / paired))
    return rates


#: The estimands a comparison can gate on. They answer different
#: questions and can point in opposite directions on the same data —
#: nine tasks improving slightly while one collapses moves the task
#: count one way and the mean the other. Naming which one decides is
#: what stops the p-value from being borrowed from one and the direction
#: from another.
ESTIMAND_TASK_DIRECTION = "task_direction"
ESTIMAND_MEAN_EFFECT = "mean_task_effect"
ESTIMANDS = (ESTIMAND_TASK_DIRECTION, ESTIMAND_MEAN_EFFECT)


@dataclass(frozen=True)
class Estimand:
    """One question, with the test and estimate that answer *it*.

    ``direction`` comes from this estimand's own estimate, and
    ``p_value`` from the test of that same estimate, so a caller cannot
    combine a significance claim with a direction the test never
    examined.
    """

    name: str
    description: str
    estimate: float
    test: str
    p_value: float
    direction: str
    significant: bool
    sufficient_evidence: bool
    interval: Optional[Tuple[float, float]] = None
    interval_informative: bool = True

    def as_dict(self) -> dict:
        payload = {
            "name": self.name,
            "question": self.description,
            "estimate": round(self.estimate, 4),
            "test": self.test,
            "p_value": round(self.p_value, 6),
            "direction": self.direction,
            "significant": self.significant,
            "sufficient_evidence": self.sufficient_evidence,
        }
        if self.interval is not None:
            payload["interval"] = [round(value, 4) for value in self.interval]
            payload["interval_informative"] = self.interval_informative
        return payload


def _direction_of(value: float, epsilon: float = RATE_EPSILON) -> str:
    if value > epsilon:
        return "candidate"
    if value < -epsilon:
        return "baseline"
    return "tie"


@dataclass
class ComparisonStatistics:
    """The evidence behind a behavioral verdict.

    Carries every estimand it computed and names the one that decides.
    The top-level ``effect``, ``p_value``, ``significant``, and
    ``direction`` are the primary estimand's, never a mixture.
    """

    tasks: int
    samples_per_variant: int
    baseline_rate: float
    candidate_rate: float
    effect: float
    effect_ci: Tuple[float, float]
    baseline_ci: Tuple[float, float]
    candidate_ci: Tuple[float, float]
    discordant_baseline: int
    discordant_candidate: int
    p_value: float
    alpha: float
    significant: bool
    sufficient_evidence: bool
    note: str
    estimands: Tuple[Estimand, ...] = ()
    primary_estimand: str = ESTIMAND_TASK_DIRECTION
    direction: str = "tie"
    samples_per_task: Tuple[int, ...] = ()
    effect_ci_informative: bool = True
    interval_method: str = "percentile_bootstrap_over_tasks"
    # Named for what it is. The values compared are per-task pass
    # *rates*, so this is an exact sign test on the direction each task
    # moved -- valid, but not McNemar, which pairs binary outcomes.
    test: str = "exact_sign_test_over_task_directions"

    def estimand(self, name: str) -> Optional[Estimand]:
        for candidate in self.estimands:
            if candidate.name == name:
                return candidate
        return None

    @property
    def primary(self) -> Optional[Estimand]:
        return self.estimand(self.primary_estimand)

    def as_dict(self) -> dict:
        return {
            "tasks": self.tasks,
            "samples_per_variant": self.samples_per_variant,
            "samples_per_task": list(self.samples_per_task),
            "baseline_pass_rate": round(self.baseline_rate, 4),
            "candidate_pass_rate": round(self.candidate_rate, 4),
            "effect": round(self.effect, 4),
            "effect_ci": [round(value, 4) for value in self.effect_ci],
            "effect_ci_informative": self.effect_ci_informative,
            "baseline_pass_rate_ci": [round(v, 4) for v in self.baseline_ci],
            "candidate_pass_rate_ci": [round(v, 4) for v in self.candidate_ci],
            # The unit is the task: a task is discordant when the two
            # revisions reached different pass rates on it.
            "discordant_tasks": {
                "baseline_only": self.discordant_baseline,
                "candidate_only": self.discordant_candidate,
            },
            "p_value": round(self.p_value, 6),
            "alpha": self.alpha,
            "significant": self.significant,
            "direction": self.direction,
            "sufficient_evidence": self.sufficient_evidence,
            "test": self.test,
            "unit_of_analysis": "task",
            "interval_method": self.interval_method,
            "primary_estimand": self.primary_estimand,
            "estimands": [estimand.as_dict() for estimand in self.estimands],
            "note": self.note,
        }


def minimum_discordant_tasks(alpha: float = DEFAULT_ALPHA) -> int:
    """Smallest number of discordant *tasks* that can reach ``alpha``.

    With all discordant tasks favouring one side, the exact two-sided
    p-value is ``2 * 0.5**n``. Below this count no result can be
    significant, however lopsided it looks — worth reporting, because
    "add more tasks" is actionable and "inconclusive" alone is not.

    Note the unit: adding samples to an existing task sharpens that
    task's estimate but never moves this threshold. Only new tasks do.
    """
    n = 1
    while n < 64:
        if 2.0 * (0.5 ** n) <= alpha:
            return n
        n += 1
    return n  # pragma: no cover - unreachable for sane alpha


#: Retained name for the same threshold. The unit is the task, not the
#: sample pair — see :func:`minimum_discordant_tasks`.
minimum_discordant_pairs = minimum_discordant_tasks


def wilcoxon_signed_rank(
    differences: Sequence[float], alpha: float = DEFAULT_ALPHA
) -> Tuple[float, float, int]:
    """Paired test for continuous or ordinal per-task differences.

    Binary pass/fail throws away most of what a trajectory eval measures.
    A task that went from 2 of 5 assertions to 4 of 5 improved; a test
    over "did every assertion pass" scores it as no change on both sides.
    This is the test for that case: it works on the magnitudes of the
    per-task differences, needing only that they are orderable.

    Returns ``(statistic, p_value, effective_n)``. Zero differences are
    dropped, matching the convention that a task where nothing moved
    carries no information about direction — the same reason the sign
    test discards concordant pairs.

    The p-value is exact for ``n <= 20`` by enumerating all sign
    assignments, and a normal approximation with continuity correction
    above that, where the exact computation stops being cheap and the
    approximation is good.
    """
    values = [value for value in differences if value != 0]
    n = len(values)
    if n == 0:
        return (0.0, 1.0, 0)

    ranks, tie_groups = _average_ranks(values)
    positive = sum(ranks[i] for i in range(n) if values[i] > 0)
    negative = sum(ranks[i] for i in range(n) if values[i] < 0)
    statistic = min(positive, negative)

    if n <= EXACT_WILCOXON_MAX_N:
        p_value = _exact_signed_rank_p(ranks, statistic)
    else:
        # Above the exact range, the normal approximation *with* the tie
        # correction. Omitting the correction inflates the variance,
        # which inflates the p-value: the test then refuses to certify
        # improvements it should have found. Conservative is still wrong.
        mean = n * (n + 1) / 4
        variance = (
            n * (n + 1) * (2 * n + 1) - 0.5 * sum(t**3 - t for t in tie_groups)
        ) / 24
        if variance <= 0:
            return (statistic, 1.0, n)
        z = (abs(statistic - mean) - 0.5) / math.sqrt(variance)
        p_value = min(1.0, 2.0 * (1.0 - _normal_cdf(z)))
    return (statistic, p_value, n)


def _average_ranks(values: Sequence[float]) -> Tuple[List[float], List[int]]:
    """Tie-averaged ranks of ``|values|``, plus the size of each tie group.

    Ties share the average of the ranks they span, so a cluster of equal
    magnitudes cannot be ordered arbitrarily into a result. The group
    sizes are what the variance correction needs.
    """
    n = len(values)
    order = sorted(range(n), key=lambda index: abs(values[index]))
    ranks = [0.0] * n
    tie_groups: List[int] = []
    position = 0
    while position < n:
        end = position
        while (
            end + 1 < n
            and abs(values[order[end + 1]]) == abs(values[order[position]])
        ):
            end += 1
        average = (position + end) / 2 + 1
        for index in range(position, end + 1):
            ranks[order[index]] = average
        tie_groups.append(end - position + 1)
        position = end + 1
    return ranks, tie_groups


def _exact_signed_rank_p(ranks: Sequence[float], statistic: float) -> float:
    """Exact two-sided p-value by dynamic programming over rank sums.

    Every sign assignment is equally likely under the null, so the
    p-value is the share of assignments whose smaller rank sum is at
    most the observed one. Enumerating those assignments costs 2**n —
    a 20-task suite spent seconds inside the merge gate and a 21-task
    suite silently fell back to an approximation.

    Counting by convolution costs O(n * total_rank) instead: build the
    distribution of achievable positive-rank sums one rank at a time.
    Ranks are tie-averaged and therefore land on halves, so they are
    doubled to stay on an integer lattice.
    """
    doubled = [int(round(rank * 2)) for rank in ranks]
    total = sum(doubled)
    counts = [0] * (total + 1)
    counts[0] = 1
    for rank in doubled:
        for value in range(total, rank - 1, -1):
            if counts[value - rank]:
                counts[value] += counts[value - rank]
    threshold = int(math.floor(statistic * 2 + 1e-9))
    at_or_below = sum(counts[: threshold + 1])
    assignments = 1 << len(ranks)
    return min(1.0, 2.0 * at_or_below / assignments)


def _normal_cdf(z: float) -> float:
    """Standard normal CDF via the error function."""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def benjamini_hochberg(
    p_values: Sequence[float], alpha: float = DEFAULT_ALPHA
) -> List[bool]:
    """Which hypotheses survive at FDR ``alpha``, in input order.

    Evaluating fifty skills against a threshold and reporting every one
    that clears ``p <= 0.05`` manufactures false winners by
    construction: at fifty independent tests, two or three spurious
    "improvements" is the *expected* outcome under a null where nothing
    changed.

    Benjamini-Hochberg controls the expected proportion of false
    discoveries among the rejections, which is the right error rate for
    a sweep whose purpose is to decide what to look at next. It is less
    conservative than controlling the family-wise error rate, which on a
    large catalog would reject nothing at all.
    """
    n = len(p_values)
    if n == 0:
        return []
    order = sorted(range(n), key=lambda index: p_values[index])
    survivors = [False] * n
    largest_k = 0
    for rank, index in enumerate(order, start=1):
        if p_values[index] <= alpha * rank / n:
            largest_k = rank
    for rank, index in enumerate(order, start=1):
        if rank <= largest_k:
            survivors[index] = True
    return survivors


@dataclass(frozen=True)
class SweepResult:
    """One comparison inside a multi-resource sweep."""

    name: str
    effect: float
    p_value: float
    significant_alone: bool
    significant_adjusted: bool

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "effect": round(self.effect, 4),
            "p_value": round(self.p_value, 6),
            "significant_alone": self.significant_alone,
            "significant_adjusted": self.significant_adjusted,
        }


def summarize_sweep(
    comparisons: Sequence[Tuple[str, "ComparisonStatistics"]],
    alpha: float = DEFAULT_ALPHA,
) -> List[SweepResult]:
    """Apply FDR control across several independent comparisons.

    Both verdicts are reported per comparison. ``significant_alone`` is
    what the comparison would claim in isolation; ``significant_adjusted``
    is what survives once the size of the sweep is accounted for. Showing
    the pair makes the cost of the sweep visible instead of silently
    changing an answer the reader saw earlier.
    """
    if not comparisons:
        return []
    p_values = [stats.p_value for _name, stats in comparisons]
    survivors = benjamini_hochberg(p_values, alpha=alpha)
    return [
        SweepResult(
            name=name,
            effect=stats.effect,
            p_value=stats.p_value,
            significant_alone=stats.significant,
            significant_adjusted=bool(survived and stats.significant),
        )
        for (name, stats), survived in zip(comparisons, survivors, strict=True)
    ]


def summarize_paired_graded(
    baseline_rates: Sequence[float],
    candidate_rates: Sequence[float],
    alpha: float = DEFAULT_ALPHA,
) -> ComparisonStatistics:
    """Paired summary over per-task *scores* rather than pass/fail.

    Binary grading discards most of what a trajectory evaluation
    measures. A task that goes from 2 of 5 assertions to 4 of 5 improved,
    but "did every assertion pass" is false on both sides, so the
    binary test sees a concordant pair and the improvement vanishes.

    Each sequence is one mean score per task, already aggregated across
    that task's samples, so the unit of analysis is the task exactly as
    it is in :func:`summarize_paired`. The test is Wilcoxon signed-rank
    over the per-task differences.
    """
    if len(baseline_rates) != len(candidate_rates):
        raise ValueError("paired outcomes must cover the same tasks")

    task_count = len(baseline_rates)
    differences = [
        candidate - baseline
        for baseline, candidate in zip(baseline_rates, candidate_rates, strict=True)
    ]
    baseline_mean = sum(baseline_rates) / task_count if task_count else 0.0
    candidate_mean = sum(candidate_rates) / task_count if task_count else 0.0
    effect = candidate_mean - baseline_mean

    alpha = validate_alpha(alpha)
    improved = sum(1 for value in differences if value > RATE_EPSILON)
    degraded = sum(1 for value in differences if value < -RATE_EPSILON)
    _statistic, p_value, effective_n = wilcoxon_signed_rank(differences, alpha=alpha)

    needed = minimum_discordant_tasks(alpha)
    sufficient = effective_n >= needed and task_count >= 2
    direction = _direction_of(effect)
    significant = p_value <= alpha and direction != "tie" and sufficient
    ci_informative = task_count >= 2 and (
        max(differences, default=0.0) - min(differences, default=0.0) > RATE_EPSILON
    )

    if task_count == 0:
        note = "no paired tasks were available"
    elif task_count == 1:
        note = (
            "one task: a single task supports no inference about tasks in "
            "general — the effect interval is a point estimate"
        )
    elif effective_n == 0:
        note = "no task changed score; there is nothing to test"
    elif not sufficient:
        note = (
            f"{effective_n} task(s) moved; at least {needed} are needed before "
            f"any result can reach alpha={alpha:g}"
        )
    elif significant:
        note = "difference is unlikely under the no-effect hypothesis"
    else:
        note = "difference is within what sampling noise would produce"

    if ci_informative:
        baseline_ci = _bootstrap_mean_ci(baseline_rates, alpha=alpha)
        candidate_ci = _bootstrap_mean_ci(candidate_rates, alpha=alpha)
        interval_method = "percentile_bootstrap_over_tasks"
    else:
        baseline_ci = (baseline_mean, baseline_mean)
        candidate_ci = (candidate_mean, candidate_mean)
        interval_method = "point_estimate_single_task"

    # The graded summary's own estimand: the rank test decides it, and
    # the mean it reports is the estimate that test is about.
    rank_estimand = Estimand(
        name="rank_effect",
        description="Did per-task scores move consistently in one direction?",
        estimate=effect,
        test="wilcoxon_signed_rank_over_tasks",
        p_value=p_value,
        direction=direction,
        significant=significant,
        sufficient_evidence=sufficient,
        interval=paired_bootstrap_ci(differences, alpha=alpha),
        interval_informative=ci_informative,
    )

    return ComparisonStatistics(
        tasks=task_count,
        samples_per_variant=0,
        baseline_rate=baseline_mean,
        candidate_rate=candidate_mean,
        effect=effect,
        effect_ci=paired_bootstrap_ci(differences, alpha=alpha),
        effect_ci_informative=ci_informative,
        baseline_ci=baseline_ci,
        candidate_ci=candidate_ci,
        interval_method=interval_method,
        discordant_baseline=degraded,
        discordant_candidate=improved,
        p_value=p_value,
        alpha=alpha,
        significant=significant,
        direction=direction,
        sufficient_evidence=sufficient,
        note=note,
        estimands=(rank_estimand,),
        primary_estimand="rank_effect",
        test="wilcoxon_signed_rank_over_tasks",
    )


def summarize_paired(
    baseline_outcomes: Sequence[Sequence[bool]],
    candidate_outcomes: Sequence[Sequence[bool]],
    alpha: float = DEFAULT_ALPHA,
    primary_estimand: str = ESTIMAND_TASK_DIRECTION,
) -> ComparisonStatistics:
    """Summarize paired per-task, per-sample pass/fail outcomes.

    Each element of the outer sequence is one task; each inner sequence
    is that task's samples for one revision, in recording order.

    Samples are aggregated to a per-task pass rate *before* testing, so
    the paired test runs over tasks. A task is discordant when the two
    revisions produced different pass rates on it; the exact test then
    asks how surprising the split of discordant tasks is. Reported pass
    rates are the mean of per-task rates, which weights every task
    equally rather than letting a task with more recorded samples count
    for more.

    ``primary_estimand`` names the question the verdict answers, and the
    reported p-value, significance, and direction all come from that one
    estimand. The default asks which revision won more tasks. The
    alternative, ``mean_task_effect``, asks how far the mean moved — a
    different question that can point the other way when one task
    collapses while many improve slightly. Both are always computed and
    reported; only one decides.
    """
    alpha = validate_alpha(alpha)
    if primary_estimand not in ESTIMANDS:
        raise ValueError(
            f"unknown primary estimand {primary_estimand!r}; known: {list(ESTIMANDS)}"
        )
    rates = task_level_outcomes(baseline_outcomes, candidate_outcomes)
    samples_per_task = tuple(len(task) for task in baseline_outcomes)
    # The floor, not the maximum. A suite where one task has twenty
    # samples and the rest have two supports what two samples support;
    # reporting the maximum let the "auto" rule read its decision path
    # from the single best-recorded task.
    samples_per_variant = min(samples_per_task) if samples_per_task else 0

    task_count = len(rates)
    baseline_task_rates = [base for base, _ in rates]
    candidate_task_rates = [cand for _, cand in rates]
    task_differences = [cand - base for base, cand in rates]

    baseline_only = sum(1 for base, cand in rates if base - cand > RATE_EPSILON)
    candidate_only = sum(1 for base, cand in rates if cand - base > RATE_EPSILON)

    baseline_rate = (
        sum(baseline_task_rates) / task_count if task_count else 0.0
    )
    candidate_rate = (
        sum(candidate_task_rates) / task_count if task_count else 0.0
    )
    effect = candidate_rate - baseline_rate

    estimands = _build_estimands(
        task_differences, baseline_only, candidate_only, alpha, task_count
    )
    primary = next(item for item in estimands if item.name == primary_estimand)
    p_value = primary.p_value
    significant = primary.significant
    sufficient = primary.sufficient_evidence
    direction = primary.direction
    discordant = baseline_only + candidate_only
    needed = minimum_discordant_tasks(alpha)
    # An interval over one task is a point estimate; so is an interval
    # over tasks that all moved by exactly the same amount, because
    # resampling them cannot produce anything else.
    ci_informative = task_count >= 2 and (
        max(task_differences, default=0.0) - min(task_differences, default=0.0)
        > RATE_EPSILON
    )

    if task_count == 0:
        note = "no paired samples were available"
    elif task_count == 1:
        note = (
            "one task: within-task sampling uncertainty is reported, but a "
            "single task supports no inference about tasks in general — the "
            "effect interval is a point estimate, not a confidence interval"
        )
    elif samples_per_variant < 2:
        note = (
            "one sample per task: the comparison reports what happened on "
            "these recordings and supports no inference about repeat runs"
        )
    elif not sufficient:
        note = (
            f"{discordant} discordant task(s); at least {needed} are needed "
            f"before any result can reach alpha={alpha:g} (more samples on "
            f"the same tasks cannot substitute for more tasks)"
        )
    elif significant:
        note = "difference is unlikely under the no-effect hypothesis"
    else:
        note = "difference is within what sampling noise would produce"

    if task_count >= 2:
        baseline_ci = _bootstrap_mean_ci(baseline_task_rates, alpha=alpha)
        candidate_ci = _bootstrap_mean_ci(candidate_task_rates, alpha=alpha)
        interval_method = "percentile_bootstrap_over_tasks"
        if not ci_informative:
            # Every task moved by the same amount, so resampling them
            # cannot produce a different mean. The interval is exact and
            # zero-width, which is not the same thing as precise.
            interval_method = "degenerate_zero_variance_between_tasks"
    else:
        # A single task cannot support a between-task interval. Wilson
        # over that task's own samples is the honest fallback: it
        # describes this task, and the note says it generalizes no
        # further.
        paired_n = samples_per_variant
        baseline_ci = wilson_interval(
            round(baseline_rate * paired_n), paired_n, alpha
        )
        candidate_ci = wilson_interval(
            round(candidate_rate * paired_n), paired_n, alpha
        )
        interval_method = "wilson_score_within_single_task"

    return ComparisonStatistics(
        tasks=task_count,
        samples_per_variant=samples_per_variant,
        baseline_rate=baseline_rate,
        candidate_rate=candidate_rate,
        effect=effect,
        effect_ci=paired_bootstrap_ci(task_differences, alpha=alpha),
        effect_ci_informative=ci_informative,
        baseline_ci=baseline_ci,
        candidate_ci=candidate_ci,
        interval_method=interval_method,
        discordant_baseline=baseline_only,
        discordant_candidate=candidate_only,
        p_value=p_value,
        alpha=alpha,
        significant=significant,
        direction=direction,
        sufficient_evidence=sufficient,
        note=note,
        estimands=estimands,
        primary_estimand=primary_estimand,
        samples_per_task=samples_per_task,
        # The named test is the primary estimand's, so a reader cannot
        # be shown one test's name beside another test's p-value.
        test=primary.test,
    )
