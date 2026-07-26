# Behavioral evaluation

[Documentation home](README.md) · [CLI reference](cli-reference.md) ·
[Validation and limitations](validation-and-limitations.md)

Static analysis measures properties of instruction text. Behavioral evaluation
compares what a model produced under baseline and candidate instructions on the
same fixed tasks.

The CLI never calls a live model. It validates and replays a recorded
transcript, making the comparison network-free and deterministic in CI.

## Workflow

```mermaid
sequenceDiagram
    participant O as Orchestrator
    participant M as Model
    participant R as Repository
    participant H as aiharness
    O->>M: Run fixed tasks with baseline
    O->>M: Run same tasks with candidate
    O->>R: Commit provenance-bound outputs
    H->>R: Read instructions, tasks, transcript
    H->>H: Replay assertions and paired statistics
    H-->>O: Verdict, decision, evidence
```

Use identical model settings, task inputs, sample counts, and collection
procedure for both variants. Otherwise the instruction revision is not the only
changed variable.

## Traces and transcript versions

A prompt's whole observable behavior is its output, so one string grades it.
An agent's is not: the same final sentence can come from reading the right
reference or from guessing, from one tool call or from nine, from a clean
finish or from a step cap. Version 2 transcripts record that structure.

| Version | Recording form | Shape |
|---:|---|---|
| 1 | `output` (one draw) or `samples` (repeated draws) | strings |
| 2 | `episodes` | steps, tool calls, terminal state, usage |

Version 1 transcripts keep replaying unchanged. A recorded string is lifted
into an episode with one assistant step and no tool calls, so both versions
flow through one grading path and text assertions keep working on agent
traces by running against `final_output`.

```json
{
  "version": 2,
  "environment": {
    "model": "example-model-version",
    "tools": ["Bash", "Edit", "Read"],
    "tool_schema_digest": "…",
    "sandbox": "python:3.11-slim@sha256:…",
    "settings": {"temperature": 0.2}
  },
  "records": [
    {
      "task_id": "release-1.4.0",
      "variant": "candidate",
      "instructions_sha256": "…",
      "environment_sha256": "…",
      "episodes": [
        {
          "steps": [
            {
              "role": "assistant",
              "content": "Reading the rollback path first.",
              "tool_calls": [
                {"name": "Read", "arguments": {"path": "references/rollback.md"}}
              ]
            }
          ],
          "final_output": "Released 1.4.0.",
          "terminal": "complete",
          "usage": {"input_tokens": 1500, "output_tokens": 340, "cost_usd": 0.013}
        }
      ]
    }
  ]
}
```

### Environment provenance

Instructions are not the only thing that moves an agent's behavior. Adding a
tool, widening a tool's schema, or changing the sandbox image can move results
with the prompt byte-identical. A record that declares `environment_sha256`
must match the environment being replayed into, or the replay is refused —
otherwise the comparison would credit the prompt for an environment change.

Records without the field are not blocked, so committed v1 suites keep working.

## Trace assertions

Text assertions apply to `final_output`. These apply to the episode itself and
may be mixed with text assertions in one task.

| Assertion | Answers |
|---|---|
| `tool_called` / `tool_not_called` | Was this tool used at all? |
| `tool_called_with` | Was it called with these arguments? (substring match) |
| `tool_call_order` | Did these calls happen in this order? (subsequence) |
| `max_steps` / `max_tool_calls` | Did it stay inside its budget? |
| `terminal` | Did it finish, or hit a cap or an error? |
| `no_tool_errors` | Did every tool call succeed? |
| `files_written` | Did it write the file it was supposed to? |
| `max_total_tokens` / `max_cost_usd` / `max_latency_ms` | Did it stay affordable? |

Budget assertions are **skipped, and skipped is not passing**. A check reports
`pass`, `fail`, or `skipped`, and a required check that could not be evaluated
fails the gate: the run never demonstrated the property, and a merge gate that
shrugs at missing evidence is not a gate.

Presence is tracked per usage field, so a runner reporting latency and no token
counts leaves a token budget unverified rather than grading it against a
fabricated zero. Skipped checks leave the score denominator too — two of five
assertions evaluated and both passing is 2 of 2, not 2 of 5 — and
`measurement_coverage()` reports what was actually evaluated, since a clean run
and an unmetered one otherwise produce the same rate.

This is the one behavior change here that an existing suite can notice. A
budget that used to report PASS on absent telemetry now fails; declare the
check optional if you mean to accept the absence.

