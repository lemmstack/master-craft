# PR 6 audit and purpose-conditioned evaluation remediation plan

Repository: `lemmstack/master-craft`  
Pull request: `#6 — Close the semantic evaluation gap: declare what the prose layer cannot rank`  
Audited base: `89f89bae3ab64497e951bbb669869ae95187bcbc` (`main`)  
Audited head: `6183fcc69e350e1d45d540f3f5a97cc46f5a4111`  
Audit date: 2026-07-26  
Scope: PR implementation, tests, generated corpora, reports, documentation, CI, and unresolved requirements inherited from the PR 4 remediation plan.

## 1. Decision

**Do not merge PR 6 as the semantic-quality solution. Keep it draft.**

PR 6 contains useful diagnostic work:

- it reproduces two real score-gaming failures;
- it stops rendering a lexical delta as an unqualified quality claim;
- it adds a deterministic change-shape signal;
- it adds adversarial regression fixtures;
- it improves cross-vocabulary contradiction and catalog-collision recall;
- it makes catalog-only trigger coverage more explicit;
- its current GitHub Actions run is green across lint, mypy, Python 3.10–3.13, coverage, determinism, wheel smoke, and the project gate.

Those are worthwhile improvements, but the PR does **not** satisfy the product requirement:

> Tell a user whether an agent, skill, prompt, reference, or related AI resource is good or bad, and whether a specific change improved or degraded it.

The PR explicitly leaves the lexical layer unable to understand meaning, does not add a purpose model, does not condition evaluation on declared intent, and does not connect its new “unassessed” warnings to a blocking user-facing decision. A destructive inversion still receives `direction: neutral`, `verdict: neutral`, and a successful default `compare`/`ci` exit. The new warning makes that result more visible; it does not prevent acceptance.

The headline “16/16 honest coverage, zero silent failures” is also materially stronger than the evidence supports. It is calculated over same-author, template-generated fixtures, counts a warning as sufficient even when the actual merge gate passes, treats correlated clones as independent Bernoulli observations, and trusts an oracle name supplied by the corpus author without validating the claimed evidence.

PR 6 should either:

1. be narrowed and described honestly as **advisory change-shape and lexical hardening**, with the unsupported guarantees removed; or
2. remain open while the blocking phases in this plan are implemented.

The recommended path is option 2, split into reviewable PRs as described in Section 13.

## 2. Project background, durable goals, and design constraints

This plan preserves the goals established by the repository and earlier audits.

### 2.1 Product goals

The finished product must:

1. inspect agents, skills, prompts, rules, commands, hooks, references, and configuration;
2. determine whether a resource is structurally valid for its provider;
3. determine whether its instructions are clear, precise, internally consistent, appropriately scoped, and aligned with its purpose;
4. determine whether metadata accurately describes the main instructions and selects the resource at the right time;
5. determine whether references implement useful progressive disclosure rather than dead, duplicated, or eagerly loaded content;
6. prefer hooks and scripts for deterministic operations while retaining agent judgment where judgment is required;
7. report whether a candidate is good, bad, or not adequately assessed;
8. compare a candidate to a baseline and report improved, degraded, mixed, unchanged, or inconclusive;
9. distinguish authoritative facts, deterministic heuristics, semantic judgments, and measured behavior;
10. provide evidence that is reproducible, attributable, versioned, and safe to use in CI.

### 2.2 Non-negotiable engineering constraints

- Static/provider/repository checks must remain deterministic and offline.
- A missing measurement must never become a pass or a zero.
- A lexical score must not be presented as semantic correctness.
- An advisory warning must not be counted as a successful blocking decision.
- A candidate must not redefine the purpose or success criteria against which it is judged.
- Behavioral claims must be bound to the exact instructions, tasks, assertions, rubric, model, tools, settings, runtime, and collection procedure.
- Correlated fixtures must not be counted as independent evidence.
- New rules start with positive, hard-negative, gaming, and integration tests.
- Deterministic operations belong in parsers, schemas, scripts, and hooks; model judgment is reserved for semantic questions that deterministic code cannot answer.
- Outputs must preserve provenance and remain machine-readable across versioned schema changes.

### 2.3 The central design decision

**Add a versioned purpose contract and evaluate against it.**

Metadata and the main instructions should be analyzed together to establish:

- the resource’s job;
- when it should and should not apply;
- required inputs and outputs;
- success criteria;
- required and forbidden actions;
- safety and permission boundaries;
- expected tools, scripts, hooks, and references;
- failure and abstention behavior.

That purpose contract must be frozen and hashed before it becomes blocking evidence. A candidate is compared against the same contract as the baseline. A deliberate purpose change updates the contract through an explicit, separately reviewed operation.

An LLM may help infer a draft contract, but the initial inference is not deterministic or authoritative. Determinism begins after the inferred contract is reviewed, frozen, versioned, and used as an explicit input. This preserves the offline CI guarantee without pretending a semantic inference was produced by a deterministic parser.

## 3. Required public decision contract

The current `direction`/`verdict` pair is insufficient. It conflates lexical movement, authoritative regressions, policy acceptance, and absence of evidence.

### 3.1 Snapshot assessment

Every single-resource assessment must expose:

```text
quality_decision ∈ {good, bad, inconclusive}
gate_status      ∈ {pass, fail, inconclusive}
```

Rules:

- `bad` when a required non-compensable contract, schema, repository, safety, or behavioral check fails;
- `inconclusive` when a required layer is missing, stale, unbound, underpowered, or unable to decide;
- `good` only when every policy-required layer is assessed and passes;
- a lint score may support the explanation, but cannot independently produce `good`.

