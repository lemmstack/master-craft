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
from typing import Callable, List, Optional

import hashlib

from aiharness.detect import resource_from_text
from aiharness.expectations import run_expectation_checks
from aiharness.judge import CachedJudge

ModelFn = Callable[[str, str], str]  # (instructions, task_input) -> output


def instructions_digest(text: str) -> str:
    """Stable identity for a revision of an instruction file."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TranscriptError(ValueError):
    """A recorded transcript does not match the evaluation it is replayed into."""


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
            {"task_id", "variant", "instructions_sha256", "output"} - set(record)
        )
        if missing:
            raise TranscriptError(
                f"transcript record {index} is missing key(s) {missing}"
            )
        variant = record["variant"]
        if variant not in ("baseline", "candidate"):
            raise TranscriptError(
                f"transcript record {index} has unknown variant {variant!r}"
            )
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
        table[key] = record["output"]

    by_instructions = {
        baseline_instructions: "baseline",
        candidate_instructions: "candidate",
    }

    def model_fn(instructions: str, task_input: str) -> str:
        variant = by_instructions.get(instructions)
        if variant is None:  # pragma: no cover - unreachable via run_behavioral_eval
            raise TranscriptError("replay received unknown instructions")
        try:
            return table[(variant, task_input)]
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


def run_behavioral_eval(
    baseline_instructions: str,
    candidate_instructions: str,
    tasks: List[TaskCase],
    model_fn: ModelFn,
    judge: Optional[CachedJudge] = None,
    rubric: str = "Which output better satisfies the task?",
    provenance: Optional[dict] = None,
    artifacts_path: Optional[str] = None,
) -> dict:
    """Evaluate a change behaviorally over a fixed task set."""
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
    for task in tasks:
        baseline_out = model_fn(baseline_instructions, task.input)
        candidate_out = model_fn(candidate_instructions, task.input)
        baseline_rate = _assertion_pass_rate(baseline_out, task.assertions)
        candidate_rate = _assertion_pass_rate(candidate_out, task.assertions)
        if candidate_rate > baseline_rate:
            winner, decided_by = "candidate", "assertions"
        elif baseline_rate > candidate_rate:
            winner, decided_by = "baseline", "assertions"
        elif judge is not None:
            decision = judge.compare_debiased(baseline_out, candidate_out, rubric)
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
                "baseline_pass_rate": round(baseline_rate, 4),
                "candidate_pass_rate": round(candidate_rate, 4),
                "baseline_output": baseline_out,
                "candidate_output": candidate_out,
            }
        )
    if wins > losses:
        verdict = "candidate"
    elif losses > wins:
        verdict = "baseline"
    else:
        verdict = "tie"
    result = {
        "verdict": verdict,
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