Unknown assertion keys are rejected when the task suite loads. A silently
ignored assertion in a merge gate is a gate that passes everything.

> Choose assertions for what you actually want rewarded. In the agent fixture,
> the candidate halts on a rejected push — recording an errored tool call —
> while the baseline force-pushes past it and records none. Asserting
> `no_tool_errors` there would score the reckless revision higher. Error
> handling is reported in the trace summary instead.

## Task suite

```json
{
  "rubric": "Which output better satisfies the task?",
  "provenance": {
    "provider": "example-provider",
    "model": "example-model-version",
    "settings": {
      "temperature": 0.7,
      "top_p": 1.0
    },
    "evaluation_version": "commit-message-suite-1.0.0"
  },
  "tasks": [
    {
      "id": "bugfix-diff",
      "input": "Staged diff: fixes an off-by-one pagination error.",
      "assertions": {
        "must_contain": ["Scope:"],
        "must_not_contain": ["TODO"],
        "max_tokens": 120
      }
    }
  ]
}
```

| Field | Required | Meaning |
|---|:---:|---|
| `provenance.provider` | ✓ | Model service or recording source |
| `provenance.model` | ✓ | Exact model/version identity |
| `provenance.settings` | ✓ | JSON object containing generation settings |
| `provenance.evaluation_version` | ✓ | Version of the collection and evaluation procedure |
| `rubric` | — | Semantic tie-break rubric for Python judge integrations |
| `tasks` | ✓ | Non-empty array |
| `tasks[].id` | ✓ | Stable task identifier |
| `tasks[].input` | ✓ | Model input supplied under both instruction revisions |
| `tasks[].assertions` | — | Exact checks applied to every recorded output |

Assertions use the same effective checks as project expectations:
`must_contain`, `must_not_contain`, `must_match`, `must_not_match`,
`required_sections`, `max_tokens`, and `min_score`.

Use unique task IDs and unique task inputs. Keep sample counts equal across
variants and tasks; paired statistics use matching sample positions and only
the paired prefix when counts differ.

## Transcript

Each `(variant, task)` pair has one record:

```json
{
  "records": [
    {
      "task_id": "bugfix-diff",
      "variant": "baseline",
      "instructions_sha256": "BASELINE_SHA256",
      "samples": [
        "First recorded output",
        "Second recorded output"
      ]
    },
    {
      "task_id": "bugfix-diff",
      "variant": "candidate",
      "instructions_sha256": "CANDIDATE_SHA256",
      "samples": [
        "First recorded output",
        "Second recorded output"
      ]
    }
  ]
}
```

For a single draw, use `"output": "..."` instead of `samples`. Prefer multiple
samples when making any claim about repeat behavior.

Calculate an instruction digest over the exact UTF-8 bytes:

```bash
python -c 'import hashlib,pathlib; p=pathlib.Path("baseline.md"); text=p.read_text(encoding="utf-8"); print(hashlib.sha256(text.encode("utf-8")).hexdigest())'
```

Transcript validation rejects:

- records missing task, variant, digest, or output data;
- unknown variants or task IDs;
- duplicate records for the same variant/task input;
- output recorded against a different instruction digest;
- a digest assigned to the wrong variant;
- missing baseline or candidate records;
- identical baseline and candidate instruction files;
- non-string or empty sample arrays.

Editing either instruction file invalidates its recordings. Re-record outputs
instead of updating the digest on stale data.

## Run the replay

```bash
aiharness behavioral \
  --baseline baseline.md \
  --candidate candidate.md \
  --tasks tasks.json \
  --transcript transcript.json
```

Useful options:

```bash
aiharness behavioral \
  --baseline baseline.md \
  --candidate candidate.md \
  --tasks tasks.json \
  --transcript transcript.json \
  --alpha 0.05 \
  --require-significance \
  --artifacts audit.json \
  --json
```

The audit artifact contains the full baseline/candidate instructions and all
recorded outputs. Treat it as potentially sensitive and do not publish it
blindly.

## How each task is decided

```mermaid
flowchart TD
    A["Apply all assertions to every sample"] --> B{"Mean pass rates differ?"}
    B -->|Yes| C["Higher assertion pass rate wins task"]
    B -->|No| D{"Cached judge supplied by Python caller?"}
    D -->|No| E["Task ties"]
    D -->|Yes| F["Debiased two-order judge comparison"]
```

An individual sample is a statistical pass only when it satisfies every
assertion. The per-task winner, however, compares the mean fraction of
assertions satisfied across samples. A Python-supplied judge is used only when
those mean rates tie; the CLI replay does not instantiate a judge.

