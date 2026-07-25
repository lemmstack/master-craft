# CI and reports

[Documentation home](README.md) · [CLI reference](cli-reference.md) ·
[Repository analysis](repository-analysis.md)

`aiharness` keeps platform behavior outside the analysis core. The same
resource result can be rendered for a terminal, an orchestrator, GitHub code
scanning, GitLab merge requests, or a generic test widget.

## Correct change attribution

```mermaid
flowchart TD
    A["Pull-request HEAD"] --> B["Resolve merge base with target"]
    C["Target branch"] --> B
    B --> D["Changed resource list"]
    B --> E["Baseline file contents"]
    A --> F["Candidate file contents"]
    E --> G["Symmetric analysis context"]
    F --> G
    G --> H["Direction and policy verdict"]
```

Both the changed-file set and baseline content must come from the same merge
base. Comparing to the target branch tip can attribute somebody else's newly
landed commits to the pull request and reverse baseline/candidate meaning.

CI checkouts therefore need full history:

| Platform | Setting |
|---|---|
| GitHub Actions checkout | `fetch-depth: 0` |
| GitLab CI | `GIT_DEPTH: "0"` |

When no merge base is available, `ci` warns and falls back to the supplied ref.
The result remains usable, but attribution may include commits that landed on
the target branch after the feature branch diverged.

## GitHub composite action

The repository ships `action.yml`.

```yaml
name: AI resource gate

on:
  pull_request:

permissions:
  contents: read
  security-events: write

jobs:
  aiharness:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - id: aiharness
        uses: lemmstack/master-craft@main
        with:
          base: origin/${{ github.base_ref }}
          repo: .
          reports-dir: aiharness-reports
          graph: "true"

      - name: Publish SARIF
        if: always() && steps.aiharness.outputs.sarif != ''
        uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: ${{ steps.aiharness.outputs.sarif }}

      - name: Retain reports
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: aiharness-reports
          path: aiharness-reports/
```

For reproducible production automation, pin third-party actions and
`master-craft` to reviewed commit SHAs.

### Inputs

| Input | Default | Meaning |
|---|---|---|
| `base` | Pull-request base or default branch | Git ref used by `ci` and differential graph |
| `repo` | `.` | Repository root |
| `config` | Empty | Alternate `.aiharness.json` path |
| `fail-on` | Empty | Override: `degraded`, `mixed`, or `never` |
| `python-version` | `3.11` | Runtime installed by the action |
| `reports-dir` | `aiharness-reports` | Artifact destination |
| `graph` | `true` | Run differential repository graph analysis |

### Outputs

| Output | Meaning |
|---|---|
| `passed` | String `true` when the changed-resource gate passed |
| `sarif` | SARIF report path |
| `code-quality` | GitLab Code Quality report path |
| `junit` | JUnit report path |
| `json` | Full versioned `ci` JSON path |

The composite action installs the harness from its checked-out action directory,
so it does not depend on a package registry. It runs `ci` once for human output
and reports, then again for JSON; deterministic analysis makes the two runs
equivalent.

The composite action exposes report paths but does not upload SARIF or retain
artifacts on behalf of the caller. Add the platform steps shown above.

## GitHub annotations and summary

When `GITHUB_ACTIONS=true` and output is not JSON:

- authoritative error findings become workflow annotations;
- each changed resource adds a pass/fail summary line;
- the command appends Markdown to `GITHUB_STEP_SUMMARY`.

SARIF provides the richer durable code-scanning representation. The workflow
needs `security-events: write` to upload it on eligible events.

## GitLab template

The repository ships `.gitlab-ci.yml`.

```yaml
include:
  - remote: "https://raw.githubusercontent.com/lemmstack/master-craft/main/.gitlab-ci.yml"

variables:
  GIT_DEPTH: "0"
  AIHARNESS_PACKAGE: "git+https://github.com/lemmstack/master-craft.git@main"
```

