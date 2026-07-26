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
from typing import List, Sequence, Tuple

DEFAULT_ALPHA = 0.05
DEFAULT_BOOTSTRAP_ITERATIONS = 2000

# Two-sided z values for the common confidence levels, so a normal
# quantile function is not needed for the interval below.
_Z = {0.10: 1.6449, 0.05: 1.9600, 0.01: 2.5758}


def z_for(alpha: float) -> float:
    return _Z.get(round(alpha, 4), 1.9600)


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
    return (max(0.0, center - margin), min(1.0, center + margin))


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
    """Two-sided exact McNemar p-value.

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
    for baseline_task, candidate_task in zip(
        baseline_outcomes, candidate_outcomes, strict=True
    ):
        paired = min(len(baseline_task), len(candidate_task))
        if paired == 0:
            continue
        base_hits = sum(1 for value in baseline_task[:paired] if value)
        cand_hits = sum(1 for value in candidate_task[:paired] if value)
        rates.append((base_hits / paired, cand_hits / paired))
    return rates


@dataclass
class ComparisonStatistics:
    """The evidence behind a behavioral verdict."""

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
    effect_ci_informative: bool = True
    interval_method: str = "percentile_bootstrap_over_tasks"

    def as_dict(self) -> dict:
        return {
            "tasks": self.tasks,
            "samples_per_variant": self.samples_per_variant,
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
            "sufficient_evidence": self.sufficient_evidence,
            "test": "mcnemar_exact_paired_over_tasks",
            "unit_of_analysis": "task",
            "interval_method": self.interval_method,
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


def summarize_paired(
    baseline_outcomes: Sequence[Sequence[bool]],
    candidate_outcomes: Sequence[Sequence[bool]],
    alpha: float = DEFAULT_ALPHA,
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
    """
    rates = task_level_outcomes(baseline_outcomes, candidate_outcomes)
    samples_per_variant = 0
    for baseline_task, candidate_task in zip(
        baseline_outcomes, candidate_outcomes, strict=True
    ):
        samples_per_variant = max(
            samples_per_variant, min(len(baseline_task), len(candidate_task))
        )

    task_count = len(rates)
    baseline_task_rates = [base for base, _ in rates]
    candidate_task_rates = [cand for _, cand in rates]
    task_differences = [cand - base for base, cand in rates]

    baseline_only = sum(1 for base, cand in rates if base > cand)
    candidate_only = sum(1 for base, cand in rates if cand > base)

    baseline_rate = (
        sum(baseline_task_rates) / task_count if task_count else 0.0
    )
    candidate_rate = (
        sum(candidate_task_rates) / task_count if task_count else 0.0
    )
    effect = candidate_rate - baseline_rate

    p_value = mcnemar_exact(baseline_only, candidate_only)
    needed = minimum_discordant_tasks(alpha)
    discordant = baseline_only + candidate_only
    # Two independent requirements: enough discordant tasks for the test
    # to be able to reach alpha at all, and more than one task so the
    # interval is a statement about tasks rather than about this task.
    sufficient = discordant >= needed and task_count >= 2
    significant = p_value <= alpha and effect != 0 and sufficient
    ci_informative = task_count >= 2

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

    if ci_informative:
        baseline_ci = _bootstrap_mean_ci(baseline_task_rates, alpha=alpha)
        candidate_ci = _bootstrap_mean_ci(candidate_task_rates, alpha=alpha)
        interval_method = "percentile_bootstrap_over_tasks"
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
        sufficient_evidence=sufficient,
        note=note,
    )
