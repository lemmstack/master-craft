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
from typing import Callable, List, Optional, Sequence, Tuple, Union

import hashlib

from aiharness.graders import episode_pass_rate, validate_assertions
from aiharness.judge import CachedJudge
from aiharness.stats import (
    DEFAULT_ALPHA,
    ESTIMAND_TASK_DIRECTION,
    summarize_paired,
    summarize_paired_graded,
)
from aiharness.trace import (
    Environment,
    Episode,
    TRANSCRIPT_VERSION,
    TraceError,
    episode_from_text,
    episodes_from_record,
)

# (instructions, task_input) -> one output, or repeated draws of it.
# An output is a plain string (single-turn) or an Episode (agent trace).
ModelFn = Callable[[str, str], Union[str, List[str], Episode, List[Episode]]]


def instructions_digest(text: str) -> str:
    """Stable identity for a revision of an instruction file."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical_digest(payload) -> str:
    """SHA-256 over a canonical JSON rendering."""
    return hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    ).hexdigest()


def task_digest(task: "TaskCase") -> str:
    """Identity of one task: what was asked, and what counts as success.

    Binding only the task *id* let a suite rewrite a task's input and
    assertions while continuing to replay recordings produced under the
    old ones — the transcript answered a question that was no longer
    being asked, and nothing in the run said so.
    """
    return _canonical_digest(
        {
            "id": task.id,
            "input": task.input,
            "assertions": task.assertions,
            "family_id": task.family_id,
        }
    )


def suite_digest(
    tasks: Sequence["TaskCase"],
    rubric: str,
    provenance: dict,
    evaluation_version: str = "",
) -> str:
    """Identity of a whole suite, including task order.

    Order is included because a suite is a fixed instrument: reordering
    it changes nothing statistically but does change which recording
    belongs to which task in a positional reader, and a digest that
    ignored order would call two different suites the same.
    """
    return _canonical_digest(
        {
            "tasks": [task_digest(task) for task in tasks],
            "rubric": rubric,
            "provenance": provenance,
            "evaluation_version": evaluation_version,
        }
    )


class TranscriptError(ValueError):
    """A recorded transcript does not match the evaluation it is replayed into."""


def _record_samples(
    index: int, record: dict, version: int = TRANSCRIPT_VERSION
) -> List[Episode]:
    """Episodes recorded for one (variant, task) pair.

    A record may carry a single ``output`` (one draw), a ``samples``
    array (repeated text draws), or an ``episodes`` array (repeated agent
    traces). Repeated draws are what make an inference about behavior
    possible at all: one recording per task measures a single realization
    of a stochastic process, and no amount of analysis afterwards can
    recover the variance that was never recorded.

    Text forms are lifted into single-step episodes, so the rest of the
    pipeline sees one shape regardless of transcript version.
    """
    try:
        return episodes_from_record(record, f"transcript record {index}", version)
    except TraceError as exc:
        raise TranscriptError(str(exc)) from exc


def load_transcript(payload: dict) -> Tuple[List[dict], Environment, int]:
    """Read a transcript payload into records, environment, and version.

    Version 1 has no ``version`` key and no environment block; it is
    accepted as-is so committed suites keep replaying. Version 2 may
    declare an ``environment``, which binds the recordings to the tool
    set, model, and sandbox they were produced under.
    """
    if not isinstance(payload, dict):
        raise TranscriptError("transcript must be a JSON object")
    version = payload.get("version", 1)
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise TranscriptError("transcript 'version' must be a positive integer")
    if version > TRANSCRIPT_VERSION:
        raise TranscriptError(
            f"transcript declares version {version}, but this harness "
            f"understands up to version {TRANSCRIPT_VERSION}"
        )
    records = payload.get("records")
    if not isinstance(records, list) or not records:
        raise TranscriptError("transcript 'records' must be a non-empty array")
    if version >= 2 and "environment" not in payload:
        raise TranscriptError(
            "a version-2 transcript must declare the 'environment' it was "
            "recorded under; without it a replay cannot tell a prompt "
            "improvement from a different model or tool set"
        )
    try:
        environment = Environment.from_dict(
            payload.get("environment"), "transcript environment"
        )
    except TraceError as exc:
        raise TranscriptError(str(exc)) from exc
    declared = payload.get("environment_sha256")
    if declared is not None and declared != environment.digest():
        raise TranscriptError(
            "the transcript's declared environment_sha256 does not match the "
            "environment block it accompanies; one of them was edited"
        )
    return records, environment, version


def replay_model_fn(
    records: List[dict],
    baseline_instructions: str,
    candidate_instructions: str,
    tasks: List["TaskCase"],
    environment: Optional[Environment] = None,
    version: int = 1,
    suite_sha256: str = "",
) -> ModelFn:
    """Build a model callable that replays recorded outputs.

    The harness itself never calls a model: an orchestrator records real
    outputs once, commits the transcript, and every later run replays it.
    That keeps behavioral evaluation reproducible and runnable in CI
    without network access.

    A replay is only evidence about the thing it was recorded against, so
    a version-2 record must declare, and match, all three bindings:

    ``instructions_sha256``  the revision whose behavior it shows
    ``task_sha256``          the question asked and what counted as success
    ``environment_sha256``   the model, tools, and sandbox it ran under

    All three are mandatory rather than checked-when-present. An optional
    binding is one an editor can delete, and deleting it was enough to
    replay recordings under a different model with the harness reporting
    provenance it had not verified.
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
    tasks_by_id = {task.id: task for task in tasks}
    required = {"task_id", "variant", "instructions_sha256"}
    if version >= 2:
        required |= {"task_sha256", "environment_sha256"}
    environment_digest = (environment or Environment()).digest()
    table: dict = {}
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise TranscriptError(f"transcript record {index} is not an object")
        missing = sorted(required - set(record))
        if missing:
            raise TranscriptError(
                f"transcript record {index} is missing key(s) {missing}"
            )
        variant = record["variant"]
        if variant not in ("baseline", "candidate"):
            raise TranscriptError(
                f"transcript record {index} has unknown variant {variant!r}"
            )
        samples = _record_samples(index, record, version)
        task_id = record["task_id"]
        if task_id not in tasks_by_id:
            raise TranscriptError(
                f"transcript record {index} refers to unknown task {task_id!r}"
            )
        task = tasks_by_id[task_id]

        # Instructions are not the only thing that moves an agent's
        # behavior: a tool appearing, a tool schema widening, or the
        # sandbox image changing can move results with the prompt held
        # constant, so the environment is bound too.
        declared_environment = record.get("environment_sha256")
        if declared_environment is not None and declared_environment != environment_digest:
            raise TranscriptError(
                f"transcript record {index} ({variant}, task {task_id!r}) was "
                "recorded under a different execution environment (tools, "
                "model, or sandbox); re-record the transcript"
            )
        # And the task itself: rewriting an input or loosening an
        # assertion changes the question, so recordings made under the
        # old one are answers to something else.
        declared_task = record.get("task_sha256")
        if declared_task is not None and declared_task != task_digest(task):
            raise TranscriptError(
                f"transcript record {index} ({variant}, task {task_id!r}) was "
                "recorded against a different version of that task (its input "
                "or assertions changed); re-record the transcript"
            )
        declared_suite = record.get("suite_sha256")
        if declared_suite is not None and suite_sha256 and declared_suite != suite_sha256:
            raise TranscriptError(
                f"transcript record {index} ({variant}, task {task_id!r}) was "
                "recorded against a different suite (its tasks, order, rubric, "
                "or provenance changed); re-record the transcript"
            )

        expected = digests.get(record["instructions_sha256"])
        if expected is None:
            raise TranscriptError(
                f"transcript record {index} ({variant}, task {task_id!r}) "
                "was recorded against instructions that are not being evaluated; "
                "re-record the transcript"
            )
        if expected != variant:
            raise TranscriptError(
                f"transcript record {index} claims variant {variant!r} but its "
                f"digest matches the {expected} instructions"
            )
        key = (variant, task.input)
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
    """One task in a behavioral suite.

    ``family_id`` groups tasks that are variations on the same
    underlying problem. Eight paraphrases of one scenario are eight
    recordings but one independent observation, and a test that counts
    them as eight reaches significance from clones. Tasks that leave it
    unset are each their own family, which is the right default for a
    suite of genuinely distinct problems.
    """

    id: str
    input: str
    assertions: dict = field(default_factory=dict)
    family_id: str = ""

    @property
    def family(self) -> str:
        """The cluster this task belongs to; itself when unset."""
        return self.family_id or self.id

    @classmethod
    def from_dict(cls, data: dict) -> "TaskCase":
        if not isinstance(data, dict):
            raise ValueError(f"task must be an object, got {type(data).__name__}")
        task_id = data.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("task 'id' must be a non-empty string")
        task_input = data.get("input")
        if not isinstance(task_input, str) or not task_input.strip():
            raise ValueError(f"task {task_id!r}: 'input' must be a non-empty string")
        unknown = sorted(set(data) - {"id", "input", "assertions", "family_id"})
        if unknown:
            raise ValueError(f"task {task_id!r}: unknown key(s) {unknown}")
        family_id = data.get("family_id", "")
        if not isinstance(family_id, str):
            raise ValueError(f"task {task_id!r}: 'family_id' must be a string")
        assertions = data.get("assertions", {})
        # Validate at load time rather than at grade time: an unknown
        # assertion key in a merge gate is a gate that silently passes,
        # and the task suite is the last place it can be caught cheaply.
        validate_assertions(assertions, f"task {task_id!r} assertions")
        return cls(
            id=task_id,
            input=task_input,
            assertions=assertions,
            family_id=family_id,
        )