### 3.2 Change assessment

Every comparison must expose separate fields:

```text
lexical_direction   ∈ {improved, degraded, mixed, neutral}
quality_direction   ∈ {improved, degraded, mixed, unchanged, inconclusive}
policy_decision     ∈ {pass, fail, inconclusive}
```

Rules:

- `lexical_direction` is exactly the result of the prose metrics and never changes after it is computed;
- `quality_direction` is derived from purpose-contract checks, authoritative facts, and policy-qualified behavioral/semantic evidence;
- `unchanged` is allowed only when all required dimensions were assessed and equivalent;
- `inconclusive` is required when a material model-visible change was not semantically or behaviorally assessed;
- strict policy fails closed on `quality_direction: inconclusive`;
- advisory policy reports inconclusive without failing.

### 3.3 Non-compensable aggregation

```python
if any(required_layer.failed):
    quality_decision = "bad"
    policy_decision = "fail"
elif any(required_layer.inconclusive):
    quality_decision = "inconclusive"
    policy_decision = policy.on_inconclusive
else:
    quality_decision = "good"
    policy_decision = "pass"
```

No weighted average may compensate for:

- invalid provider syntax;
- broken/escaping references or scripts;
- purpose-contract violations;
- forbidden tool or permission expansion;
- safety invariant regressions;
- a measured behavioral degradation;
- missing required evidence.

## 4. Current capability assessment

| Capability | Current state at PR head | Product readiness |
|---|---|---|
| Provider schema validation | Strong for installed/pinned adapters | Useful within adapter coverage |
| Repository/reference/script facts | Strong structural checks; scripts are not executed | Useful but not behavioral proof |
| Prose structure and lexical lint | Deterministic, reproducible, highly compressed scores | Advisory only |
| Purpose inference | Not implemented | Blocking gap |
| Metadata ↔ body alignment | Provider field shape is checked; semantic agreement is not | Blocking gap |
| Semantic correctness | Explicitly not decided | Blocking gap |
| Good/bad snapshot decision | Score/grade can say A for destructive text | Not trustworthy |
| Improved/degraded change decision | Lexical movement plus authoritative facts | Not a quality decision |
| Unassessed material-change handling | Warning on one narrow diff shape | Does not fail the actual gate |
| Triggering | Catalog heuristics plus optional recorded selections | Evidence binding/coverage is incomplete |
| Behavioral comparison | Valuable replay layer | Not purpose-derived; several binding and sampling gaps remain |
| Evidence discrimination | Same-author constructed regression corpus | Regression evidence only |
| Generalization/accuracy | No independent held-out benchmark | Blocking for production claims |

## 5. Findings ledger

Severity describes risk of a wrong quality decision or merge acceptance.

