# master-craft / aiharness

`aiharness` is a deterministic test harness for AI-facing repository resources:
prompts, agents, skills, rules, commands, hooks, MCP configuration, and reference
documents. It validates provider formats, analyzes repository structure, scores
review heuristics, enforces project policy, measures whether the right skill
loads, and replays recorded behavioral and agent-trace evaluations without
calling a model during CI.

> **Canonical product contract:** [`PROJECT_GOALS.md`](PROJECT_GOALS.md). All plans, reviews, implementation work, and release claims should be evaluated against it until its definition of done is proven.

> `aiharness` provides structured evidence for review and policy gates. Its
> lexical score is not proof that an instruction is semantically correct or
> that every model will follow it — measured at 0 of 6 on semantic inversions
> in the [discrimination report](docs/discrimination-report.md).
>
> A change no layer could assess reports `quality_direction: inconclusive` and
> records a gap. The default policy reports it and exits 0; `strict` blocks.
> On the 16 constructed pairs in the adversarial corpus, strict refused every
> one — a corpus-bounded result, not a general guarantee.

## What it does

```mermaid
flowchart TD
    A["AI resource or changed files"] --> B["Provider schema validation"]
    A --> C["Repository and script validation"]
    A --> D["14 deterministic lint metrics"]
    B --> E["Policy and exact expectations"]
    C --> E
    D --> E
    A --> T["Skill description collision analysis"]
    E --> F["Human report and versioned JSON"]
    E --> G["SARIF, Code Quality, and JUnit"]
    T --> G
    H["Recorded outputs or agent traces"] --> I["Paired replay and statistics"]
    I --> G
```

| Layer | Answers | Examples |
|---|---|---|
| Provider schema | Is this file valid for the tool that consumes it? | Claude Code frontmatter, Cursor activation, MCP transports |
| Repository | Are references and executable helpers structurally sound? | Missing links, cycles, escaping paths, script syntax |
| Heuristic lint | What deserves human review? | Ambiguity, hedging, filler, duplication, long sentences |
| Policy | May this revision pass the project gate? | Score floor, validity, named profiles, exact assertions |
| Triggering | Does the right skill load, and only the right one? | Description collisions, selection precision/recall, confusion pairs |
| Change evidence | What does the movement rest on, and what changed that no layer here can rank? | Operative churn, direction basis, unassessed-change |
| Behavioral | Did recorded model behavior change on fixed tasks? | Paired pass rates, effect size, confidence interval, McNemar test |
| Agent trace | Did the agent *do* the right thing, not just say it? | Tool calls and order, step budgets, terminal state, tokens and cost |

The layers remain separate in output. An authoritative schema error is not
averaged into a prose score, and a behavioral result never modifies a static
scorecard.

