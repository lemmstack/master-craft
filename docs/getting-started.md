# Getting started

[Documentation home](README.md) · [CLI reference](cli-reference.md) ·
[Configuration](configuration.md)

This guide takes a repository from source installation to a change-aware gate.

## Prerequisites

| Requirement | Needed for |
|---|---|
| Python 3.10+ | All commands |
| Git | `compare --git-base`, `ci`, and differential `graph --base` |
| Full branch history | Accurate merge-base attribution |
| Bash | Optional shell-script syntax validation; Python scripts use `compile()` |

The deterministic analysis path does not need network access or model
credentials.

## Install from the repository

```bash
git clone https://github.com/lemmstack/master-craft.git
cd master-craft
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
aiharness --version
```

For development:

```bash
python -m pip install -c constraints.txt -e ".[dev]"
python -m pytest
```

## Analyze one resource

```bash
aiharness analyze examples/agents/code-reviewer.md
```

The default human report contains:

1. detected resource type and provider;
2. authoritative findings;
3. score, grade, validity, and metric table;
4. exact expectation results, when configured;
5. the effective policy and pass/fail result.

Use JSON when another tool consumes the result:

```bash
aiharness analyze examples/agents/code-reviewer.md --json > analysis.json
```

Every JSON document has `schema_version`, `schema`, and `kind` fields. See
[Python integration](python-api.md#versioned-json-envelope) for compatibility
rules.

## Add a project configuration

Create `.aiharness.json` at the repository root:

```json
{
  "neutral_band": 1.0,
  "new_resource_min_score": 70,
  "resources": {
    "prompts/**/*.md": {
      "must_not_contain": ["TODO"],
      "max_tokens": 2000,
      "policy": "default"
    },
    "agents/**/*.md": {
      "required_sections": ["Rules"],
      "policy": "strict"
    }
  }
}
```

Configuration is strict: duplicate keys, unknown keys, invalid ranges, and
malformed value types are usage errors rather than silently ignored settings.
See the [configuration reference](configuration.md) for the full schema and
glob precedence.

## Compare a revision

Compare two files:

```bash
aiharness compare candidate.md --baseline baseline.md
```

Or read the baseline from Git:

```bash
aiharness compare prompts/summarize.md \
  --git-base origin/main \
  --repo .
```

The result deliberately reports two decisions:

| Field | Meaning |
|---|---|
| `direction` | Whether the revision moved the resource forward, backward, both ways, or not materially |
| `verdict` | Whether policy allows the candidate |
| `gate` | The non-compensable rule that forced a failing verdict, if any |

A change can be `direction: improved` and `verdict: degraded` when it fixes real
problems but leaves the candidate below an absolute floor.

## Analyze the repository

```bash
aiharness graph --repo .
```

This follows relative Markdown references, validates fragments and containment,
finds cycles and orphan references, validates declared shell/Python helpers, and
estimates eager and transitive context size.

For pull requests, prefer differential mode:

```bash
aiharness graph --repo . --base origin/main
```

Only introduced errors fail in differential mode; inherited findings remain
visible without blocking every unrelated change.

## Gate all changed resources

```bash
git fetch origin main
aiharness ci --repo . --base origin/main
```

```mermaid
sequenceDiagram
    participant Dev as Developer
    participant Git as Git history
    participant Harness as aiharness
    participant CI as Policy gate
    Dev->>Git: Edit AI resources
    Harness->>Git: Resolve merge base
    Harness->>Harness: Analyze baseline and candidate symmetrically
    Harness->>CI: Direction, verdict, findings, artifacts
    CI-->>Dev: Pass, review, or fail
```

`ci` discovers changed resources from the configured globs, uses the merge base
as the comparison point, applies the most-specific expectation and policy, and
returns:

- `0` when every changed resource passes;
- `1` when at least one configured gate fails;
- `2` for invalid configuration, missing files, or another usage error.

Deleted resources are reported and skipped. A new resource has no relative
baseline, so it must satisfy provider/repository validity, its policy floor, and
any matching expectations.

## Next steps

- Add pull-request automation with [CI and reports](ci-and-reports.md).
- Understand score and gate semantics in [Analysis model](analysis-model.md).
- Review exact format coverage in [Provider support](providers.md).
- Add recorded task evidence with [Behavioral evaluation](behavioral-evaluation.md).
