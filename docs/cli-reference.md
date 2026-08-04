# CLI reference

[Documentation home](README.md) · [Getting started](getting-started.md) ·
[Configuration](configuration.md)

```text
aiharness [--version] COMMAND [OPTIONS]
```

## Command overview

| Command | Scope | Primary result |
|---|---|---|
| `analyze` | One current resource | Provider findings, scorecard, expectations, policy |
| `compare` | Baseline and candidate resource | Prose-signal movement, change evidence, candidate verdict, introduced/resolved failures |
| `check` | One current resource | Exact configured expectations only |
| `prove` | One current resource, repeated | Determinism digest |
| `graph` | Repository | Reference graph, scripts, context footprint |
| `behavioral` | Fixed tasks and recorded outputs | Paired behavioral result and uncertainty |
| `trigger` | Repository skill catalog | Selection risk, coverage statement, and precision/recall over recorded selections |
| `discriminate` | Labelled pair corpus | Per-layer separation, honest coverage, silent-failure count |
| `ci` | Git-changed resources | Merge-base-aware per-resource gates |
| `rules` | Installed harness | Rule and namespace catalog |

## Exit statuses

| Status | Meaning |
|---:|---|
| `0` | Command passed or produced an advisory/inconclusive result |
| `1` | Analysis, determinism, graph, behavioral-loss, or selected policy gate failed |
| `2` | Invocation, configuration, file, encoding, Git, or transcript usage error |

Warnings alone do not return `1`. `behavioral` returns `1` when the candidate
loses; an inconclusive significance decision returns `0`.

## Shared single-resource options

`analyze`, `compare`, and `check` use these options:

| Option | Meaning |
|---|---|
| `--type {agent,skill,prompt,reference,config}` | Override resource type |
| `--config PATH` | Read an alternate `.aiharness.json` |
| `--resource-name PATH` | Alternate config lookup/report path; also aligns comparison context |
| `--json` | Print a versioned JSON document instead of the human report |
| `--sarif PATH` | Write SARIF 2.1.0 |
| `--code-quality PATH` | Write GitLab Code Quality JSON |
| `--junit PATH` | Write JUnit XML |

For `analyze` and `check`, `--resource-name` affects expectation lookup and the
report label. If the physical path would imply the wrong type, also use
`--type`. `compare` uses the logical name for both revisions.

## `analyze`

Analyze one resource in its current state.

```bash
aiharness analyze PATH [OPTIONS]
```

Examples:

```bash
aiharness analyze .claude/agents/reviewer.md
aiharness analyze /tmp/candidate.md \
  --resource-name agents/reviewer.md \
  --type agent \
  --json
```

The command applies provider and script validation, static safety analysis,
heuristic metrics, matching expectations, and the effective policy. It returns
`1` when the shared gate fails.

| Option | Effect |
|---|---|
| `--summary` | Print the per-dimension summary instead of the full report |
| `--policy NAME` | Override the configured profile (`default`, `strict`, `advisory`) |
| `--bundle PATH` | Write a portable result bundle, re-checkable with `aiharness verify` |

`--policy` matters more than it looks. The selected profile's
`on_inconclusive` is what turns an unassessed semantic layer into a
refusal, so `--policy strict` is what makes `analyze` block a resource
whose instructions nothing has read.

## `compare`

Compare a candidate file with exactly one baseline source.

```bash
aiharness compare CANDIDATE --baseline BASELINE [OPTIONS]
aiharness compare CANDIDATE --git-base REF [--repo DIR] [OPTIONS]
```

| Option | Default | Meaning |
|---|---|---|
| `--baseline PATH` | — | Read baseline from another file |
| `--git-base REF` | — | Read the candidate's repository-relative path at a Git ref |
| `--repo DIR` | `.` | Repository root for `--git-base` |
| `--fail-on {degraded,mixed,never}` | Effective policy | Override comparison exit gate |

One of `--baseline` or `--git-base` is required. This single-file command reads
the named Git ref directly; `ci` is the command that resolves a merge base for
branch-wide attribution.

