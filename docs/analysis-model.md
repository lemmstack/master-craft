# Analysis model

[Documentation home](README.md) · [Configuration](configuration.md) ·
[Validation and limitations](validation-and-limitations.md)

`aiharness` separates facts, review signals, and policy decisions so a high
lexical score cannot compensate for a malformed provider file or a broken
reference.

## Static pipeline

```mermaid
flowchart TD
    A["Load text and logical path"] --> B["Detect resource type"]
    A --> C["Select provider adapter"]
    B --> D["Run applicable metrics"]
    C --> E["Validate provider schema"]
    A --> F["Validate scripts and hooks"]
    D --> G["Build scorecard and validity"]
    E --> H["Apply policy and expectations"]
    F --> H
    G --> H
    H --> I["Direction, verdict, findings, and artifacts"]
```

| Layer | Analysis type | Default effect |
|---|---|---|
| Provider adapter | `schema` | Errors fail validity; warnings request review |
| Repository and script checks | `repository` | Errors fail validity; warnings request review |
| Lexical/structural metrics | `heuristic` | Contribute to a weighted score |
| Exact expectations | Policy assertions | A failed check fails the candidate gate |
| Behavioral replay | `behavioral` | Reported separately; never changes the static score |

## Findings

Non-metric observations use one structured model:

| Field | Meaning |
|---|---|
| `rule_id` | Stable identifier used by reports, routing, and suppressions |
| `severity` | `error`, `warning`, or `info` |
| `analysis_type` | `schema`, `repository`, `heuristic`, or `behavioral` |
| `confidence` | Numeric confidence for non-authoritative signals |
| `path`, `line`, `column`, `end_line`, `end_column` | Source location when known |
| `standard` | Versioned provider contract when a schema adapter produced it |
| `remediation` | Suggested corrective action when available |
| `suppressible` | Whether a governed inline suppression may hide the finding |

Severity is intentionally narrow:

| Severity | Interpretation |
|---|---|
| `error` | Authoritative validation failure; non-suppressible |
| `warning` | High-signal issue that needs review; does not fail by itself |
| `info` | Observation or opportunity |

Use `aiharness rules` or `aiharness rules --json` to inspect the installed rule
catalog. Rule IDs are public contracts; stored reports and suppressions should
not depend on display text.

## Resource types

Type determines which heuristic metrics carry weight.

| Type | Typical resources |
|---|---|
| `agent` | Subagent definitions and agent frontmatter |
| `skill` | `SKILL.md` resources |
| `prompt` | Prompts, standing instructions, commands, and rules |
| `reference` | Documents loaded for supporting detail |
| `config` | Provider machine configuration such as MCP or Claude settings |