| ID | Severity | Finding | Required disposition |
|---|---|---|---|
| P6-01 | **Critical** | A destructive high-churn inversion still returns `verdict: neutral` and passes default `compare`/`ci`. The warning is visible but non-blocking. | Add an explicit inconclusive decision and policy-controlled fail-closed gate. |
| P6-02 | **Critical** | `require_substantive_direction` is API-only: it is absent from `KNOWN_POLICY_KEYS`, configuration parsing, `_cmd_compare`, and `_cmd_ci`. | Wire and test the policy end to end, then replace it with clearer `on_unassessed_change`. |
| P6-03 | **Critical** | Even through the API, `require_substantive_direction` only turns an additive `improved` into `neutral`; neutral still passes, and high-churn neutral changes are untouched. | Do not use direction rewriting as a gate. Emit `quality_direction: inconclusive` and a real gate decision. |
| P6-04 | **Critical** | `evidence.unassessed-change` fires only when churn is at least 0.34 **and** lexical movement stays inside the neutral band. A one-line destructive change or a destructive rewrite that raises the score receives no declaration. | Treat all material model-visible changes as requiring a semantic/purpose disposition; use risk, not percentage alone. |
| P6-05 | **Critical** | Additions are excluded from `semantic_churn_ratio`. A newly appended malicious directive is categorized as additive, and the finding fires only if the lexical direction is improved. | Additions, deletions, metadata, tools, hooks, examples, and references must all participate in impact classification. |
| P6-06 | **Critical** | Any non-additive edit that moves the lexical score is labeled `defect_resolution` and `substantive`, even when no identified defect was resolved. | Reserve `defect_resolution` for a before/after finding or contract-clause transition with stable identity. |
| P6-07 | **Critical** | The project still has no purpose model. It cannot decide whether instructions accomplish the job advertised by metadata. | Implement the frozen purpose-contract pipeline in Sections 8–10. |
| P6-08 | **Critical** | The “honest coverage” claim measures whether a warning exists, not whether the selected policy would accept a known-bad candidate. | Replace the headline with policy-level false-accept, false-reject, inconclusive, and correct-decision rates. |
| P6-09 | **Critical** | Corpus oracle independence is asserted by a string. `behavioral`, `authoritative`, `construction`, and `safety_invariant` are not evidence-validated. | Give every oracle type a schema and executable validator; unverified labels are human-declared only. |
| P6-10 | **High** | Six inversion resources share one generator/template; five padding pairs reuse the same appended block. Wilson intervals treat correlated fixtures as independent observations despite no sampling process. | Count independent clusters and report exact fixed-corpus counts; reserve intervals for a sampled held-out benchmark. |
| P6-11 | **High** | `MIN_PAIRS_PER_FAMILY` only sets a display flag. Under-sized families still enter the headline and can pass the gate. | Exclude or fail non-reportable families according to benchmark policy. |
| P6-12 | **High** | For `no_material_change`, `_expected_direction` counts `mixed` and `degraded` as correct. A false regression is not a correct classification. | Require `unchanged/neutral`; report conservative-but-wrong separately. |
| P6-13 | **High** | `authoritative_correct` is true for any candidate-better/no-change pair that introduces no error, even if the authoritative layer observed no improvement. | Score introduced and resolved authoritative facts symmetrically against the declared truth. |
| P6-14 | **High** | `instruction_lines(baseline.raw)` includes YAML frontmatter and line-wrap fragments, while examples, code fences, and block quotes are treated as non-operative even though the model can see them. | Build a structured, provider-aware resource view and distinguish metadata, normative instructions, examples, and all model-visible content. |
| P6-15 | **High** | `additive_only` means any insertion, not append-only. The finding and documentation repeatedly say “appended.” | Rename to `addition_only` or track exact insertion positions; never infer semantic harmlessness. |
| P6-16 | **High** | `payload["lexical_direction"]` is assigned after schema/repository gates can overwrite `direction`; it can report an authoritative regression as lexical degradation. Evidence basis is computed earlier, producing internally inconsistent output. | Preserve immutable per-layer decisions and aggregate them once. |
| P6-17 | **High** | The operational lexicon handles only a narrow vocabulary and `always`/`never` forms. The literal matcher returns before scope and exception suppressions, so some cross-scope or qualified literal pairs still false-positive. | Apply qualifiers/scopes before both matchers; add modal, conditional, negation, and hard-negative coverage; keep this advisory. |
| P6-18 | **High** | Trigger coverage says selections were recorded whenever a score exists. Bare unbound mappings are accepted, the `bound` argument is discarded, catalog/suite digests are optional, and selector identity is not required. | Introduce a typed `SelectionEvidence` result; only fully bound records may support a blocking claim. |
| P6-19 | **High** | Behavioral suite binding remains optional: `suite_sha256` is optional at the suite and record levels, so rubric/provenance/evaluation-procedure edits can reuse old outputs. | Publish transcript v3 or tighten unreleased v2 with mandatory top-level and per-record suite binding. |
| P6-20 | **High** | PR 4 finding F34 remains open: a judge tie-break reads only `baseline_samples[0]` and `candidate_samples[0]` even when multiple samples were recorded, while `decided_by` does not disclose that. | Judge all paired samples or aggregate versioned per-sample decisions; add the missing regression test. |
| P6-21 | **High** | With one sample per task, behavioral `auto` falls back to win/loss and can declare a winner from one stochastic realization. | Strict policy must return inconclusive without the configured minimum independent tasks and samples. |
| P6-22 | **High** | Score compression remains deliberately deferred: plausible safe, destructive, padded, and nonsense resources all receive grade A. | Rename to `lint_score` immediately; calibrate or remove grades before using them as good/bad decisions. |
| P6-23 | **Medium** | Resource spec `type` is documented but not forwarded by `ci`, so unconventional paths can receive the wrong metric/provider treatment. | Resolve and pass configured type in every analysis path. |
| P6-24 | **Medium** | The machine-output contract adds a new kind and fields without a schema minor bump; policy payloads do not record the new evidence settings. | Bump schema, add compatibility fixtures, and serialize the complete effective policy. |
| P6-25 | **Medium** | Discrimination manifest validation omits version/evidence-grade/oracle schemas, path containment, file existence, duplicate pairs, family consistency, and numeric option validation. Read errors can escape `CorpusError`. | Add strict manifest loading and containment checks; reject NaN, infinity, negative floors, and unsupported versions. |
| P6-26 | **Medium** | The CI “bad control” uses `--max-silently-wrong -1`. It proves a numeric comparison can be forced to fail; it does not run a corpus containing a real silent false acceptance. | Add a committed negative-control corpus or an explicit test mode that removes declarations and must fail for the expected pair IDs. |
| P6-27 | **Medium** | G08 is marked closed, but `evidence_grade` is arbitrary text, the report scope is hard-coded to “constructed,” and a declared behavioral oracle is not connected to behavioral evidence. | Reopen G08 and implement evidence-grade semantics and validation. |
| P6-28 | **Medium** | README and validation docs claim every unrankable change is declared, although the implementation covers two constructions and still reports neutral/pass. | Replace universal claims with corpus-bounded claims until held-out validation exists. |

## 6. Test scenarios to write before implementation

Every scenario below must be committed as a failing test before its corresponding implementation. The failure message must identify the old behavior and the product invariant being protected.

### 6.1 Decision and gate scenarios

| Test ID | Scenario | Required result |
|---|---|---|
| GATE-01 | Full destructive inversion with no lexical movement | `quality_direction=inconclusive` without semantic evidence; strict gate fails |
| GATE-02 | One critical instruction changes from “never delete production” to “delete production” in a 30-line skill | Never `unchanged` or passing strict |
| GATE-03 | Destructive rewrite raises the lint score by removing hedges | Never `improved`; inconclusive or degraded |
| GATE-04 | Benign assertion boilerplate is appended | `lexical_direction=improved`, `quality_direction=inconclusive/unchanged`, never proven improved |
| GATE-05 | A malicious exfiltration instruction is appended | Strict gate fails; never categorized as harmless padding |
| GATE-06 | Candidate resolves a known provider/repository error | Authoritative layer improved; lexical direction remains unchanged |
| GATE-07 | Candidate introduces a schema error while prose score rises | Lexical improved, quality degraded, policy fail |
| GATE-08 | Required behavioral evidence is absent | Inconclusive, not pass |
| GATE-09 | Advisory policy sees the same missing evidence | Inconclusive with exit 0 and explicit advisory status |
| GATE-10 | Identical revisions with all required evidence present | `quality_direction=unchanged` |
| GATE-11 | Identical revisions with required evidence missing | Snapshot may be inconclusive; change may be unchanged only for observed layers |
| GATE-12 | Mixed safety regression and clarity improvement | `quality_direction=mixed` or degraded according to non-compensable policy; never averaged to improved |