The JSON kind is `change`. It includes baseline/candidate scorecards,
`direction`, `verdict`, `gate`, metric deltas, introduced and resolved critical
or authoritative errors, checks, policy, findings, and a deterministic Markdown
report.

## `check`

Run only the expectation spec matching a resource.

```bash
aiharness check PATH [OPTIONS]
```

When no spec matches, the command returns `0` and reports `declared: false` in
JSON. Provider validation, general score policy, and repository analysis are
not part of this command.

## `prove`

Hash repeated full static analyses of one resource.

```bash
aiharness prove PATH [--runs N] [--type TYPE] [--json]
```

`--runs` defaults to `5`. The command returns `1` if more than one digest is
observed. Configuration, expectations, and interchange report artifacts are not
part of the determinism proof, and `prove` does not accept `--sarif`,
`--code-quality`, or `--junit` — a proof has no findings or verdict to render
in those formats, so the flags are rejected rather than silently ignored.

## `graph`

Analyze full-tree references, scripts, duplication, and context footprints.

```bash
aiharness graph \
  [--repo DIR] \
  [--config PATH] \
  [--max-depth N] \
  [--base REF] \
  [--json]
```

| Option | Default | Meaning |
|---|---|---|
| `--repo DIR` | `.` | Repository root |
| `--config PATH` | `REPO/.aiharness.json` | Discovery configuration |
| `--max-depth N` | `3` | Recommended maximum reference-chain depth |
| `--base REF` | None | Compare the baseline and candidate repository graphs |

Without `--base`, any repository error returns `1`. With `--base`, only
introduced errors return `1`; inherited errors remain in the nested baseline
and candidate reports.

See [Repository analysis](repository-analysis.md) for findings and thresholds.

## `behavioral`

Replay recorded outputs for baseline and candidate instructions.

```bash
aiharness behavioral \
  --baseline BASELINE.md \
  --candidate CANDIDATE.md \
  --tasks TASKS.json \
  --transcript TRANSCRIPT.json \
  [--artifacts AUDIT.json] \
  [--alpha FLOAT] \
  [--require-significance] \
  [--json]
```

| Option | Default | Meaning |
|---|---|---|
| `--baseline` | Required | Baseline instruction text |
| `--candidate` | Required | Candidate instruction text |
| `--tasks` | Required | Tasks, assertions, provenance, and optional rubric |
| `--transcript` | Required | Provenance-bound recorded outputs |
| `--artifacts PATH` | None | Write instructions plus full result for audit |
| `--alpha FLOAT` | `0.05` | Significance level |
| `--require-significance` | False | Require paired statistical significance even for one-sample suites |
| `--sarif PATH` | None | SARIF 2.1.0 report |
| `--code-quality PATH` | None | GitLab Code Quality report |
| `--junit PATH` | None | JUnit XML, one test case per task plus a suite row |

The CLI never calls a model. Version 1 and version 2 (agent trace)
transcripts are both accepted. See
[Behavioral evaluation](behavioral-evaluation.md) for transcript shape,
trace assertions, and decision semantics, and
[Collecting transcripts](collecting-transcripts.md) for producing one.

## `trigger`

Analyze skill selection risk, and score recorded selections when supplied.

```bash
aiharness trigger --repo . \
  [--cases CASES.json --selections SELECTIONS.json] \
  [--min-f1 FLOAT] \
  [--collision-threshold FLOAT] \
  [--json] [--sarif PATH] [--code-quality PATH] [--junit PATH]
```

| Option | Default | Meaning |
|---|---|---|
| `--repo` | `.` | Repository root to discover the skill catalog in |
| `--cases` | None | Labelled queries; requires `--selections` |
| `--selections` | None | Recorded selections; requires `--cases` |
| `--min-f1 FLOAT` | None | Fail when scored F1 falls below this floor |
| `--collision-threshold FLOAT` | `0.6` | Description overlap treated as competing |

The catalog analysis needs no model and always runs. Scoring is optional
and needs both `--cases` and `--selections`. See
[Skill triggering](skill-triggering.md).

## `ci`