def load_tasks(raw_tasks: Sequence[dict]) -> List[TaskCase]:
    """Build a task suite, rejecting duplicate identities.

    Two tasks sharing an id make every later lookup ambiguous; two
    sharing an input are the same question asked twice, which inflates
    the independent-unit count unless they are declared as one family.
    """
    tasks = [TaskCase.from_dict(task) for task in raw_tasks]
    seen_ids = set()
    for task in tasks:
        if task.id in seen_ids:
            raise ValueError(
                f"duplicate task id {task.id!r}; ids must be unique within a suite"
            )
        seen_ids.add(task.id)
    by_input: dict = {}
    for task in tasks:
        by_input.setdefault(task.input, []).append(task)
    for _task_input, group in by_input.items():
        if len(group) < 2:
            continue
        families = {task.family for task in group}
        if len(families) > 1:
            names = sorted(task.id for task in group)
            raise ValueError(
                f"tasks {names} share an identical input but are counted as "
                f"{len(families)} independent units; give them a shared "
                "'family_id' if they are variations on one problem"
            )
    return tasks


def _assertion_pass_rate(episode: Episode, assertions: dict) -> float:
    """Fraction of assertions one episode satisfied.

    Delegates to the trace grader, so a task suite may mix text
    assertions with tool, step, and budget assertions in one spec.
    """
    return episode_pass_rate(episode, assertions, resource_name="output.txt")


