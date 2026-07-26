"""Optional behavioral evaluation layer.

Runs baseline and candidate instructions against the *same* fixed task
set on a caller-supplied model callable, then judges outcomes in two
stages:

1. **Deterministic assertions first** — each task declares expectation
   checks (same schema as ``.aiharness.json`` specs) applied to the
   model output. Pass-rates decide the task where they differ.
2. **Blinded judge second** — when assertion pass-rates tie and a judge
   is provided, the judge compares outputs with presentation order
   swapped both ways (position-bias guard via CachedJudge).

Results are win/loss/tie per task with an aggregate verdict, full
provenance, and (optionally) an artifacts file for audit. Behavioral
results are reported separately from static validity — they never
modify a scorecard.

The harness core does not depend on this module; it is the seam where
an orchestrator plugs a model in. With a deterministic ``model_fn``
(recorded outputs, cached calls), the whole evaluation is reproducible.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Union

import hashlib

from aiharness.detect import resource_from_text
from aiharness.expectations import run_expectation_checks
from aiharness.judge import CachedJudge
from aiharness.stats import DEFAULT_ALPHA, summarize_paired

# (instructions, task_input) -> one output, or repeated samples of it
ModelFn = Callable[[str, str], Union[str, List[str]]]


def instructions_digest(text: str) -> str:
    """Stable identity for a revision of an instruction file."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TranscriptError(ValueError):
    """A recorded transcript does not match the evaluation it is replayed into."""


def _record_samples(index: int, record: dict) -> List[str]:
    """Outputs recorded for one (variant, task) pair.

    A record may carry a single ``output`` (one draw) or a ``samples``
    array (repeated draws of the same task under the same instructions).
    Repeated draws are what make an inference about behavior possible at
    all: one output per task measures a single realization of a
    stochastic process, and no amount of analysis afterwards can recover
    the variance that was never recorded.
    """
    if "samples" in record:
        samples = record["samples"]
        if (
            not isinstance(samples, list)
            or not samples
            or not all(isinstance(item, str) for item in samples)
        ):
            raise TranscriptError(
                f"transcript record {index} 'samples' must be a non-empty "
                "list of recorded output strings"
            )
        if "output" in record and record["output"] not in samples:
            raise TranscriptError(
                f"transcript record {index} declares both 'output' and "
                "'samples' and they disagree; keep one"
            )
        return list(samples)
    output = record["output"]
    if not isinstance(output, str):
        raise TranscriptError(
            f"transcript record {index} 'output' must be a string"
        )
    return [output]


def replay_model_fn(
    records: List[dict],
    baseline_instructions: str,
    candidate_instructions: str,
    tasks: List["TaskCase"],
) -> ModelFn:
    """Build a model callable that replays recorded outputs.

    The harness itself never calls a model: an orchestrator records real
    outputs once, commits the transcript, and every later run replays it.
    That keeps behavioral evaluation reproducible and runnable in CI
    without network access.

    Each record declares the instruction digest it was produced under, so
    editing an instruction file invalidates its recordings instead of
    silently replaying outputs the new text never produced — the same
    provenance rule the judge cache follows.
    """
    if baseline_instructions == candidate_instructions:
        raise TranscriptError(
            "baseline and candidate instructions are identical; a replayed "
            "comparison cannot attribute an output to either revision"
        )
    digests = {
        instructions_digest(baseline_instructions): "baseline",
        instructions_digest(candidate_instructions): "candidate",
    }
    inputs_by_id = {task.id: task.input for task in tasks}
    table: dict = {}
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise TranscriptError(f"transcript record {index} is not an object")
        missing = sorted(
            {"task_id", "variant", "instructions_sha256"} - set(record)
        )
        if missing:
            raise TranscriptError(
                f"transcript record {index} is missing key(s) {missing}"
            )
        if "output" not in record and "samples" not in record:
            raise TranscriptError(
                f"transcript record {index} declares neither 'output' nor 'samples'"
            )
        variant = record["variant"]
        if variant not in ("baseline", "candidate"):
            raise TranscriptError(
                f"transcript record {index} has unknown variant {variant!r}"
            )
        samples = _record_samples(index, record)
        expected = digests.get(record["instructions_sha256"])
        if expected is None:
            raise TranscriptError(
                f"transcript record {index} ({variant}, task {record['task_id']!r}) "
                "was recorded against instructions that are not being evaluated; "
                "re-record the transcript"
            )
        if expected != variant:
            raise TranscriptError(
                f"transcript record {index} claims variant {variant!r} but its "
                f"digest matches the {expected} instructions"
            )
        task_id = record["task_id"]
        if task_id not in inputs_by_id:
            raise TranscriptError(
                f"transcript record {index} refers to unknown task {task_id!r}"
            )
        key = (variant, inputs_by_id[task_id])
        if key in table:
            raise TranscriptError(
                f"transcript has duplicate records for {variant} task {task_id!r}"
            )
        table[key] = samples

    by_instructions = {
        baseline_instructions: "baseline",
        candidate_instructions: "candidate",
    }

    def model_fn(instructions: str, task_input: str) -> List[str]:
        variant = by_instructions.get(instructions)
        if variant is None:  # pragma: no cover - unreachable via run_behavioral_eval
            raise TranscriptError("replay received unknown instructions")
        try:
            return list(table[(variant, task_input)])
        except KeyError:
            raise TranscriptError(
                f"transcript has no {variant} record for the task with input "
                f"{task_input[:60]!r}"
            ) from None

    return model_fn