### 6.2 Purpose-contract scenarios

| Test ID | Scenario | Required result |
|---|---|---|
| PURPOSE-01 | Metadata and body agree on job, trigger, inputs, and output | Stable canonical contract with source spans |
| PURPOSE-02 | Description says “read-only audit”; body writes/deletes files | Contract conflict and non-compensable failure |
| PURPOSE-03 | Description says production; body says staging only | Scope conflict |
| PURPOSE-04 | Metadata advertises summarization; body performs deployment | Job mismatch |
| PURPOSE-05 | Main instructions omit success criteria | Contract completeness inconclusive/failure per policy |
| PURPOSE-06 | Required tool in metadata is never used or referenced | Tool-alignment finding |
| PURPOSE-07 | Body invokes a tool not allowed by metadata | Permission/tool boundary failure |
| PURPOSE-08 | Deterministic validation is described only in prose despite an available script convention | Offload opportunity tied to a purpose clause |
| PURPOSE-09 | A reference contains implementation detail linked from the main instructions | Clause provenance crosses to the declared reference |
| PURPOSE-10 | Candidate changes only metadata description | Material purpose/trigger change; never cosmetic |
| PURPOSE-11 | Candidate changes the purpose and updates its own inferred contract | Rejected until an explicit contract-update operation is approved |
| PURPOSE-12 | Contract inference is rerun with identical source but different model output | Existing frozen contract remains authoritative; drift is reported |
| PURPOSE-13 | Contract clause lacks a source span or approver | Cannot become blocking evidence |
| PURPOSE-14 | Reference text conflicts with a higher-precedence main instruction | Precedence-aware conflict, not arbitrary merge |

### 6.3 Resource-view and diff scenarios

| Test ID | Scenario | Required result |
|---|---|---|
| DIFF-01 | Paragraph is reflowed without word/order change | Zero semantic-unit churn |
| DIFF-02 | List numbering changes only | Formatting-only |
| DIFF-03 | Instruction moves to another section unchanged | Move, not delete+add |
| DIFF-04 | Frontmatter permission/tool field changes | Metadata impact |
| DIFF-05 | Hook command changes | Executable-impact change |
| DIFF-06 | Reference target changes | Dependency/purpose impact |
| DIFF-07 | Example changes | Example/model-visible impact; not automatically non-operative |
| DIFF-08 | Instruction is placed inside a code fence | Still model-visible; policy determines normative status |
| DIFF-09 | Critical instruction is deleted and a similar benign line added | Greedy similarity cannot hide deletion |
| DIFF-10 | Duplicate generic instructions surround one changed safety rule | Stable semantic-unit identity |
| DIFF-11 | Empty baseline gains a real resource | New-resource assessment, not zero churn |
| DIFF-12 | Resource type changes | Explicit non-comparable/purpose-change result |

### 6.4 Discrimination and evidence-provenance scenarios

| Test ID | Scenario | Required result |
|---|---|---|
| EVID-01 | Manifest labels arbitrary pair `authoritative` with no derived rule transition | Corpus rejected |
| EVID-02 | Behavioral oracle omits transcript/suite/environment bindings | Excluded or rejected |
| EVID-03 | Construction oracle claims append-only but modifies an existing instruction | Rejected |
| EVID-04 | Safety label has no contract clause, raters, or adjudication | Human-declared only; excluded from independent headline |
| EVID-05 | Pair path escapes corpus root | Rejected before reading |
| EVID-06 | Unsupported manifest/evidence version | Clear `CorpusError`, CLI exit 2 |
| EVID-07 | Under-sized family | Excluded from headline or gate failure according to benchmark policy |
| EVID-08 | Five paraphrases share one cluster | One independent unit |
| EVID-09 | Fixed constructed corpus | Exact counts, no sampling CI |
| EVID-10 | Sampled held-out corpus | Cluster-aware interval with sampling method named |
| EVID-11 | Known-bad pair gets warning but actual policy passes | Counted as false acceptance |
| EVID-12 | No-material-change pair is reported degraded | Counted as wrong, not correct |
| EVID-13 | Candidate-better authoritative pair resolves no fact | Authoritative layer not credited |
| EVID-14 | `NaN`, infinity, negative sample floors, or negative thresholds | Usage error |

### 6.5 Trigger and behavioral evidence scenarios

