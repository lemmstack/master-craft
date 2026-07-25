# Repository analysis

[Documentation home](README.md) · [Configuration](configuration.md) ·
[CLI reference](cli-reference.md)

`aiharness graph` validates relationships that cannot be assessed from one file:
reference containment, fragments, cycles, progressive disclosure, duplication,
and executable helpers.

## Build the graph

```bash
aiharness graph --repo .
aiharness graph --repo . --json
aiharness graph --repo . --base origin/main
```

```mermaid
flowchart TD
    A["Configured entrypoint"] --> B["Reference A"]
    A --> C["Reference B"]
    B --> D["Transitive reference"]
    C --> E["Declared script"]
    D --> F["Fragment target"]
```

The analyzer:

1. resolves the repository root to a canonical absolute path;
2. discovers entrypoints matching `resource_globs`;
3. reads relative Markdown links from operative text;
4. follows linked Markdown transitively;
5. builds a deterministic edge list and adjacency graph;
6. validates scripts declared by every discovered resource;
7. calculates per-entrypoint context footprints;
8. emits sorted findings.

`.git` content is excluded. External URLs are not fetched and do not become
repository edges.

## Link and graph checks

| Rule family | Severity | Condition |
|---|---|---|
| Source encoding | Error | Discovered resource is not UTF-8 |
| Repository containment | Error | URL-decoded target resolves outside the repository |
| Target existence | Error | Linked path does not exist |
| Target type | Error | Link resolves to a directory rather than a file |
| Fragment | Error | Markdown fragment does not match a normalized target heading |
| Cycle | Warning | Reference graph contains a cycle |
| Chain depth | Warning | Reference depth exceeds `--max-depth`, default 3 |
| Orphan reference | Warning | Reference-directory Markdown is neither an entrypoint nor reachable |
| Duplicate block | Warning | Exact normalized prose block of at least 30 words appears in multiple files |

Fragment matching URL-decodes the fragment and uses GitHub-like normalized
heading slugs. Links shown only as inline code are excluded from operative
instructions.

Cycles and deep chains are warnings because some repositories may use them
deliberately. Containment, missing targets, and broken fragments are
authoritative facts and fail an absolute graph run.

## Context footprints

For each configured entrypoint, the report includes:

| Field | Meaning |
|---|---|
| `eager_tokens` | Approximate tokens in the entrypoint itself |
| `deferred_tokens` | Approximate tokens reachable through references |
| `transitive_tokens` | Eager plus all uniquely reachable files |
| `linked_files` | Count of transitively reachable files |
| `eager_fraction` | Eager divided by transitive context |
| `estimator` | Always `chars_div_4_approximation` |

The analyzer counts each reachable file once per entrypoint. These values are
context-size heuristics, not tokenizer-accurate limits.

## Progressive-disclosure findings

| Finding | Default threshold | Suggested response |
|---|---:|---|
| Large unpartitioned entrypoint | More than 2,500 eager tokens and no references | Move optional detail into focused references |
| High eager fraction | More than 2,500 eager tokens and over 80% of reachable context is eager | Extract nonessential detail |
| High fan-out | More than 8 transitively reachable files | Group references by task and state loading triggers |
| Oversized reference | A reachable reference exceeds 6,000 tokens | Split it into narrower documents |

These are project-default heuristics, not provider rules. They are warnings and
can be reviewed or suppressed with a rationale.

### Healthy partitioning

```mermaid
flowchart LR
    A["Short entrypoint"] --> B["Build reference"]
    A --> C["Review reference"]
    A --> D["Release reference"]
    B --> E["Validation script"]
```

A useful entrypoint tells the agent when to load each reference. Merely splitting
a document into many unconditional links can reduce readability while
increasing fan-out.

## Script references

For non-config resources, the analyzer extracts `.sh`, `.bash`, and `.py`
references from:

- Markdown links;
- inline code;
- normal prose;
- real fenced workflow commands.

Explicit example/template sections are excluded so sample commands do not
become executable declarations.

Referenced helpers must remain inside the directory containing the resource.
This is intentionally narrower than repository containment: a skill should not
silently execute a helper owned by an unrelated resource.

| Script check | Shell | Python |
|---|:---:|:---:|
| Exists and is a file | ✓ | ✓ |
| UTF-8 | ✓ | ✓ |
| Contained to resource directory | ✓ | ✓ |
| Syntax | `bash -n` when Bash is available | `compile()` |
| Shebang | Warning when absent | — |
| Executable bit | Warning when absent | — |
| Execution | Never | Never |

Syntax, containment, existence, and encoding failures are errors. Missing
shebang and executable bits are warnings.

## Claude command hooks

For `.claude/settings.json` and `settings.local.json`, command-hook tokens ending
in `.sh`, `.bash`, or `.py` are resolved from the project root. Both
`$CLAUDE_PROJECT_DIR` and `${CLAUDE_PROJECT_DIR}` are expanded.

Hook scripts must remain inside the project and receive the same
existence/encoding/syntax checks. The provider adapter separately validates hook
event and entry shape.

The analyzer does not:

- execute hooks;
- contact HTTP or MCP hook targets;
- prove lifecycle semantics;
- validate shell behavior beyond `bash -n`;
- evaluate runtime permissions or side effects.

## Deterministic-offload opportunities

The heuristic layer looks for sentences describing operations such as parsing,
sorting, hashing, exact comparison, schema validation, canonicalization,
counting, linting, or file enumeration.

| Finding | Severity | Meaning |
|---|---|---|
| `offload.opportunity.deterministic-operation` | Info | A sentence may describe work better implemented in a script/hook |
| `offload.opportunity.no-script-declared` | Warning | At least one such sentence exists and the resource declares no script |

One strong lexical signal is sufficient, so this detector favors recall over
precision. It recommends review; it does not assert that every deterministic
sentence must become code.

## Absolute and differential modes

| Mode | Command | Failing condition |
|---|---|---|
| Absolute | `aiharness graph --repo .` | Any current repository error |
| Differential | `aiharness graph --repo . --base REF` | An error introduced relative to the merge-base revision |

Differential mode creates a temporary worktree at the resolved comparison
revision, runs the same analysis on both trees, and compares finding identities
by rule ID, path, and message.

```mermaid
flowchart TD
    A["Base ref and HEAD"] --> B["Resolve merge base"]
    B --> C["Analyze baseline worktree"]
    B --> D["Analyze candidate worktree"]
    C --> E["Introduced and resolved findings"]
    D --> E
    E --> F["Footprint deltas and direction"]
```

The differential payload includes:

- `introduced` and `resolved` findings;
- `introduced_errors`;
- `token_footprint_deltas` for entrypoints present in both revisions;
- nested absolute `baseline` and `candidate` reports;
- `base`, `base_revision`, and `used_merge_base`.

Direction can be degraded by an introduced warning even when the command exits
successfully; only introduced errors fail the differential graph gate.

## Discovery caveats

- `resource_globs` defines entrypoints, not every file that may be followed.
- Linked Markdown is added to the traversal even if it does not match a glob.
- An unlinked reference is reported as orphaned only when it is not itself
  configured as an entrypoint.
- Replacing default globs can accidentally stop discovering a provider family.
- Shallow history may prevent accurate merge-base comparison; fetch full
  history before using differential mode in CI.
