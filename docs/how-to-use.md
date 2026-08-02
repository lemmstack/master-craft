# How to use aiharness

[Documentation home](README.md) · [Getting started](getting-started.md) ·
[CLI reference](cli-reference.md)

Run these commands from the root of the repository containing the AI resources
you want to evaluate. Complete [Getting started](getting-started.md) first if
`aiharness --version` does not work.

## 1. Analyze the current version of one resource

Start with the short decision view:

```bash
aiharness analyze skills/example/SKILL.md --summary
```

Use the full human report when investigating findings:

```bash
aiharness analyze skills/example/SKILL.md
```

Use JSON for automation:

```bash
aiharness analyze skills/example/SKILL.md --json > analysis.json
```

If the file is stored in an unusual directory, override detection explicitly:

```bash
aiharness analyze path/to/file.md \
  --type skill \
  --resource-name skills/example/SKILL.md \
  --summary
```

`--resource-name` is the logical repository path used for configuration
matching and the report label. With `analyze` or `check`, also pass `--type` if
the physical path would otherwise be detected incorrectly; `compare` uses the
logical path for both revisions.

## 2. Declare exact project requirements

Add `.aiharness.json` at the repository root. This example applies the built-in
strict policy to skills and requires three properties the tool can verify
deterministically:

```json
{
  "resources": {
    "skills/**/SKILL.md": {
      "required_sections": ["Steps"],
      "must_not_contain": ["TODO"],
      "max_tokens": 4000,
      "policy": "strict"
    }
  }
}
```

Run the declared checks alone:

```bash
aiharness check skills/example/SKILL.md
```

Run the complete static analysis and policy gate:

```bash
aiharness analyze skills/example/SKILL.md --summary
```

The parser rejects unknown fields, duplicate JSON keys, invalid ranges, and
malformed value types instead of ignoring them.

## 3. Compare a candidate with a baseline

Compare two files:

```bash
aiharness compare candidate.md --baseline baseline.md --summary
```

Or read the baseline from a Git ref:

```bash
git fetch origin main
aiharness compare skills/example/SKILL.md \
  --git-base origin/main \
  --repo . \
  --summary
```

The standalone `compare --git-base` command reads the named ref directly. Use
`aiharness ci` for pull-request-wide analysis because `ci` resolves the merge
base by default.

For a high-risk change, make unassessed changes blocking:

```bash
aiharness compare skills/example/SKILL.md \
  --git-base origin/main \
  --repo . \
  --policy strict \
  --summary
```

Strict mode intentionally fails a material change when the implemented layers
cannot support a conclusion. It does not turn the static metrics into semantic
analysis.

## 4. Create and verify a portable result bundle

Write the comparison and its bound inputs to a bundle:

```bash
aiharness compare candidate.md \
  --baseline baseline.md \
  --bundle result.bundle.json
```

Verify the bundle later, offline:

```bash
aiharness verify result.bundle.json
```

Verification detects modified bundle content. Bundles are hash-bound but not
cryptographically signed, so verification does not establish who created one.

## 5. Gate every changed AI resource

Fetch the target branch with full history, then run:

```bash
git fetch origin main
aiharness ci --repo . --base origin/main
```

`ci` discovers changed resources, resolves the branch's merge base, compares
baseline and candidate content, applies the most-specific matching policy, and
returns one gate result for the change set.

Full history matters. In a shallow checkout, `ci` warns and falls back to the
named ref; that can attribute changes from the target branch to the current
branch.

## 6. Validate references, scripts, and context size

Inspect the current repository state:

```bash
aiharness graph --repo .
```

For a pull request, report inherited findings but fail only on newly introduced
repository errors:

```bash
aiharness graph --repo . --base origin/main
```

This checks relative Markdown links and fragments, reference cycles, paths that
escape the repository, declared shell and Python helpers, duplicate content,
and estimated eager/transitive context size. It does not execute scripts or
fetch external links.

## 7. Check skill selection

Inspect the skill catalog for description collisions:

```bash
aiharness trigger --repo .
```

That static run does not prove which skill a real selector loads. To score
recorded selections, supply labeled cases and the selections that actually
fired:

```bash
aiharness trigger --repo . \
  --cases trigger-cases.json \
  --selections selections.json \
  --min-exact-match 0.90
```

See [Skill triggering](skill-triggering.md) for both JSON formats.

## 8. Compare recorded model or agent behavior

`behavioral` replays an existing transcript; it never calls a live model. The
repository includes a tested agent-trace fixture:

```bash
aiharness behavioral \
  --baseline benchmarks/corpus/agent/baseline.md \
  --candidate benchmarks/corpus/agent/candidate.md \
  --tasks benchmarks/corpus/agent/tasks.json \
  --transcript benchmarks/corpus/agent/transcript.json
```

Record new runs separately, keep baseline and candidate settings identical,
then replay the committed transcript. See
[Collecting transcripts](collecting-transcripts.md) and
[Behavioral evaluation](behavioral-evaluation.md).

## 9. Produce reports for other tools

The `analyze`, `compare`, `check`, `behavioral`, `trigger`, and `ci` commands
can write SARIF, GitLab Code Quality JSON, and JUnit XML in addition to terminal
output. For example:

```bash
aiharness ci --base origin/main \
  --sarif reports/aiharness.sarif \
  --code-quality reports/gl-code-quality-report.json \
  --junit reports/aiharness-junit.xml
```

Use `--json` when you need the complete versioned command payload.

## 10. Choose the policy deliberately

| Policy | Lint floor | Inconclusive change | Bound evidence | Intended use |
|---|---:|---|---|---|
| `default` | 70 | Report | Not required | Normal local review |
| `strict` | 85 | Fail | Required | High-risk or blocking gates |
| `advisory` | 0 | Report | Not required | Observation during rollout |

`default` and `strict` require covered provider/repository validity; `advisory`
does not. Projects can define additional policies in `.aiharness.json` with
`min_lint_score`, `fail_on`, `require_valid`, `on_inconclusive`, and
`require_bound_evidence`.

## Command chooser

| Goal | Command |
|---|---|
| Review one current file | `aiharness analyze PATH --summary` |
| Run only declared exact requirements | `aiharness check PATH` |
| Compare one baseline and candidate | `aiharness compare CANDIDATE --baseline BASELINE` |
| Gate all resources changed on a branch | `aiharness ci --base REF` |
| Validate repository references and helpers | `aiharness graph --repo .` |
| Check skill catalog/selection behavior | `aiharness trigger --repo .` |
| Replay recorded task behavior | `aiharness behavioral ...` |
| Prove repeatable static output | `aiharness prove PATH` |
| Run the adversarial discrimination corpus | `aiharness discriminate` |
| Verify a result bundle | `aiharness verify BUNDLE` |
| List rule IDs | `aiharness rules` |

## Interpret every result within its scope

The current project status is **not yet achieved**: 5 of the 16 acceptance
scenarios in `PROJECT_GOALS.md` are implemented. Static analysis is useful for
covered schemas, repository structure, exact assertions, and review signals,
but its lexical score cannot generally decide semantic correctness or goal
attainment. Behavioral results apply only to the recorded tasks, model,
settings, tools, and environment.

Read [Acceptance status](acceptance-status.md) and
[Validation and limitations](validation-and-limitations.md) before using a
result as a release claim.