Detection uses provider-specific names and the nearest semantic path component.
Use `--type` when a resource is stored under an unconventional path. The full
precedence is documented in [Python integration](python-api.md#resource-type-detection).

## The 14 heuristic metrics

Weights are relative within a resource type. A zero means the metric is not
applicable and is not executed.

| Metric ID | Agent | Skill | Prompt | Reference |
|---|---:|---:|---:|---:|
| `structure.frontmatter` | 3.0 | 3.0 | 0 | 0 |
| `structure.headings` | 2.0 | 2.0 | 1.0 | 3.0 |
| `clarity.sentence_length` | 2.0 | 2.0 | 2.0 | 2.0 |
| `clarity.ambiguity` | 2.0 | 2.0 | 2.0 | 1.5 |
| `clarity.hedging` | 1.5 | 1.5 | 1.5 | 1.0 |
| `actionability.imperatives` | 1.0 | 1.0 | 1.5 | 0 |
| `actionability.examples` | 1.5 | 2.0 | 0.5 | 1.5 |
| `actionability.assertions` | 1.5 | 1.5 | 1.0 | 0 |
| `efficiency.length_budget` | 1.5 | 1.5 | 1.5 | 1.5 |
| `efficiency.redundancy` | 1.0 | 1.0 | 1.0 | 1.0 |
| `efficiency.filler` | 1.0 | 1.0 | 1.0 | 1.0 |
| `robustness.placeholders` | 2.0 | 2.0 | 2.0 | 2.0 |
| `robustness.contradictions` | 1.0 | 1.0 | 1.0 | 0.5 |
| `robustness.links` | 1.0 | 1.0 | 1.0 | 2.0 |

Config resources have no prose metric weights. Their scorecard reports
`scored: false` and `grade: n/a`; schema and repository validation still
apply.

All prose-oriented metrics consume a shared operative-text view. Code fences,
inline code, HTML comments, block quotes, and explicit example/template
sections are excluded where appropriate so documentation syntax does not become
an instruction defect. Script declaration analysis uses a separate view that
retains real fenced workflow commands.

## Score, grade, and validity

The score is the weighted mean of applicable metric scores:

```text
total = sum(metric_score × metric_weight) / sum(metric_weight)
```

| Numeric total | Grade when valid |
|---:|:---|
| 90–100 | A |
| 80–89.999 | B |
| 70–79.999 | C |
| 60–69.999 | D |
| Below 60 | F |

Validity is non-compensable and is calculated separately. A critical failure
forces grade F regardless of the weighted total.

| Critical failure | Trigger |
|---|---|
| `critical.insufficient_content` | Non-config body has fewer than 10 words |
| `critical.frontmatter_invalid` | Applicable frontmatter metric scores 20 or lower |
| `critical.placeholders` | Unresolved placeholders remain in operative prose |
| `critical.broken_links` | An operative internal link is broken |

If an applicable metric with findings scores below 20, the displayed total is
capped at 69. The uncapped score remains in `uncapped_total`.

Three totals serve different purposes:

| Field | Purpose |
|---|---|
| `total` | Displayed score and policy floor; includes suppressions and catastrophic cap |
| `uncapped_total` | Auditable weighted score before the catastrophic cap |
| `unsuppressed_total` | Change movement; ignores suppressions and the cap |

Movement uses `unsuppressed_total` so adding a suppression cannot manufacture
an improvement, and a shared catastrophic defect cannot hide an unrelated
improvement.

## Direction and verdict

```mermaid
stateDiagram-v2
    [*] --> Direction
    Direction --> Improved: score rises beyond neutral band
    Direction --> Degraded: score falls or new authoritative error
    Direction --> Mixed: offsetting metric changes
    Direction --> Neutral: no material movement
    Improved --> Policy
    Degraded --> Policy
    Mixed --> Policy
    Neutral --> Policy
    Policy --> Accepted: selected fail-on permits verdict
    Policy --> Rejected: non-compensable gate fires
```

| Field | Question |
|---|---|
| `direction` | Which way did the prose signal move relative to the baseline? |
| `evidence` | What does that movement rest on, and did anything change that this layer cannot rank? |
| `verdict` | May the selected policy accept the candidate? |
| `gate` | Which gate forced `verdict: degraded`? |

`direction` is movement in a lexical score, not a claim that the resource got
better. The metrics cannot read meaning — an instruction and its exact opposite
score alike — so read it with `evidence` beside it. The
[evidence model](evidence-model.md) sets out the boundary and the
[discrimination report](discrimination-report.md) measures it.

## Change evidence

A comparison reports a second, orthogonal signal: how much of the operative
instruction set the edit touched, against how far the score moved.

|  | score moved | score did not move |
|---|---|---|
| **instructions edited** | ordinary change | `evidence.unassessed-change` |
| **only appended to** | `evidence.additive-only-improvement` | formatting |

| `direction_basis` | Meaning |
|---|---|
| `authoritative` | A schema, repository, or critical failure was introduced or resolved |
| `defect_resolution` | An existing instruction was edited and the score moved |
| `additive_only` | Nothing existing was touched; the score moved on appended text |
| `cosmetic` | The score moved with no operative line changing |
| `none` | No movement |

Both findings are warnings and neither fails a gate by default — they report
the absence of evidence, and a project that wants that to block a merge sets
`require_substantive_direction`, which refuses to call an `additive_only` rise
an improvement. `evidence.unassessed-change` fires when at least a third of the
baseline's operative instructions were rewritten or removed while the score
stayed inside the neutral band; the threshold keeps a one-line wording fix from
being reported as a wholesale rewrite.

Heuristic movement uses a configurable neutral band, default `1.0`. A total
change outside the band is improved or degraded. Within it, individual metric
deltas of at least 5 points can produce `mixed`.

Gate precedence is stable:

| Precedence | Gate | Trigger |
|---:|---|---|
| 1 | `schema_failure` | Candidate introduces a provider schema error |
| 2 | `repository_failure` | Candidate introduces a repository/script error |
| 3 | `critical_failure` | Candidate introduces a critical scorecard failure |
| 4 | `policy_failure` | Candidate violates validity or an absolute score floor |
| 5 | `expectation_failure` | A declared exact expectation fails |

An authoritative defect present in both revisions fails an absolute
`require_valid` policy but is not blamed on the change. A resolved authoritative
defect can make direction `improved` even if no lexical metric moves.

## Suppressions

Only suppressible heuristic/warning rules can be suppressed:

```markdown
<!-- aiharness-ignore clarity.hedging reason="conditional guidance" expires="2026-12-31" -->
```

| Rule | Behavior |
|---|---|
| Rationale | `reason` is mandatory; an empty rationale is recorded but not applied |
| Effect | Matching metric weight becomes zero; original score and weight remain in details |
| Validity | Critical failures are computed before suppression |
| Authoritative errors | Schema and repository errors cannot be suppressed |
| Movement | Comparison uses the suppression-free total |
| Expiry | Enforced only when a caller supplies an `as_of` date |

The standard CLI does not supply `as_of`; direct callers can use
`build_scorecard(resource, as_of="YYYY-MM-DD")` when expiry enforcement is
required.

## Determinism

Static results are pure functions of explicit inputs. Findings and checks are
sorted, JSON uses stable key ordering, and no clock or network is consulted.
Use:

```bash
aiharness prove path/to/resource.md --runs 10
```

This hashes repeated full-analysis results. Behavioral replay uses recorded
outputs and a data-derived bootstrap seed so its statistical payload is also
stable for identical inputs.