def as_episodes(value) -> List[Episode]:
    """Normalize a model callable's return to a list of episodes.

    Accepts a bare string, a list of strings, an ``Episode``, or a list
    of episodes. Strings are lifted into single-step episodes, so a
    caller that predates the trace model keeps working unchanged.
    """
    if isinstance(value, (str, Episode)):
        value = [value]
    samples = list(value)
    if not samples:
        raise ValueError(
            "a model callable must return an output string or a non-empty "
            "list of output strings"
        )
    episodes: List[Episode] = []
    for item in samples:
        if isinstance(item, Episode):
            episodes.append(item)
        elif isinstance(item, str):
            episodes.append(episode_from_text(item))
        else:
            raise ValueError(
                "a model callable must return output strings or Episode "
                f"objects, got {type(item).__name__}"
            )
    return episodes


def _variant_trace_summary(episodes: List[Episode]) -> dict:
    """Aggregate the structural side of one variant's episodes.

    Reported separately from pass rates because it explains *how* a
    result was reached: two revisions can tie on assertions while one
    takes three times the steps or leaves a tool erroring.
    """
    counts = [episode.step_count for episode in episodes]
    calls = [len(episode.tool_calls) for episode in episodes]
    tools_used = sorted({name for ep in episodes for name in ep.tool_names})
    summary = {
        "mean_steps": round(sum(counts) / len(counts), 2) if counts else 0.0,
        "mean_tool_calls": round(sum(calls) / len(calls), 2) if calls else 0.0,
        "tools_used": tools_used,
        "clean_episodes": sum(1 for ep in episodes if ep.clean),
        "terminal_states": sorted({ep.terminal for ep in episodes}),
    }
    # Average each metric over the episodes that actually measured it.
    # Dividing a partial sum by the full episode count silently treats
    # unmeasured runs as free ones, which pulls the mean toward zero in
    # proportion to how much telemetry is missing — the reported figure
    # then looks like a cost improvement caused by the change.
    measured_tokens = [
        ep.usage.total_tokens
        for ep in episodes
        if ep.usage.total_tokens is not None
    ]
    measured_cost = [
        ep.usage.cost_usd for ep in episodes if ep.usage.cost_usd is not None
    ]
    if measured_tokens:
        summary["mean_total_tokens"] = round(
            sum(measured_tokens) / len(measured_tokens), 1
        )
        summary["token_measurement_coverage"] = (
            f"{len(measured_tokens)}/{len(episodes)}"
        )
    if measured_cost:
        summary["mean_cost_usd"] = round(sum(measured_cost) / len(measured_cost), 6)
        summary["cost_measurement_coverage"] = f"{len(measured_cost)}/{len(episodes)}"
    return summary