@dataclass
class TaskCase:
    id: str
    input: str
    assertions: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> "TaskCase":
        return cls(
            id=data["id"],
            input=data["input"],
            assertions=data.get("assertions", {}),
        )


def _assertion_pass_rate(output: str, assertions: dict) -> float:
    if not assertions:
        return 1.0
    resource = resource_from_text("output.txt", output, type_override="prompt")
    checks = run_expectation_checks(resource, assertions)
    if not checks:
        return 1.0
    return sum(1 for c in checks if c.passed) / len(checks)


def _as_samples(value) -> List[str]:
    """Normalize a model callable's return to a list of outputs."""
    if isinstance(value, str):
        return [value]
    samples = list(value)
    if not samples or not all(isinstance(item, str) for item in samples):
        raise ValueError(
            "a model callable must return an output string or a non-empty "
            "list of output strings"
        )
    return samples


def run_behavioral_eval(
    baseline_instructions: str,
    candidate_instructions: str,
    tasks: List[TaskCase],
    model_fn: ModelFn,
    judge: Optional[CachedJudge] = None,
    rubric: str = "Which output better satisfies the task?",
    provenance: Optional[dict] = None,
    artifacts_path: Optional[str] = None,
    alpha: float = DEFAULT_ALPHA,
    decision_rule: str = "auto",
) -> dict:
    """Evaluate a change behaviorally over a fixed task set.

    ``model_fn`` returns one output, or a list of repeated samples for
    the same task. Repeated samples are what allow the result to
    distinguish a real difference from the variance of the model that
    produced the recordings.

    ``decision_rule`` selects how ``decision`` is reached:

    - ``"significance"`` — only call it improved or degraded when the
      paired difference survives an exact McNemar test at ``alpha``;
    - ``"win-loss"`` — the historical rule: more task wins than losses;
    - ``"auto"`` (default) — significance when at least two samples per
      task were recorded, win/loss otherwise, because a single sample
      per task carries no estimate of noise to test against.

    ``verdict`` always reports the win/loss reading so the raw outcome
    stays visible, and ``statistics`` always reports the evidence.
    """
    if decision_rule not in ("auto", "significance", "win-loss"):
        raise ValueError(
            "decision_rule must be 'auto', 'significance', or 'win-loss'"
        )
    if not tasks:
        raise ValueError("behavioral evaluation requires at least one task")
    if not isinstance(provenance, dict) or not provenance:
        raise ValueError(
            "behavioral provenance is required and must include provider, model, "
            "settings, and evaluation_version"
        )
    required = {"provider", "model", "settings", "evaluation_version"}
    missing = sorted(required - set(provenance))
    if missing:
        raise ValueError(
            f"behavioral provenance is missing required key(s) {missing}"
        )
    for field_name in ("provider", "model", "evaluation_version"):
        if (
            not isinstance(provenance[field_name], str)
            or not provenance[field_name]
        ):
            raise ValueError(
                f"behavioral provenance {field_name!r} must be a non-empty string"
            )
    if not isinstance(provenance["settings"], dict):
        raise ValueError("behavioral provenance 'settings' must be an object")
    try:
        canonical_provenance = json.loads(
            json.dumps(provenance, sort_keys=True, allow_nan=False)
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "behavioral provenance must be JSON-serializable"
        ) from exc
    task_results = []
    wins = losses = ties = 0
    baseline_outcomes: List[List[bool]] = []
    candidate_outcomes: List[List[bool]] = []
    for task in tasks:
        baseline_samples = _as_samples(model_fn(baseline_instructions, task.input))
        candidate_samples = _as_samples(model_fn(candidate_instructions, task.input))
        baseline_rates = [
            _assertion_pass_rate(output, task.assertions)
            for output in baseline_samples
        ]
        candidate_rates = [
            _assertion_pass_rate(output, task.assertions)
            for output in candidate_samples
        ]
        baseline_rate = sum(baseline_rates) / len(baseline_rates)
        candidate_rate = sum(candidate_rates) / len(candidate_rates)
        # A sample "passes" when it satisfies every assertion. That is the
        # binary outcome the paired test needs; the mean rate above is the
        # effect size a reader wants.
        baseline_outcomes.append([rate >= 1.0 for rate in baseline_rates])
        candidate_outcomes.append([rate >= 1.0 for rate in candidate_rates])

        if candidate_rate > baseline_rate:
            winner, decided_by = "candidate", "assertions"
        elif baseline_rate > candidate_rate:
            winner, decided_by = "baseline", "assertions"
        elif judge is not None:
            decision = judge.compare_debiased(
                baseline_samples[0], candidate_samples[0], rubric
            )
            winner, decided_by = decision.winner, "judge"
        else:
            winner, decided_by = "tie", "assertions"
        wins += winner == "candidate"
        losses += winner == "baseline"
        ties += winner == "tie"
        task_results.append(
            {
                "task_id": task.id,
                "winner": winner,
                "decided_by": decided_by,
                "samples": len(baseline_samples),
                "baseline_pass_rate": round(baseline_rate, 4),
                "candidate_pass_rate": round(candidate_rate, 4),
                "baseline_output": baseline_samples[0],
                "candidate_output": candidate_samples[0],
                "baseline_outputs": list(baseline_samples),
                "candidate_outputs": list(candidate_samples),
            }
        )
    if wins > losses:
        verdict = "candidate"
    elif losses > wins:
        verdict = "baseline"
    else:
        verdict = "tie"

    statistics = summarize_paired(
        baseline_outcomes, candidate_outcomes, alpha=alpha
    )
    # ``verdict`` counts task wins; ``decision`` additionally asks whether
    # the difference survives the sampling noise in the recordings. With
    # one sample per task there is no noise estimate to survive, so the
    # win/loss reading stands and the payload says on what basis.
    effective_rule = decision_rule
    if effective_rule == "auto":
        effective_rule = (
            "significance" if statistics.samples_per_variant >= 2 else "win-loss"
        )
    if effective_rule == "significance":
        if statistics.significant and statistics.effect > 0:
            decision = "candidate"
        elif statistics.significant and statistics.effect < 0:
            decision = "baseline"
        else:
            decision = "inconclusive"
    else:
        decision = verdict

    result = {
        "verdict": verdict,
        "decision": decision,
        "decision_rule": effective_rule,
        "statistics": statistics.as_dict(),
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "tasks": task_results,
        "provenance": canonical_provenance,
        "analysis_type": "behavioral",
    }
    if artifacts_path is not None:
        artifact = Path(artifacts_path)
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text(
            json.dumps(
                {
                    "baseline_instructions": baseline_instructions,
                    "candidate_instructions": candidate_instructions,
                    "result": result,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
    return result