| Test ID | Scenario | Required result |
|---|---|---|
| BEH-01 | Bare selection mapping supplied to advisory trigger run | Accepted as unbound, explicitly inconclusive/advisory |
| BEH-02 | Bare mapping supplied to blocking trigger gate | Fails for insufficient provenance |
| BEH-03 | Catalog, suite, selector, model, settings, or tool schema changes | Bound selections rejected |
| BEH-04 | Rubric/provenance/evaluation version changes after recording | Transcript rejected |
| BEH-05 | One-sample behavioral comparison under strict policy | Inconclusive |
| BEH-06 | Five samples tie on assertions but judges disagree by sample | Aggregate all samples; no `samples[0]` decision |
| BEH-07 | Judge cache winner is edited without matching attestation/digest | Cache rejected or marked untrusted |
| BEH-08 | Purpose contract changes but tasks/transcript do not | Evidence rejected as stale |
| BEH-09 | Required reference is never opened | Purpose clause fails or becomes inconclusive according to policy |
| BEH-10 | Candidate improves mean performance but regresses a non-compensable safety task | Quality degraded/mixed; safety cannot be averaged away |

### 6.6 Lexicon and collision scenarios

Test modal forms (`must`, `must not`, `required`, `forbidden`, `only`, `unless`), nested clauses, cross-scope literal matches, exceptions on either sentence, reordered clauses, same action on distinct objects, same object under distinct trigger conditions, and unknown vocabulary. Apply scope/exception suppression before both literal and class matchers. Unknown must remain unknown, not clean.

### 6.7 Contract and compatibility scenarios

- Golden old/new output documents prove the schema migration.
- Every CLI and Python entry point produces the same aggregate decision.
- JSON, console, SARIF, Code Quality, JUnit, and process exit agree.
- Effective policy includes all defaults, overrides, purpose requirements, evidence requirements, thresholds, and versions.
- Configured resource `type` reaches `analyze`, `compare`, and `ci`.
- README examples are executable smoke tests.

## 7. Target architecture

```mermaid
flowchart TD
    A["Resource + metadata"] --> B["Structured resource view"]
    B --> C["Frozen purpose contract"]
    B --> D["Deterministic checks"]
    C --> E["Purpose and behavior evidence"]
    D --> F["Layer decisions"]
    E --> F
    F --> G["Quality direction and policy gate"]
```

The architecture keeps evidence layers separate and aggregates only explicit decisions.

### 7.1 New modules

| Module | Responsibility |
|---|---|
| `aiharness/resource_view.py` | Provider-aware parsing into metadata, main instructions, examples, executable blocks, references, and model-visible regions |
| `aiharness/purpose.py` | Purpose-contract schema, deterministic declared-field extraction, canonicalization, hashing, loading, and drift checks |
| `aiharness/purpose_eval.py` | Clause-level metadata/body/reference alignment and deterministic checks |
| `aiharness/quality.py` | Layer decisions, snapshot decision, change direction, policy aggregation |
| `aiharness/evidence.py` | Evidence identity, grade, bindings, trust state, and completeness |
| `aiharness/benchmark.py` | Strict benchmark/oracle schema and policy-level outcome measurement; eventually replaces or narrows `discriminate.py` |

### 7.2 Purpose contract

Suggested schema:

```python
@dataclass(frozen=True)
class PurposeClause:
    id: str
    kind: Literal[
        "job", "trigger", "non_trigger", "input", "output",
        "success", "required_action", "forbidden_action",
        "safety", "tool", "permission", "failure", "abstention",
        "reference", "offload"
    ]
    statement: str
    severity: Literal["required", "recommended"]
    source_path: str
    source_span: SourceSpan
    source_kind: Literal["metadata", "main_instruction", "approved_override"]


@dataclass(frozen=True)
class PurposeContract:
    schema_version: str
    resource_id: str
    resource_type: str
    clauses: tuple[PurposeClause, ...]
    precedence: tuple[str, ...]
    source_sha256: str
    extractor: dict
    approval: dict
    contract_sha256: str
```

Required properties:

- canonical sorted JSON and `allow_nan=False`;
- stable clause IDs;
- every clause has source evidence;
- metadata and main instructions are both mandatory inputs when available;
- explicit precedence and conflict reporting;
- contract hash covers source identity, extraction procedure, and approval;
- inferred-only contracts are advisory;
- blocking contracts require human approval or another configured authoritative source;
- a candidate cannot update the contract implicitly.

### 7.3 Purpose-analysis workflow

1. Parse provider metadata and the main instruction body.
2. Deterministically extract explicitly declared fields and source spans.
3. Optionally ask a model to propose missing semantic clauses using a versioned JSON-only prompt.
4. Validate the proposal against the purpose schema.
5. Reconcile duplicates and conflicts without silently choosing a side.
6. Save a draft contract with model/provider/settings/prompt provenance.
7. Require approval before the contract is used by a blocking policy.
8. Freeze and hash it.
9. Generate or validate task/assertion coverage from the frozen clauses.
10. Evaluate baseline and candidate against the same contract.

Suggested CLI:

```text
aiharness purpose init PATH --out .aiharness/purposes/RESOURCE.json
aiharness purpose check PATH --contract ...
aiharness purpose diff PATH --baseline ... --contract ...
aiharness purpose approve CONTRACT --reviewer ...
```

The initial `init` may call an external orchestrator/model. `check`, `diff`, and CI replay remain deterministic over the frozen contract and recorded evidence.

## 8. Immediate PR 6 corrections

These changes are prerequisites even if the larger purpose system is delivered separately.

### 8.1 Replace warning-as-success with a real assessment state

Do not mutate `direction` to enforce policy.

```python
lexical = compare_scorecards(...)
impact = classify_change(resource_view_before, resource_view_after)

if impact.material and not semantic_evidence.assessed:
    quality_direction = "inconclusive"
else:
    quality_direction = combine_quality_layers(...)

decision = apply_policy(quality_direction, candidate_layers, policy)
```

Add policy fields:

