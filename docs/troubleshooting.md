# Troubleshooting

[Documentation home](README.md) · [CLI reference](cli-reference.md) ·
[CI and reports](ci-and-reports.md)

Start with the exit status and the layer named by the finding or gate.

```mermaid
flowchart TD
    A["Unexpected result"] --> B{"Exit status 2?"}
    B -->|Yes| C["Fix invocation, config, file, Git, or transcript"]
    B -->|No| D{"Authoritative error or gate?"}
    D -->|Yes| E["Fix schema, repository fact, validity, or expectation"]
    D -->|No| F["Review heuristic warning or policy threshold"]
```

## Common command results

| Symptom | Cause | Action |
|---|---|---|
| Exit `2` with “provide `--baseline` or `--git-base`” | `compare` has no baseline source | Supply exactly one baseline mechanism |
| Exit `2` with invalid JSON/config | Syntax, duplicate key, unknown key, or wrong type | Correct `.aiharness.json`; the parser never ignores unknown settings |
| “No expectations declared” | No exact path/glob spec matched | Add a spec if exact checks are intended; use `analyze` for general policy |
| “No changed AI resources” | Git diff contains no path matching `resource_globs` | Confirm base ref and discovery patterns |
| New file warns no expectation spec | Discovery matched, but `resources` did not | Add a specific spec or accept default policy-only gating |
| Deleted file is skipped | `ci` intentionally does not analyze absent content | Use normal code review/policy for deletion authorization |
| Config resource has grade `n/a` | No prose metrics apply | Inspect provider/repository findings; this is not a perfect score |
| Generic provider | No installed provider adapter claimed the logical path | Verify path, adapter coverage, and `supported_standards()` |

## Git and attribution

### No merge base

Message:

```text
warning: no merge base ... shallow clone or unrelated histories
```

Fetch complete branch history:

```bash
git fetch --unshallow 2>/dev/null || git fetch --all --tags --prune
git fetch origin main
```

In CI, prefer `fetch-depth: 0` on GitHub and `GIT_DEPTH: "0"` on GitLab.

The fallback compares directly to the supplied ref. It can attribute commits
landed on the target branch after divergence to the current change.

### File not found at Git ref

Confirm the path is relative to `--repo` and exists at the ref:

```bash
git show origin/main:prompts/example.md
```

Use `ci` for new resources; `compare --git-base` requires a baseline version.

### Wrong resource type during comparison

Pass one logical path and optional type:

```bash
aiharness compare /tmp/new.md \
  --baseline /tmp/old.md \
  --resource-name agents/reviewer.md \
  --type agent
```

If `comparable` is false in a direct API result, the revisions used different
type profiles and their numeric delta is not like-for-like.

## Discovery and repository graph

| Symptom | Explanation |
|---|---|
| Expected file is absent from `ci` | It does not match any configured `resource_globs` |
| Provider file is linted generically | Discovery and provider adapters are separate; path may be outside the adapter's contract |
| Unlinked reference is not called orphaned | A file configured as an entrypoint is not considered an orphan |
| External URL is not checked | The graph intentionally does not access the network |
| Script outside a skill directory is rejected | Non-config script references are contained to the resource directory |
| Hook script outside project is rejected | Claude command-hook scripts are contained to project root |
| Shell syntax was not checked | `bash -n` runs only when Bash is available |
| Example command becomes a script declaration | Put examples under an explicit example/template section; real fenced workflow commands are intentionally retained |

Inspect the graph payload:

```bash
aiharness graph --repo . --json > graph.json
```

The `nodes`, `edges`, `findings`, and `token_footprint` fields show what was
discovered and followed.

## Scores and gates

### Direction improved but verdict degraded

This is expected when the change helped but the candidate still violates an
absolute requirement:

```text
direction: improved
verdict: degraded
gate: policy_failure
```

Inspect `policy.failures`, `validation_errors`, `critical_failures`, and
`checks`. Do not rewrite `direction`; it answers a different question.

### Total did not move

Inspect:

