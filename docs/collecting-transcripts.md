# Collecting transcripts

[Documentation home](README.md) ·
[Behavioral evaluation](behavioral-evaluation.md) ·
[Python integration](python-api.md)

Every other part of the harness is deterministic and network-free, and that is
the property worth protecting: CI replays a committed transcript on any
machine, offline, and gets byte-identical results. `aiharness.runners` is where
that guarantee is deliberately broken — once, under your control, before the
gate runs.

```
aiharness              replay only, no network, no provider dependency
aiharness[runners]     collection, used to produce transcripts
```

Nothing in the core imports `runners`. A test enforces it, because the moment
the replay path depends on the collection path, CI stops being offline.

## Why collection and grading are separate steps

An evaluation that calls a model at gate time cannot be reproduced by the
reviewer reading the pull request. Collect, commit the transcript, then grade
the committed artifact — so the number in the PR is one anyone can recompute.

```mermaid
sequenceDiagram
    participant O as Orchestrator
    participant R as Runner
    participant G as Git
    participant H as aiharness
    O->>R: collect_transcript(baseline, candidate, tasks)
    R-->>O: episodes with tool calls and usage
    O->>G: commit transcript.json
    H->>G: read instructions, tasks, transcript
    H-->>O: verdict, statistics, trace summary
```

## Runners

A runner is anything with `run(instructions, task_input) -> Episode`. No
registration, no base class.

| Runner | For |
|---|---|
| `CallableRunner` | You already have a model client; wrap a function |
| `SubprocessRunner` | A headless agent CLI that prints JSON |
| Your own class | Anything else conforming to the protocol |

```python
from aiharness.behavioral import TaskCase
from aiharness.runners import CallableRunner, collect_transcript, write_transcript
from aiharness.trace import Environment

runner = CallableRunner(lambda instructions, task: my_client(instructions, task))
payload = collect_transcript(
    baseline_instructions=baseline,
    candidate_instructions=candidate,
    tasks=[TaskCase(id="t1", input="…")],
    runner=runner,
    samples_per_task=5,
    environment=Environment.from_dict({
        "model": "your-model-id",
        "tools": ["Bash", "Edit", "Read"],
        "sandbox": "python:3.11-slim@sha256:…",
    }),
)
write_transcript(payload, "transcript.json")
```

`samples_per_task` defaults to 5, not 1. One draw per task records a single
realization of a stochastic process; no analysis afterwards recovers variance
that was never recorded.

### Record the environment

Pass an `Environment`. Its digest is stamped on every record, and a later
replay refuses recordings made under a different tool set, tool schema, model,
or sandbox. Without it, adding a tool looks like a prompt improvement.

### `SubprocessRunner`

Instructions travel in an environment variable rather than argv — instruction
files are large and argv limits truncate silently rather than failing loudly.
The task arrives on stdin; JSON is expected on stdout.

`parse_generic_agent_json` handles the common `{steps, output, usage}` shape
and the usual field spellings (`messages`/`steps`, `tool_uses`/`tool_calls`,
`input`/`arguments`, `is_error`/`error`). Anything stranger gets its own
`parse` callable.

Agent failure is recorded, not raised: a non-zero exit becomes an `error`
episode and a timeout becomes a `timeout` episode. A collection run that
crashed on the first bad task would lose every other task's recording, and
"the agent never terminated" is a result worth having.

## Workspace isolation

Agents that write files need somewhere that is not your working tree.

```python
from aiharness.runners import WorkspaceCopy

with WorkspaceCopy(source="fixtures/project") as workspace:
    episode = runner.run(instructions, task_input)
    changes = workspace.diff()   # created / modified / deleted / symlinks
```

`collect_transcript(..., workspace_source="fixtures/project")` does this for
you and records each task's diff in the transcript.

The copy hands over a path and reports what changed. That diff is the
gradeable outcome for a task whose success is "the file now says X" — feed it
to the `files_written` assertion.

> **This is not a security boundary.** A temporary directory restricts
> nothing: code running against it can read any file the process can read,
> write anywhere on the filesystem, spawn processes, and open sockets. It
> contains *accidents*, not adversaries. Running an agent you do not trust
> needs real process or container isolation with a network policy and
> resource limits, which is yours to supply. The class was called `Sandbox`,
> which named a guarantee it never made; `Sandbox` remains as an alias.

Cleanup is unconditional, including when the body raises. A half-populated
copy left on disk gets picked up by the next run and quietly contaminates it.
Change detection hashes content, so a same-length rewrite inside one
filesystem timestamp tick is still visible; deletions and symlink targets are
reported, because "the agent removed the file it was told to update" is an
outcome a diff over surviving paths cannot see.

## Redaction

Transcripts record tool arguments, tool results, final outputs, and captured
stderr — which is exactly where an agent's credentials show up — and the
workflow for using one is to commit it.

`write_transcript` redacts before writing and scans afterwards. Fields whose
name advertises a secret are dropped, values matching known credential shapes
are masked wherever they appear, and a payload that still holds one after
redaction is **not written at all**. Pass `redact_fields=[...]` for names
specific to your runner.

## Cost accounting

Runners should report their own usage. When one reports tokens but not cost,
`estimate_cost(usage, model, prices)` does the arithmetic against a price
table.

Treat it as arithmetic over a table that goes stale, not as a measurement — a
runner's own reported cost is always preferred. Budgets are then enforced with
the `max_total_tokens`, `max_cost_usd`, and `max_latency_ms` assertions, which
skip rather than pass when usage was never recorded.

## Limits

A transcript describes one model, one tool set, one sandbox, one set of
settings, and one set of tasks. It supports no claim about any other
combination. Re-record when any of them changes — the environment digest will
force the issue rather than letting a stale recording replay silently.
