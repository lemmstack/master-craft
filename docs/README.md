# aiharness documentation

[Project README](../README.md)

The guides are split by task so a user does not need to load the implementation
manual for a routine command.

## Choose a path

| You want to… | Start here | Then read |
|---|---|---|
| Install and run the first analysis | [Getting started](getting-started.md) | [How to use](how-to-use.md) |
| Evaluate one prompt, agent, or skill | [How to use](how-to-use.md) | [Analysis model](analysis-model.md) |
| Gate changed resources in a pull request | [CI and reports](ci-and-reports.md) | [Configuration](configuration.md) |
| Tune score floors or exact requirements | [Configuration](configuration.md) | [CLI reference](cli-reference.md) |
| Validate references and progressive disclosure | [Repository analysis](repository-analysis.md) | [Analysis model](analysis-model.md) |
| Check that the right skill actually loads | [Skill triggering](skill-triggering.md) | [Behavioral evaluation](behavioral-evaluation.md) |
| Record agent runs to replay later | [Collecting transcripts](collecting-transcripts.md) | [Behavioral evaluation](behavioral-evaluation.md) |
| Compare recorded model behavior | [Behavioral evaluation](behavioral-evaluation.md) | [Validation and limitations](validation-and-limitations.md) |
| Call the harness from an agent system | [Python integration](python-api.md) | [Provider support](providers.md) |
| Add support for another AI tool | [Provider support](providers.md) | [Python integration](python-api.md) |
| Interpret a surprising failure | [Troubleshooting](troubleshooting.md) | [CLI reference](cli-reference.md) |
| Extend the evidence corpus | [Validation and limitations](validation-and-limitations.md) | [Benchmark corpus](../benchmarks/README.md) |
| Know which layer can decide what | [Evidence model](evidence-model.md) | [Discrimination report](discrimination-report.md) |

## Mental model

```mermaid
flowchart LR
    A["Resource text"] --> B["Authoritative facts"]
    A --> C["Heuristic signals"]
    B --> D["Policy gate"]
    C --> D
    E["Project expectations"] --> D
    D --> F["Decision and artifacts"]
```

Four distinctions prevent most misinterpretations:

| Distinction | Why it matters |
|---|---|
| Authoritative finding vs. heuristic metric | A malformed schema can fail validity; a lexical signal normally requests review |
| Change direction vs. policy verdict | A revision can move the prose score upward and still fail its absolute floor |
| Prose-signal movement vs. the resource getting better | The metrics are lexical; an instruction and its opposite score alike, so `evidence` reports what the movement rests on |
| Static analysis vs. behavioral replay | Readability evidence and recorded task performance answer different questions |

## Reference pages

| Area | Page |
|---|---|
| Installation and first run | [Getting started](getting-started.md) |
| Day-to-day workflows | [How to use](how-to-use.md) |
| Analysis semantics | [Analysis model](analysis-model.md) |
| Project configuration | [Configuration](configuration.md) |
| Command-line interface | [CLI reference](cli-reference.md) |
| Provider adapters | [Provider support](providers.md) |
| Full-tree validation | [Repository analysis](repository-analysis.md) |
| Recorded task evaluation | [Behavioral evaluation](behavioral-evaluation.md) |
| Automation and artifacts | [CI and reports](ci-and-reports.md) |
| Embedding and extension | [Python integration](python-api.md) |
| Layer boundaries and what none of them decide | [Evidence model](evidence-model.md) |
| Measured separation per layer | [Discrimination report](discrimination-report.md) |
| Canonical proof status | [Acceptance status](acceptance-status.md) |
| Evidence boundaries | [Validation and limitations](validation-and-limitations.md) |
| Failure diagnosis | [Troubleshooting](troubleshooting.md) |