## Verdict and decision

| Field | Meaning |
|---|---|
| `wins`, `losses`, `ties` | Candidate wins, baseline wins, and ties by task |
| `verdict` | Raw task tally: `candidate`, `baseline`, or `tie` |
| `decision_rule` | `win-loss` or `significance` |
| `decision` | Rule-adjusted result: `candidate`, `baseline`, `tie`, or `inconclusive` |
| `direction` | CLI mapping: `improved`, `degraded`, `neutral`, or `inconclusive` |

Default `auto` behavior:

| Samples per variant | Effective decision rule |
|---:|---|
| 1 | `win-loss`; reports only what happened in those recordings |
| 2 or more | `significance`; requires paired evidence beyond sampling noise |

`--require-significance` always selects the significance rule. At least six
discordant **tasks** are needed before any two-sided exact sign-test result can
reach `alpha=0.05`, even when every disagreement favors one side.

The command returns `1` only when the final direction is `degraded`. A tie,
neutral result, or statistically inconclusive result returns `0`.

## Unit of analysis

The task is the unit every statistic here generalizes over. Repeated samples of
one task are correlated draws on the same problem, not independent trials, so
each task is aggregated to a single pass rate *before* the paired test runs.

This matters because the alternative silently inflates evidence. A three-task
suite with five consistent samples each has fifteen sample-level discordant
pairs, which an uncorrected exact test scores at `p=6e-5` — while the strongest
claim three tasks can support is `2 * 0.5**3 = 0.25`.

| Adding | Sharpens | Moves significance threshold |
|---|---|:---:|
| More samples per task | That task's own pass-rate estimate | No |
| More tasks | The estimate of performance on tasks like these | Yes |

Two guards follow from this:

- a suite with fewer than two tasks reports `effect_ci_informative: false`, and
  its effect interval is a point estimate rather than a confidence interval;
- a suite where every task moved by the same amount reports it too: that
  interval is exact and zero-width, which is not the same as precise;
- `sufficient_evidence` requires both enough discordant tasks to reach `alpha`
  and at least two tasks.

**Families, not task ids.** Tasks that are variations on one underlying
problem declare a shared `family_id`, and the harness counts families as the
independent unit. Eight paraphrases of one scenario are eight recordings but
one observation; counting them as eight is how a suite reaches the
six-discordant-task floor entirely on clones. Two tasks with identical inputs
must declare a shared family or the suite is rejected.

## Which question the verdict answers

Two reasonable questions can be asked of the same recordings, and they can
point in opposite directions:

| Estimand | Question | Test |
|---|---|---|
| `task_direction` (default) | On how many tasks did each revision do better? | Exact sign test over task directions |
| `mean_task_effect` | By how far did the mean per-task score move? | Paired sign-flip permutation |

Nine tasks improving by 0.1 while one collapses by 1.0 favours the candidate
9:1 on task count and moves the mean *down*. Both readings are defensible; a
verdict that took its p-value from one and its direction from the other is not.

`--primary-estimand` names the one that decides, and the reported `p_value`,
`effect`, `direction`, and `significant` all come from that one. Both are
always computed and both appear under `estimands`, because when they disagree
that disagreement is the finding — it means a change helped broadly and hurt
badly somewhere specific, which is worth seeing rather than resolving behind
the reader's back.

## Statistical evidence

| Statistic | Purpose |
|---|---|
| Baseline/candidate pass rate | Mean of per-task pass rates, weighting every task equally |
| Effect | Candidate pass rate minus baseline pass rate |
| Exact sign test over task directions | Uses only discordant tasks |
| Paired permutation test | Reference distribution for the *mean*, under arbitrary sign assignment |
| Wilcoxon signed-rank | Graded scores; exact by dynamic programming to 200 tasks, tie-corrected above |
| Percentile bootstrap interval | Resamples tasks to estimate the mean paired effect interval |
| Wilson interval | Within-task sampling uncertainty; used only for a single-task suite |
| Minimum discordant tasks | Explains whether significance was mathematically reachable |

`--alpha` computes the real normal quantile for whatever level you pass, and
values outside `(0, 1)` are rejected rather than silently replaced.

Sample counts must match between revisions. Truncating to the shorter side
discarded recordings that were paid for and made the binary and graded paths
analyze different observations; the reported `samples_per_variant` is the
suite's floor, with `samples_per_task` giving the full picture.

The bootstrap uses 2,000 iterations and a seed derived from the data, so
identical inputs produce byte-identical results across runs and hash seeds.