Pin the remote include and install specification to a reviewed tag or commit for
production.

The template defines:

| Job | Purpose | Artifacts |
|---|---|---|
| `aiharness:resources` | Changed-resource policy gate | Code Quality, JUnit, SARIF, JSON |
| `aiharness:graph` | Differential repository analysis | Graph JSON |
| `aiharness:behavioral` | Replay committed benchmark transcript when present | Behavioral JSON |

Template variables:

| Variable | Default | Meaning |
|---|---|---|
| `AIHARNESS_PACKAGE` | `aiharness` | Pip install specification; override when not published in the configured index |
| `AIHARNESS_PYTHON_IMAGE` | `python:3.11-slim` | Job image |
| `AIHARNESS_BASE` | `$CI_MERGE_REQUEST_DIFF_BASE_SHA` | Comparison revision |
| `AIHARNESS_REPORTS` | `aiharness-reports` | Artifact directory |

Outside a merge-request pipeline, the template fetches the default branch and
uses `origin/$CI_DEFAULT_BRANCH`.

## Raw CLI integration

Any pipeline can use:

```bash
mkdir -p reports
aiharness ci \
  --base origin/main \
  --sarif reports/aiharness.sarif \
  --code-quality reports/gl-code-quality-report.json \
  --junit reports/aiharness-junit.xml
status=$?

aiharness ci --base origin/main --json > reports/aiharness.json || true
exit "$status"
```

Keep the original gate status; a second JSON run should not hide a failure.

## Report formats

| Format | Best consumer | Contents |
|---|---|---|
| Versioned JSON | Orchestrators, dashboards, stored audit data | Complete command-specific payload |
| SARIF 2.1.0 | GitHub code scanning, Azure DevOps, SARIF-aware IDEs | Location-aware findings and rules |
| GitLab Code Quality JSON | GitLab merge-request diff | Code Climate issue objects |
| JUnit XML | CI test widgets | One resource case with failures/messages |
| Human Markdown/text | Local review and logs | Scorecards, decisions, remediation |

The interchange exporters share a normalized item list:

1. structured provider/repository/offload findings;
2. heuristic metric findings using the metric ID as rule ID;
3. policy and exact-expectation failures.

This prevents one format from quietly omitting an entire analysis layer.

## Export support by command

| Command | JSON | SARIF | Code Quality | JUnit |
|---|:---:|:---:|:---:|:---:|
| `analyze` | ✓ | ✓ | ✓ | ✓ |
| `compare` | ✓ | ✓ | ✓ | ✓ |
| `check` | ✓ | ✓ | ✓ | ✓ |
| `prove` | ✓ | — | — | — |
| `graph` | ✓ | — | — | — |
| `behavioral` | ✓ | — | — | — |
| `ci` | ✓ | ✓ | ✓ | ✓ |
| `rules` | ✓ | — | — | — |

`behavioral --artifacts PATH` additionally writes a full audit JSON, including
instruction text and recorded outputs.

## Security and retention

| Artifact | Sensitive-content consideration |
|---|---|
| Static JSON/SARIF/Code Quality/JUnit | Includes paths, finding text, and snippets/details produced by analyzers |
| Behavioral JSON | Includes recorded model outputs in task results |
| Behavioral audit artifact | Includes both full instruction revisions and all outputs |
| GitHub annotations | Visible to users with workflow/repository access |

Apply normal artifact retention and access controls. Do not upload behavioral
artifacts containing confidential prompts or model outputs to a public
workflow.

## Pipeline checklist

- Fetch full history.
- Use the target branch/ref appropriate to the event.
- Preserve exit status `1` instead of converting every run to advisory.
- Upload reports under `always()` so failures remain diagnosable.
- Grant only the permissions required for the selected publisher.
- Pin action/template/package revisions.
- Keep generated reports out of the source tree unless they are intentional
  audit records.
- Use `aiharness prove` when a deterministic output change is suspected.