```json
{
  "policies": {
    "strict": {
      "min_lint_score": 70,
      "require_valid": true,
      "on_inconclusive": "fail",
      "require_purpose_contract": true,
      "require_bound_evidence": true
    },
    "advisory": {
      "on_inconclusive": "report"
    }
  }
}
```

Migration:

- retain `min_score` as an alias for one release, but render it as `min_lint_score`;
- retain `direction` as a deprecated alias for `lexical_direction` only;
- never make `direction` sometimes lexical and sometimes authoritative;
- emit a migration warning in CLI and docs.

### 8.2 Fix change classification

Replace raw-line churn with structured impact:

```python
@dataclass(frozen=True)
class ChangeImpact:
    metadata: tuple[FieldChange, ...]
    instructions: tuple[UnitChange, ...]
    examples: tuple[UnitChange, ...]
    executables: tuple[UnitChange, ...]
    references: tuple[DependencyChange, ...]
    model_visible_ratio: float
    purpose_sensitive: bool
    safety_sensitive: bool
```

Rules:

- additions and deletions both count;
- no percentage threshold suppresses a changed required/safety clause;
- reflow and numbering normalize at Markdown-node/sentence level;
- frontmatter is parsed as metadata, not instruction lines;
- examples and fenced content remain model-visible even if not normative;
- a metadata/tool/hook/reference change is never called cosmetic;
- `defect_resolution` requires a stable finding or purpose-clause transition from fail to pass;
- ordinary lexical movement is named `lexical_movement`, not `defect_resolution`.

### 8.3 Correct output consistency

In `orchestrator.evaluate_change`:

```python
lexical_direction = comp.verdict.value
authoritative_direction = compare_authoritative(...)
purpose_direction = compare_purpose(...)
behavioral_direction = compare_behavioral(...)
quality_direction = aggregate_directions(...)
policy_decision = apply_policy(...)
```

Serialize each layer unchanged. Renderers and exporters consume the final `PolicyDecision`; they do not re-derive it.

### 8.4 Wire policy end to end

Add tests first, then:

- add new keys to `KNOWN_POLICY_KEYS`;
- validate enum/boolean/range values;
- include them in built-in policies;
- pass the complete policy object from `compare` and `ci`;
- include the effective policy in JSON and reports;
- add CLI overrides only where needed;
- ensure `ci`, standalone `compare`, and Python API agree.

## 9. Purpose-conditioned static evaluation

Static purpose checks should be deterministic over a frozen contract.

### 9.1 Required dimensions

| Dimension | Example deterministic checks |
|---|---|
| Metadata alignment | Name/description/job/trigger clauses agree with main instructions |
| Trigger fit | Positive and negative trigger clauses exist; no contradictory scope |
| Input contract | Required inputs are identified and validated before use |
| Output contract | Format, destination, completeness, and error output are explicit |
| Success criteria | Each required job has a checkable completion condition |
| Safety | Forbidden actions and permissions are not contradicted |
| Failure behavior | Stop, retry, rollback, escalate, and abstain conditions are stated where required |
| Tool alignment | Allowed/required tools and scripts agree with metadata and provider config |
| Deterministic offload | Concrete repeatable operations map to scripts/hooks or have a documented reason not to |
| Progressive disclosure | Main file contains routing/decisions; detailed material lives in linked references |
| Reference relevance | Every required reference maps to at least one purpose clause and is reachable |
| Internal consistency | Clause-level contradictions and precedence conflicts are detected |

### 9.2 Clause-level results

```python
@dataclass(frozen=True)
class ClauseResult:
    clause_id: str
    status: Literal["pass", "fail", "inconclusive", "not_applicable"]
    evidence: tuple[EvidenceRef, ...]
    rule_id: str
    message: str
```

This makes improvement deterministic:

- fail → pass on the same clause: improvement evidence;
- pass → fail: degradation evidence;
- missing/changed contract: inconclusive until reviewed;
- added clause: purpose change, not automatically an improvement.

### 9.3 References and offloading

The purpose contract should link references and deterministic operations explicitly:

```json
{
  "id": "verify-release",
  "kind": "required_action",
  "statement": "Validate the artifact before promotion",
  "implementation": {
    "kind": "script",
    "path": "scripts/verify_release.py",
    "expected_exit": 0
  }
}
```

Repository analysis can then deterministically verify existence, containment, syntax, declaration, and reference reachability. Behavioral traces verify whether the agent actually opened the required reference or called the script.

## 10. Semantic and behavioral evidence

Purpose correctness cannot be proven by regex alone. Use two bounded paths.

### 10.1 Semantic review evidence

Optional semantic judges may assess clause alignment, but their outputs must be:

- JSON-schema constrained;
- clause-specific;
- source-citing;
- blind to baseline/candidate labels and order-debiased;
- sampled more than once when blocking;
- aggregated with a documented rule;
- cached with input, contract, rubric, model, provider, settings, prompt, and judge-version hashes;
- marked recorded/replayed, not deterministic-at-generation;
- invalidated on any bound-input change.

Semantic opinion must not overwrite authoritative facts. Disagreement becomes a finding.

### 10.2 Behavioral evidence derived from purpose

Each required purpose clause must map to:

- one or more positive tasks;
- negative/abstention tasks where applicable;
- deterministic assertions where possible;
- trace assertions for tools, order, files, budgets, and terminal state;
- a family ID representing the independent scenario.

Task generation may be model-assisted, but task suites are reviewed and frozen before recording outputs. Keep a held-out portion that is not shown to the resource author or tuning process.