Every statistic treats the **task** as its unit of analysis. Repeated samples of
one task are correlated draws on the same problem, so they sharpen that task's
estimate but never enter the test's degrees of freedom — which means at least
six discordant tasks before any comparison can reach `alpha=0.05`. See
[unit of analysis](docs/behavioral-evaluation.md#unit-of-analysis).

## Quick start

Requirements: Python 3.10 or newer, Git, and access to this repository.

```bash
git clone https://github.com/lemmstack/master-craft.git
cd master-craft
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .

aiharness analyze examples/agents/code-reviewer.md --summary
```

That first run prints the gate plus every quality dimension, including the
dimensions the current implementation cannot assess. Exit status `0` means the
selected gate did not fail; it is not a universal semantic-quality certificate.

Follow [Getting started](docs/getting-started.md) for installation and the first
project configuration. Use [How to use aiharness](docs/how-to-use.md) for the
normal analyze, compare, repository, behavioral, reporting, and CI workflows.

## Documentation

| Page | Use it to |
|---|---|
| [Documentation map](docs/README.md) | Choose the shortest path through the guides |
| [Getting started](docs/getting-started.md) | Install, configure, analyze, compare, and gate a first resource |
| [How to use](docs/how-to-use.md) | Follow the normal analyze, compare, repository, behavioral, and CI workflows |
| [Analysis model](docs/analysis-model.md) | Understand layers, scores, validity, direction, verdicts, and suppressions |
| [Evidence model](docs/evidence-model.md) | See which layer can decide what, and which questions none of them answer |
| [Discrimination report](docs/discrimination-report.md) | Read the measured separation for each layer |
| [Configuration](docs/configuration.md) | Define discovery globs, policies, and exact expectations |
| [CLI reference](docs/cli-reference.md) | Find every command, option group, output kind, and exit behavior |
| [Provider support](docs/providers.md) | See which formats are schema-validated and how adapters are selected |
| [Repository analysis](docs/repository-analysis.md) | Validate reference graphs, progressive disclosure, scripts, and hooks |
| [Skill triggering](docs/skill-triggering.md) | Measure whether the right skill loads, and only the right one |
| [Behavioral evaluation](docs/behavioral-evaluation.md) | Create task suites and replay provenance-bound transcripts |
| [Collecting transcripts](docs/collecting-transcripts.md) | Record agent runs with a runner and sandbox, then commit them for replay |
| [CI and reports](docs/ci-and-reports.md) | Integrate GitHub Actions, GitLab CI, SARIF, Code Quality, and JUnit |
| [Python integration](docs/python-api.md) | Embed the harness in an orchestrator or add a provider adapter |
| [Acceptance status](docs/acceptance-status.md) | See which canonical acceptance scenarios are proven today |
| [Validation and limitations](docs/validation-and-limitations.md) | Interpret the evidence suite and avoid claims it does not support |
| [Troubleshooting](docs/troubleshooting.md) | Diagnose common configuration, history, encoding, and transcript failures |
| [Benchmark corpus](benchmarks/README.md) | Maintain mutation and false-positive regression fixtures |

## Supported formats

Adapters pin dated schema snapshots so machine output says which contract was
applied.

| Adapter | Resource families |
|---|---|
| `agents-md` | `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `CONVENTIONS.md`, legacy single-file rules |
| `agent-skills` | Provider-neutral `SKILL.md` |
| `claude-code` | `.claude/` skills, agents, commands, rules, settings, and hooks |
| `cursor` | Cursor `.mdc` project rules |
| `github-copilot` | Repository instructions, path instructions, and prompt files |
| `mcp` | `.mcp.json` and `mcp.json` server configuration |

Windsurf rule trees and `.gemini/` Markdown are discovered and linted
generically, but their provider-specific schemas are not pinned. See the
[provider matrix](docs/providers.md) for paths, validation depth, and extension
points.

## Trust boundaries

- Static analysis is deterministic and does not require network access.
- The prose score cannot read meaning. An instruction and its exact opposite
  score alike; changes it cannot rank raise `evidence.unassessed-change`
  instead of passing quietly.
- External links are not fetched.
- Token counts use the named `chars_div_4_approximation`, not a model tokenizer.
- The heuristic layer is lexical and is the weakest evidence layer.
- Behavioral CLI runs replay committed outputs; it never invokes a live model.
- Correct change attribution requires Git history containing the merge base.
- Coverage is bounded by the adapters installed in the current environment.

The [validation and limitations guide](docs/validation-and-limitations.md)
defines which claims each evidence layer can and cannot support.

## Development

```bash
python -m pip install -c constraints.txt -e ".[dev]"
ruff check aiharness tests
python -m pytest
python -m pip install -c constraints.txt build
python -m build --wheel
```

The test configuration enforces at least 90% branch coverage. CI tests Python
3.10, 3.11, and 3.12, built-wheel installation, deterministic output, mutation
regressions, hard negatives, adversarial falsification pairs, layer
discrimination, change attribution, provider adapters, and report exporters.