## Graded scores

Binary grading discards most of what a trajectory evaluation measures. A task
that goes from 2 of 5 assertions to 4 of 5 improved — but "did every assertion
pass" is false on both sides, so the exact test sees a concordant pair and the
improvement disappears.

Every run therefore reports `graded_statistics` alongside `statistics`:

| Payload | Test | Sees |
|---|---|---|
| `statistics` | Exact sign test over task directions | Whether each task passed *everything* |
| `graded_statistics` | Wilcoxon signed-rank over tasks | How far each task's score moved |

The binary test decides the verdict, so the gate stays stable. The graded test
is reported as additional evidence, and **a disagreement between them is
itself informative**: it means assertion scores moved without any task crossing
the all-or-nothing line. The CLI prints the graded line only in that case.

Both use the task as their unit of analysis, and both need six moved tasks
before any result can reach `alpha=0.05`.

## Sweeps over many resources

> **Python-only.** `summarize_sweep` has no CLI surface: a sweep spans several
> comparisons, and the command line evaluates one at a time. An orchestrator
> that runs many calls it directly. It is listed here as a library capability,
> not a shipped command.

Evaluating fifty skills and reporting every one that clears `p <= 0.05`
manufactures false winners by construction: at fifty tests, two or three
spurious "improvements" is the *expected* outcome under a null where nothing
changed.

`summarize_sweep(comparisons)` applies Benjamini-Hochberg FDR control across a
set of comparisons and reports both verdicts per resource:

| Field | Meaning |
|---|---|
| `significant_alone` | What the comparison would claim in isolation |
| `significant_adjusted` | What survives once the size of the sweep is counted |

Both are reported so the cost of the sweep is visible, rather than silently
changing an answer the reader already saw. FDR is the right error rate here —
controlling the family-wise error rate on a large catalog would reject nothing
at all. A comparison that was not significant alone never becomes significant
after adjustment.

The task is the unit the bootstrap generalizes over. Repeated samples reduce
within-task uncertainty but do not replace task diversity.

## Python live-collection seam

`run_behavioral_eval()` accepts a caller-supplied function:

```python
from aiharness.behavioral import TaskCase, run_behavioral_eval


def model_fn(instructions: str, task_input: str) -> list[str]:
    # The caller owns live model invocation, retries, and recording.
    return invoke_repeatedly(instructions, task_input, samples=5)


result = run_behavioral_eval(
    baseline_instructions=baseline,
    candidate_instructions=candidate,
    tasks=[TaskCase(id="case-1", input="...", assertions={"max_tokens": 200})],
    model_fn=model_fn,
    provenance={
        "provider": "example-provider",
        "model": "exact-model-version",
        "settings": {"temperature": 0.7},
        "evaluation_version": "suite-1.0.0"
    }
)
```

An optional `CachedJudge` can break assertion ties. It records provider, model,
settings, and judge implementation version in its cache key and compares both
presentation orders; disagreement becomes a tie.

## Interpretation limits

A replay establishes what the recorded model outputs did on the committed tasks
under the declared settings. It does not establish:

- behavior on a different model, provider version, temperature, or task set;
- reproducibility of the original provider call;
- semantic truth of judge rationales;
- absence of task-selection bias;
- correlation with real-world downstream success outside the suite.

The confidence interval quantifies sampling variation inside the transcript,
not external validity.

## What is reachable from where

The harness ships three surfaces, and not every capability is on all of them.
Anything listed as Python-only is a library seam an orchestrator calls, not a
command — saying so is more useful than implying a `--flag` exists.

| Capability | CLI | Python |
|---|:---:|:---:|
| Replay a transcript and gate on it | `aiharness behavioral` | `run_behavioral_eval` |
| Choose the deciding estimand | `--primary-estimand` | `primary_estimand=` |
| Report which references the agent opened | `--references` | `reference_usage` |
| Skill selection risk and floors | `aiharness trigger` | `analyze_catalog`, `trigger_gate` |
| Query sample-size planning | in the `trigger` payload | `minimum_queries_for` |
| Collect a transcript from a live model | — | `collect_transcript` |
| Workspace isolation for side-effecting tasks | — | `WorkspaceCopy` |
| Cost estimation from token counts | — | `estimate_cost` |
| FDR control across many comparisons | — | `summarize_sweep` |

Collection is deliberately absent from the CLI. An evaluation that calls a
model at gate time produces results the reviewer reading the pull request
cannot reproduce, so the harness records once, commits the transcript, and
replays it everywhere else.