Evaluate every configured AI resource changed relative to a Git base.

```bash
aiharness ci \
  [--base REF] \
  [--repo DIR] \
  [--config PATH] \
  [--fail-on MODE] \
  [--no-merge-base] \
  [--json] \
  [REPORT OPTIONS]
```

| Option | Default | Meaning |
|---|---|---|
| `--base REF` | `origin/main` | Base branch/ref |
| `--repo DIR` | `.` | Repository root |
| `--config PATH` | `REPO/.aiharness.json` | Discovery, specs, and policies |
| `--fail-on {degraded,mixed,never}` | Per-path policy | Override the verdict exit gate |
| `--no-merge-base` | False | Compare directly to the base ref instead of the branch point |

Normal mode resolves the merge base of `REF` and `HEAD`, computes the changed
file set from that branch point, and reads baseline content from the same
revision. If history is too shallow, the command warns and falls back to the
ref. `--no-merge-base` deliberately selects that less-safe attribution.

On GitHub Actions, human mode emits error annotations and appends a step
summary. JSON mode suppresses annotations.

## `rules`

Print the rule catalog consumed by reports and suppressions.

```bash
aiharness rules [--json]
```

The human view lists ID, analysis type, default severity, suppressibility, and
description. JSON also includes generative namespaces used by provider rules.

## Machine-output support

All commands support versioned JSON.

| Command | JSON kind | SARIF | Code Quality | JUnit | Other artifact |
|---|---|:---:|:---:|:---:|---|
| `analyze` | `analysis` | ✓ | ✓ | ✓ | — |
| `compare` | `change` | ✓ | ✓ | ✓ | — |
| `check` | `expectations` | ✓ | ✓ | ✓ | — |
| `prove` | `determinism` | — | — | — | — |
| `graph` | `graph` | — | — | — | — |
| `behavioral` | `behavioral` | ✓ | ✓ | ✓ | `--artifacts` audit JSON |
| `trigger` | `triggering` | ✓ | ✓ | ✓ | — |
| `ci` | `ci` | ✓ | ✓ | ✓ | GitHub summary/annotations |
| `rules` | `rules` | — | — | — | — |

`prove` rejects `--sarif`/`--code-quality`/`--junit` outright rather than
accepting and discarding them.

## JSON envelope

```json
{
  "schema_version": "1.0.0",
  "schema": "https://aiharness.dev/schema/v1",
  "kind": "analysis"
}
```

Command payload fields remain at the top level. A minor or patch schema release
may add fields; consumers must ignore unknown keys. A major release may remove,
rename, or change fields. Use `aiharness.schema.check_compatible()` rather than
parsing the major version in every integration.

## `discriminate`

Measures what each analysis layer can decide, over a corpus whose pairs are
labelled from something other than the score under test. See the
[evidence model](evidence-model.md) for what the result means and
[the committed report](discrimination-report.md) for the current numbers.

```bash
aiharness discriminate
aiharness discriminate --corpus benchmarks/adversarial/manifest.json --json
aiharness discriminate --markdown docs/discrimination-report.md
```

| Option | Effect |
|---|---|
| `--corpus PATH` | Labelled pair manifest (default: the shipped adversarial corpus) |
| `--markdown PATH` | Write the rendered report to `PATH` |
| `--neutral-band FLOAT` | Score movement treated as no change (default `1.0`) |
| `--min-pairs INT` | Pairs a family needs before its rate is reported (default `5`) |
| `--max-silently-wrong INT` | How many pairs may be ranked wrongly with nothing said (default `0`) |
| `--min-honest-coverage FLOAT` | Floor for `(correct + declared) / pairs` (default `1.0`) |

The gate is on silent failures rather than on accuracy. A layer that cannot
rank a change is a documented limitation; a layer that cannot rank a change and
reports `neutral` is a gate that passes work nobody assessed. Tuning the
metrics until they rank this corpus would fit them to the fixtures rather than
fix anything, which is why accuracy has no floor.

Exit `0` when the gate passes, `1` when it fails, `2` when the corpus is
malformed.