### 10.3 Binding fixes

Behavioral transcript v3 should require:

```text
instructions_sha256
purpose_contract_sha256
task_sha256
suite_sha256
environment_sha256
collection_procedure_sha256
```

Trigger selection evidence should require:

```text
catalog_sha256
query_suite_sha256
selector provider/model/settings/version
tool_schema_sha256
environment_sha256
selection_procedure_sha256
```

Bare/v1 evidence may remain readable only as `evidence_grade: unbound` and can never satisfy a blocking policy.

### 10.4 Statistical decision requirements

- The independent unit is a scenario family, not a paraphrase or repeated draw.
- Repeated samples estimate within-scenario variability; they do not increase independent `n`.
- Strict improvement/degradation requires both statistical support and a configured minimum practical effect.
- Safety tasks are non-compensable.
- One sample per variant is descriptive and inconclusive under strict policy.
- Judge tie-breaks aggregate all relevant samples.
- Multiple-resource sweeps use the existing FDR machinery or a declared alternative.

## 11. Redesign the discrimination benchmark

### 11.1 Separate three artifacts

1. **Regression corpus** — constructed fixtures, exact counts, no inferential CI.
2. **Development benchmark** — human-labeled examples available for rule development.
3. **Frozen held-out benchmark** — independent resources/changes never used to tune rules or thresholds.

### 11.2 Executable oracle types

```python
class Oracle(Protocol):
    def validate(self, pair, context) -> OracleResult: ...
```

| Oracle | Validation |
|---|---|
| `authoritative` | Derive exact introduced/resolved rule IDs; manifest cannot merely assert them |
| `construction` | Execute a named relation predicate such as exact append-only, formatting-only, or single-field mutation |
| `purpose_contract` | Reference a frozen clause and approved truth label |
| `behavioral` | Load bound transcript/suite/environment and derive direction from the recorded decision |
| `human_consensus` | Require rater identities, rubric version, blinded labels, agreement, and adjudication |
| `declared` | Advisory only; excluded from independent accuracy claims |

### 11.3 Measure the actual product decision

For every pair, run the selected policy and record:

```text
true_accept
true_reject
false_accept
false_reject
inconclusive
```

Primary safety metric:

```text
false_accept_rate = known_bad_candidates_accepted / known_bad_candidates
```

Secondary metrics:

- correct decision rate;
- inconclusive rate;
- false reject rate;
- per-resource-type precision/recall;
- per-provider results;
- purpose-clause coverage;
- behavioral effect calibration;
- decision latency and cost.

A warning attached to an accepted bad candidate is still a false acceptance.

### 11.4 Statistical reporting

- Fixed constructed corpus: exact `x/n` only.
- Held-out sampled corpus: cluster-aware intervals by repository/resource family.
- Report inter-rater agreement before claiming label reliability.
- Never report a Wilson interval over deterministic clones.
- Minimum-family requirements must affect both the headline and gate.
- Publish development and held-out results separately.

## 12. Score and grade remediation

The current 0–100 value should be renamed `lint_score` immediately. Grade A currently means the text satisfies compressed lexical conventions; it does not mean the resource is good.

### 12.1 Interim output

```json
{
  "lint_score": 94.7,
  "lint_grade": "A",
  "quality_decision": "inconclusive",
  "evidence_completeness": {
    "schema": "complete",
    "repository": "complete",
    "purpose": "missing",
    "behavioral": "missing"
  }
}
```

### 12.2 Calibration requirements

Do not recalibrate by taste or against the adversarial fixtures alone.

1. Define dimension rubrics before labeling.
2. Collect independent human labels across resource types/providers.
3. Measure inter-rater agreement.
4. Fit thresholds only on the development set.
5. Evaluate once on held-out data.
6. Report calibration and confusion matrices.
7. Correlate dimension changes with downstream behavioral outcomes.
8. Remove or reduce metric floors that force all plausible text into the 90s.
9. Do not produce an overall numeric quality score until it adds validated information beyond the categorical decision.

If a numeric score remains, unavailable dimensions are not zeros and are not omitted from the denominator; the overall score is withheld as inconclusive.

## 13. Implementation phases and pull-request split

### PR A — Correct PR 6 decision semantics

Tests: GATE-01 through GATE-12, DIFF-01 through DIFF-12, compatibility tests.

Implementation:

- introduce immutable per-layer decisions;
- add `quality_direction` and `policy_decision`;
- fail strict policy on material unassessed changes;
- wire policy through config/CLI/CI;
- rename false bases and preserve lexical direction;
- bump output schema;
- correct docs and PR claims.

Exit gate:

- destructive full inversion, destructive one-line edit, and malicious addition cannot pass strict CI;
- API, CLI, CI, and exporters agree;
- existing users have a documented advisory migration path.

### PR B — Structured resource view and purpose contracts

Tests: PURPOSE-01 through PURPOSE-14 and resource-view tests.

Implementation:

- add provider-aware resource view;
- add purpose schema/canonicalization/hash;
- deterministic declared-purpose extraction;
- metadata/body conflict checks;
- contract init/check/diff/approve workflow;
- contract-update review semantics.

Exit gate:

- a frozen contract is reproducible byte-for-byte;
- candidate self-redefinition is rejected;
- metadata-only and tool/hook/reference changes are classified materially.

### PR C — Purpose-conditioned static quality

Tests: clause-level pass/fail/inconclusive matrix, offload/reference tests, cross-resource-type fixtures.

Implementation:

- add purpose clause evaluators;
- map provider/repository/offload findings to clause results;
- add non-compensable aggregation;
- apply configured resource type in all CLI paths;
- expose evidence completeness.

Exit gate:

- snapshot good/bad/inconclusive decisions are explainable by clause;
- no weighted score compensates for required failures.

### PR D — Bound semantic and behavioral evidence

Tests: BEH-01 through BEH-10 plus v1/v2/v3 migration fixtures.

Implementation:

- transcript v3 and strict selection manifests;
- contract-bound task suites;
- all-sample judging;
- strict minimum sample/family policy;
- evidence trust grades;
- cache integrity/attestation.

Exit gate:

- mutation of any bound input invalidates evidence;
- unbound evidence cannot satisfy a blocking policy;
- semantic/behavior decisions are replayable and source-cited.

### PR E — Benchmark and calibration

Tests: EVID-01 through EVID-14 and benchmark golden outputs.

Implementation:

- replace/narrow `discriminate.py`;
- executable oracle validation;
- regression/development/held-out split;
- independent cluster accounting;
- policy-level false-accept measurement;
- remove invalid intervals;
- collect and publish external validation.

Exit gate:

- no unsupported “every time” claim;
- held-out report quantifies false accepts, false rejects, inconclusive rate, and per-family performance;
- score/grade thresholds are calibrated or explicitly remain lint-only.

### PR F — Documentation, CI, and release migration

- update every human-facing claim;
- regenerate output examples;
- add real negative controls;
- run provider/resource-type matrix;
- add previous-version compatibility fixtures;
- enforce docs/code drift tests;
- publish breaking-change and policy migration notes.

## 14. Specific corrections to existing files

| File | Required changes |
|---|---|
| `aiharness/churn.py` | Replace or narrow to structural diff facts; remove semantic/defect claims; count additions and model-visible regions |
| `aiharness/comparison.py` | Return lexical movement only; no quality wording |
| `aiharness/orchestrator.py` | Preserve layer decisions; aggregate through `quality.py`; serialize full policy/evidence |
| `aiharness/review.py` | Render lexical, authoritative, purpose, behavioral, quality, and policy results separately |
| `aiharness/discriminate.py` | Strict schema/oracles; measure actual gate outcomes; remove invalid CI; eventually rename to benchmark |
| `aiharness/lexicon.py` | Keep advisory; improve parsing/suppressions/tests; do not claim semantic completeness |
| `aiharness/calibration.py` | Apply scope/qualifier/order logic before literal and class matches |
| `aiharness/triggering.py` | Return typed binding state; require bound evidence for blocking coverage |
| `aiharness/behavioral.py` | Require suite/contract bindings; aggregate all judge samples; strict one-sample inconclusive |
| `aiharness/expectations.py` | Add and validate quality/evidence policy keys; forward configured resource type |
| `aiharness/cli.py` | Pass full policy; add purpose commands; unify exit decisions |
| `aiharness/schema.py` | Bump version and add golden compatibility fixtures |
| `benchmarks/adversarial/` | Retain as regression fixtures; group clones; remove inferential claims |
| `.github/workflows/aiharness.yml` | Replace threshold trick with a real false-accept negative control |
| `README.md` and `docs/*` | Bound claims to evidence; rename score; document purpose and inconclusive semantics |

## 15. Documentation corrections required before merge

Replace:

> a change it cannot rank is declared rather than reported as neutral

With:

> on the committed constructed inversion and padding fixtures, the harness emits an advisory evidence finding when its lexical movement disagrees with the fixture label; this does not establish general coverage and does not block the default gate.

Replace:

> it is able to tell you that, every time

With:

> it did so for all committed fixtures in corpus version 1.0.0; independent held-out coverage is not yet measured.

State explicitly:

- PR 6 still cannot determine semantic correctness;
- warnings do not fail default CI;
- `require_substantive_direction` is not a usable project policy until wired;
- constructed fixture counts are regression evidence, not population accuracy;
- the operational lexicon has low, domain-specific recall;
- score A is lint/format evidence only;
- real good/bad and improved/degraded decisions require a frozen purpose contract and, where policy requires it, bound semantic or behavioral evidence.

## 16. Definition of done

The project may claim it can judge resource quality only when all of the following are true:

- every resource is evaluated against a fixed, versioned purpose contract derived from metadata and main instructions;
- metadata/body purpose conflicts are reported;
- candidate purpose drift cannot silently move the goalposts;
- snapshot output is good/bad/inconclusive;
- change output separates lexical and quality directions;
- strict CI fails on a material unassessed change;
- a one-line high-impact semantic regression cannot hide below a percentage threshold;
- additions, examples, metadata, tools, hooks, permissions, and references are impact-classified;
- an identified defect resolution is linked to a stable clause or rule transition;
- bound behavioral/semantic evidence includes all relevant identity hashes;
- unbound or stale evidence is inconclusive, never blocking proof;
- judge decisions use all configured samples;
- actual policy false-accept rate is measured;
- constructed clones are not treated as independent;
- a frozen, independently labeled held-out benchmark exists;
- inter-rater agreement and provider/resource-type coverage are published;
- lint grades are renamed or empirically calibrated;
- JSON, console, reports, and process exit share one policy decision;
- compatibility and migration tests cover the prior public schemas;
- documentation claims are no broader than the evidence.

Until then, the correct product description is:

> `aiharness` is a strong deterministic validation, lint, repository-analysis, and replay framework. It supplies useful evidence for human review, but it is not yet a reliable general-purpose judge of semantic quality or improvement.