def _trace_summary(
    baseline_samples: List[Episode], candidate_samples: List[Episode]
) -> dict:
    return {
        "baseline": _variant_trace_summary(baseline_samples),
        "candidate": _variant_trace_summary(candidate_samples),
    }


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
    primary_estimand: str = ESTIMAND_TASK_DIRECTION,
) -> dict:
    """Evaluate a change behaviorally over a fixed task set.

    ``model_fn`` returns one output, or a list of repeated samples for
    the same task. Repeated samples are what allow the result to
    distinguish a real difference from the variance of the model that
    produced the recordings.

    ``decision_rule`` selects how ``decision`` is reached:

    - ``"significance"`` — only call it improved or degraded when the
      difference survives the primary estimand's test at ``alpha``;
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
    baseline_scores: List[float] = []
    candidate_scores: List[float] = []
    for task in tasks:
        baseline_samples = as_episodes(model_fn(baseline_instructions, task.input))
        candidate_samples = as_episodes(model_fn(candidate_instructions, task.input))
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
        # Kept alongside the binary outcomes because binarizing throws
        # away partial credit: a task moving from 2 of 5 assertions to 4
        # of 5 is concordant under "did everything pass" and invisible to
        # the exact test.
        baseline_scores.append(baseline_rate)
        candidate_scores.append(candidate_rate)

        if candidate_rate > baseline_rate:
            winner, decided_by = "candidate", "assertions"
        elif baseline_rate > candidate_rate:
            winner, decided_by = "baseline", "assertions"
        elif judge is not None:
            # The judge compares prose, so it sees the final output. Tool
            # use and step counts are the assertions' job — they decided
            # above, and only an exact tie reaches here.
            judged = judge.compare_debiased(
                baseline_samples[0].final_output,
                candidate_samples[0].final_output,
                rubric,
            )
            winner, decided_by = judged.winner, "judge"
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
                "baseline_output": baseline_samples[0].final_output,
                "candidate_output": candidate_samples[0].final_output,
                "baseline_outputs": [
                    episode.final_output for episode in baseline_samples
                ],
                "candidate_outputs": [
                    episode.final_output for episode in candidate_samples
                ],
                "trace": _trace_summary(baseline_samples, candidate_samples),
            }
        )
    if wins > losses:
        verdict = "candidate"
    elif losses > wins:
        verdict = "baseline"
    else:
        verdict = "tie"

    statistics = summarize_paired(
        baseline_outcomes,
        candidate_outcomes,
        alpha=alpha,
        primary_estimand=primary_estimand,
    )
    graded_statistics = summarize_paired_graded(
        baseline_scores, candidate_scores, alpha=alpha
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
        # Direction and significance both come from the primary
        # estimand, so the claim "this is significant" and the claim
        # "it went this way" are about the same quantity. Taking the
        # p-value from a test of task counts and the direction from a
        # mean let a suite where nine of ten tasks improved be reported
        # as a significant degradation.
        if statistics.significant and statistics.direction in ("candidate", "baseline"):
            decision = statistics.direction
        else:
            decision = "inconclusive"
    else:
        decision = verdict

    result = {
        "verdict": verdict,
        "decision": decision,
        "decision_rule": effective_rule,
        "statistics": statistics.as_dict(),
        # Reported alongside, never instead of. The binary test decides
        # the verdict so the gate stays stable; the graded test is the
        # one that sees partial credit, and a disagreement between them
        # is itself informative — it means assertions moved without any
        # task crossing the all-or-nothing line.
        "graded_statistics": graded_statistics.as_dict(),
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