| Field | Diagnostic use |
|---|---|
| `total` | Display/gate score after suppression and catastrophic cap |
| `uncapped_total` | Whether the cap hid displayed movement |
| `unsuppressed_total` | Value used for change direction |
| `scored` | Whether any metric applied |

A shared catastrophic metric can pin displayed totals at 69 while
`unsuppressed_delta` still records progress.

### A warning did not fail

Warnings and info findings are advisory by design. To enforce a deterministic
project requirement, add an exact expectation or adjust a named policy. Do not
reinterpret every warning as an authoritative error.

### Suppression does not apply

Check:

- exact rule ID from `aiharness rules`;
- non-empty `reason="..."`;
- the finding's `suppressible` field;
- whether the failure is critical or authoritative.

The CLI does not enforce `expires`; API callers must supply `as_of`.

## Output and reports

| Symptom | Action |
|---|---|
| JSON parser cannot identify payload | Check `schema_version` and `kind`; use `check_compatible()` |
| SARIF file exists but code scanning is empty | Upload it with `github/codeql-action/upload-sarif` and grant `security-events: write` |
| Composite action ran but artifacts disappeared | Add an `upload-artifact` step under `if: always()` |
| `prove --sarif` is rejected | `prove` supports `--json` only; a proof has no findings to render in an interchange format |
| Graph/behavioral report flags rejected | Those commands support JSON, not standard interchange exporters |
| Report is empty on a passing resource | No reportable finding/policy/check item was produced |
| Human output and JSON require two files | Run once for human/report artifacts and once with `--json`; preserve the first exit status |

## Behavioral replay

| Error/result | Cause | Fix |
|---|---|---|
| Digest does not match | Instruction text changed after recording | Re-run the model and replace the record |
| Digest matches wrong variant | Baseline/candidate label was swapped | Correct collection metadata; do not relabel outputs casually |
| Missing record | Every task needs baseline and candidate output | Record the missing variant/task |
| Duplicate record | Same variant/task input appears twice | Merge samples into one record |
| Identical instructions | Comparison cannot attribute output to a revision | Supply two distinct revisions |
| Inconclusive | Effect did not meet paired significance rule | Add representative tasks/samples; inspect discordant-pair note |
| Candidate wins but exit is `0`/inconclusive | Raw tally favored it but significance did not | Read `verdict`, `decision`, and `decision_rule` separately |

Use equal sample counts in matching order. The statistics pair baseline sample
`i` with candidate sample `i` and ignore any unpaired tail.

The audit artifact contains full instruction text and outputs. If it appears
missing, confirm the parent path is writable and that transcript validation
completed before artifact generation.

## Provider plugin warnings

A third-party adapter that fails during entry-point loading emits a
`RuntimeWarning` and is skipped. This protects unrelated gates but means its
format falls through to another adapter or generic analysis.

Verify installed coverage:

```python
from aiharness.providers import active_adapters, supported_standards

print([adapter.provider for adapter in active_adapters()])
print(supported_standards())
```

Fix or remove the broken provider package before treating an absence of findings
as schema coverage.

## Installation and CI template failures

| Symptom | Fix |
|---|---|
| `aiharness: command not found` | Activate the environment and `python -m pip install -e .` |
| GitLab cannot install `aiharness` | Override `AIHARNESS_PACKAGE` with an available package index or pinned Git URL |
| Wheel lacks type marker | Build from current source; `aiharness/py.typed` is package data |
| Python version error | Use Python 3.10 or newer |
| Bash script check differs by runner | Ensure Bash is installed consistently |

## Collect a diagnostic bundle

For a reproducible issue, capture:

```bash
aiharness --version
python --version
git rev-parse HEAD
git merge-base origin/main HEAD
aiharness rules --json > rules.json
aiharness analyze path/to/resource.md --json > analysis.json
aiharness prove path/to/resource.md --runs 10 --json > determinism.json
```

Include the logical path, provider/standard, config, and minimal resource needed
to reproduce. Remove confidential instruction text and behavioral outputs
before sharing.

## Piping output to `head` or `less`

Closing the pipe early is normal shell usage, not an error. The CLI exits `0`
with no traceback, matching how a Unix filter behaves.
