# PR #4 Consolidated Audit and Remediation Plan

Repository: `lemmstack/master-craft`  
Pull request: [#4 — Extend aiharness to agent, skill, and trace evaluation](https://github.com/lemmstack/master-craft/pull/4)  
Audited head: `36ac5614809a339195209088f2f0bf5cab5d34af`  
Audit date: 2026-07-26

> **Reviewed and implemented 2026-07-26.** Every code-level finding below was
> independently reproduced against the audited head; see
> [`pr-4-plan-audit.md`](pr-4-plan-audit.md) for the verification record. The
> review corrected seven requirements — three pointed at the wrong code and
> two prescribed remedies the code defeats — added findings F26–F35, and added
> the delivery plan this document lacked. Corrections are marked **[R]**.
>
> **F01–F24 and F26–F35 are now closed in code**, with the reproductions
> converted into `tests/test_review_regressions.py`,
> `tests/test_stats_oracle.py`, `tests/test_trigger_gate.py`, and
> `tests/test_collection_hardening.py`. F25 (external validation) is
> unchanged: it is discharged by collecting evidence, not by writing code, and
> remains the outstanding gap that bounds what this harness may claim.

## Decision

PR #4 is not merge-ready. Treat both submitted `COMMENTED` reviews as blocking:

- [First audit](https://github.com/lemmstack/master-craft/pull/4#pullrequestreview-4781994116)
- [Claude second-opinion audit](https://github.com/lemmstack/master-craft/pull/4#pullrequestreview-4782027344)

The current workflow is green—1,106 tests, 94.44% coverage, Ruff clean, deterministic replay—but it proves repeatability of the current behavior, not correctness of the gate. The implementation can still:

- pass unmeasured requirements;
- replay stale or tampered evidence;
- claim provenance it did not verify;
- reach significance by duplicating one scenario;
- combine a statistical test and effect estimate that answer different questions;
- emit reports whose pass/fail status disagrees with the process exit code;
- accept malformed provider traces as clean completions.

No inline review threads exist; both reviews are top-level review submissions.

## Review reconciliation

Claude correctly refined the first audit's finding 5a: applying the exact binomial calculation to the signs of task-level differences produces a valid exact sign test. The defect is the `McNemar` label and public contract, not that particular p-value. This plan downgrades the mathematical claim but still requires the label and schema to be corrected before merge.

Claude's new findings A and B are confirmed and blocking:

- v2 environment provenance is optional and removable, while the CLI prints the unverified replacement environment as provenance;
- the primary p-value tests task-direction counts, while `decision` takes its direction from mean effect magnitude. These can point in opposite directions.

Claude's finding C and its duplicate-ID observation are included in the merge plan even though the review labeled them follow-ups. The request is to address every finding across all reviews.

## Consolidated finding ledger

| ID | Finding | Source | Disposition |
|---|---|---|---|
| F01 | Missing usage is represented as `passed=True`; partially measured usage makes absent fields look like zero | First review #1 | Blocking |
| F02 | Behavioral recordings are not bound to task input, assertions, rubric, suite order, or suite provenance | First review #2 | Blocking |
| F03 | Trigger selections are a bare editable mapping with no catalog/query/selector/model/environment identity | First review #3 | Blocking |
| F04 | Eight version-string variants are treated as eight independent tasks; zero-width bootstrap CI is marked informative | First review #4 | Blocking |
| F05 | Task-direction exact test is publicly mislabeled as McNemar | First review #5a, corrected by Claude | Contract fix required |
| F06 | Wilcoxon `n > 20` approximation omits tie correction and is excluded from coverage | First review #5b; Claude confirmed | Blocking |
| F07 | Trigger CI step does not gate, scans its own before/after fixtures, and disagrees with JUnit | First review #6; Claude confirmed | Blocking |
| F08 | `discordant_pairs` became `discordant_tasks` without a schema-major bump | First review #7 | Blocking |
| F09 | Generic parser drops malformed data and maps unknown/refusal/truncation states to `complete` | First review #8 | Blocking |
| F10 | Unequal sample counts are silently truncated; graded and binary paths analyze different observations; auto mode uses the maximum count | First review additional | Blocking |
| F11 | Suite, task/query reports, JUnit, SARIF, and process exit can disagree about the same run | First review additional | Blocking |
| F12 | Usage summaries average missing measurements as zeros once any episode reports usage | First review additional | Blocking |
| F13 | All baseline runs precede all candidate runs, confounding provider/time/load drift with the revision | First review additional | Blocking |
| F14 | `SubprocessRunner` inherits the full host environment, including credentials | First review additional | Blocking |
| F15 | `Sandbox` is not a security boundary, is not wired into collection, misses deletions, and can miss same-size/same-timestamp rewrites | First review and Claude C | Blocking |
| F16 | v2 `environment_sha256` is optional/deletable, and suite provenance is not cross-checked against the transcript environment | Claude A | Blocking |
| F17 | Sign-test p-value, mean effect, bootstrap CI, and gate direction use incompatible estimands | Claude B | Blocking |
| F18 | FDR sweep, reference usage, sample-size helper, sandboxing, and cost estimation are documented but unreachable from CLI/CI | Claude C | Blocking for this PR's advertised scope |
| F19 | Duplicate selectable-resource IDs are reported as description collisions instead of identity errors | Claude minor | Blocking |
| F20 | Arbitrary `--alpha` values use a fallback 95% z-score; e.g. an advertised 80% interval is computed as 95%. Alpha/F1/collision ranges are unvalidated | New audit | Blocking |
| F21 | Task/case IDs and inputs are weakly validated; duplicate IDs can reuse or duplicate evidence; selection values and referenced skill IDs are not validated against the catalog | New audit | Blocking |
| F22 | `arguments_contain` accepts non-string expected values that can crash; `files_written` and reference reads use substring path matching and allow false positives | New audit | Blocking |
| F23 | v2 transcripts can use v1 record forms and omit the v2 bindings because version-specific record schemas are not enforced | New audit | Blocking |
| F24 | Transcripts can persist full tool arguments/results and stderr, and collection docs encourage committing them without a redaction or secret-scanning path | New audit | Blocking security requirement |
| F25 | All validation corpora are self-authored; there are no held-out labels, second annotator, downstream-outcome correlation, or provider/runtime matrix | Both reviews | Blocking for production-quality claims |
| F26 | `SubprocessRunner` fabricates `latency_ms` on the timeout, error, and no-usage paths; `Usage.recorded` flips to true and F01's honest skip becomes a measured-zero PASS on token and cost budgets | Review 2026-07-26 | Blocking — defeats the F01 fix |
| F27 | `TriggerScore.precision`/`recall` return `1.0` on a zero denominator, so a selector that never fires passes any precision floor — including the one this plan proposes | Review 2026-07-26 | Blocking — defeats the 5.2 fix |
| F28 | `parse_generic_agent_json` builds `Usage`, `Step`, `ToolCall`, and `Episode` directly, bypassing every `from_dict` validator; negative token counts are accepted and `total_tokens` goes negative | Review 2026-07-26 | Blocking |
| F29 | Collection has no incremental persistence and raises on malformed runner output, contradicting the PR's stated "record failure, do not raise" property; a failure on the last task discards every episode already collected | Review 2026-07-26 | Blocking |
| F30 | `reports_from_behavioral` gates the suite row on `result["direction"]`, a key only the CLI injects, so a library caller's suite row can never fail | Review 2026-07-26 | Blocking (latent) |
| F31 | The n≤20 exact Wilcoxon enumerates 2ⁿ sign assignments (~1.9 s at n=20) inside a merge gate | Review 2026-07-26 | Should fix |
| F32 | `case_outcomes` returns `List[bool]` while documenting that `summarize_paired` consumes it directly; it raises `TypeError`, and the test suite silently re-wraps | Review 2026-07-26 | Should fix |
| F33 | `**/skills/**/*.md` admits a skill's `references/*.md` into the selectable catalog | Review 2026-07-26 | Should fix |
| F34 | The judge tie-break reads only `samples[0]`, deciding a tie from one arbitrary draw of several recorded | Review 2026-07-26 | Should fix |
| F35 | Task win/loss compares mean pass rates with float `>`, so a one-ULP difference decides `wins`/`losses` | Review 2026-07-26 | Should fix |

## Dependency order

**[R]** Corpus re-recording is a long-lead item, not a Phase 6 activity:
mandatory `task_sha256`/`suite_sha256`/`environment_sha256` (Phase 2) and the
replacement scenarios (Phase 6) both invalidate every committed transcript, and
re-recording needs a live model, a runner, a budget, and an owner. It starts
during Phase 1.

```mermaid
flowchart TD
    A["1. Contracts and failing tests"] --> B["2. Provenance and validation"]
    A --> C["3. Grading and statistics"]
    B --> D["4. Runners and triggering"]
    C --> D
    D --> E["5. Fixtures and external validation"]
    E --> F["6. Schema, docs, and CI release gate"]
    A -.->|"long lead: needs a live model"| G["Re-record every corpus"]
    G --> E
```

## Phase 0 — Freeze every defect as a failing regression test

Implement the reproductions before changing behavior. This prevents a broad rewrite from hiding one defect behind another.

### Required tests

1. Budget semantics:
   - no usage plus a declared budget is `skipped/unverified`, not passed;
   - latency-only measurement does not make cost or tokens equal zero;
   - an unverified required budget cannot satisfy a gate;
   - **[R]** a timed-out or errored `SubprocessRunner` episode leaves tokens
     and cost unmeasured rather than zero (F26). The audited head reports
     `terminal=timeout, usage.recorded=True` and passes a 100-token budget
     with `0 token(s) against a limit of 100`.
2. Provenance tampering:
   - changing task input, assertions, rubric, order, or suite provenance invalidates the transcript;
   - deleting `environment_sha256` from a v2 record fails;
   - changing the top-level environment or its digest fails;
   - a v2 transcript using `output`/`samples` instead of `episodes` fails;
   - changing a skill description, query, expected selection, selector, or model invalidates recorded selections.
3. Statistics:
   - the estimand-conflict case. **[R]** It must be pinned against
     `summarize_paired` — the binary path `decision` and the exit code read.
     The same 9×`+0.1`, 1×`−1.0` shape is *not* significant on
     `summarize_paired_graded` (`p=0.0918`), so a test written there passes on
     the audited head and proves nothing. The reproducing construction is ten
     tasks of ten samples: nine going 5/10 → 6/10, one going 10/10 → 0/10,
     yielding `discordant {baseline_only: 1, candidate_only: 9}`, `p=0.021484`,
     `effect=-0.01`, `significant=True` → `decision='baseline'`, exit 1;
   - the tied-rank case above the exact/approximate boundary. **[R]** Pin
     22 tasks at one tied magnitude, 16 improved and 6 regressed: shipped
     `p=0.0642` against a tie-corrected `p=0.0346`. Note the direction — the
     missing correction inflates the variance, so the error is conservative
     and F06 refuses to certify real improvements rather than passing bad
     changes. Rank it below F01/F09/F12/F17 accordingly;
   - zero-variance and single-family task suites mark intervals uninformative;
   - `alpha=0.20` computes an 80% interval with the correct quantile;
   - invalid alpha values fail validation;
   - **[R]** the exact Wilcoxon branch completes within the gate's wall-clock
     budget at n=20 (F31); today it enumerates 2²⁰ sign assignments.
4. Gate/report agreement:
   - bad trigger F1 causes exit `1`, suite failure, and matching JUnit/SARIF status;
   - **[R]** an error-severity catalog finding causes exit `1`. On the audited
     head `trigger.description.empty` emits a failing JUnit case while
     `_cmd_trigger` returns `OK`; only `--min-f1` can make that command
     non-zero;
   - advisory findings do not create a failing report;
   - a behavioral suite that exits `0` cannot emit failing task testcases unless the policy explicitly says task-level regressions gate;
   - **[R]** the suite gate is decided from the gate object, not from a string
     a single caller injects (F30): `reports_from_behavioral` given a
     `run_behavioral_eval` result must be able to fail.
5. Parser and validation:
   - `refusal` maps to `refused`;
   - `max_tokens`, `length`, `content_filter`, `cancelled`, and unknown states never become `complete`;
   - `"false"` is rejected or parsed as false, never truthy by Python coercion;
   - malformed steps/calls/usage/files fail with field-local errors;
   - duplicate task IDs, duplicate case IDs, duplicate skill IDs, unknown selected IDs, and malformed selection values fail;
   - non-string `arguments_contain` values fail at suite load;
   - exact normalized path matching rejects `report.md.bak` for `report.md`.
6. Runner/security:
   - child environment contains only the configured allowlist;
   - same-size rewrites and deletions appear in the workspace diff;
   - redaction removes configured sensitive fields before serialization;
   - **[R]** a runner failure on one task does not discard the episodes
     already collected for the others (F29).

7. **[R]** Triggering metrics:
   - precision and recall on a zero denominator are not `1.0`, and a selector
     that fires nothing cannot pass a precision floor (F27);
   - a skill's `references/*.md` does not enter the selectable catalog (F33).

### Exit criterion

**[R]** Every finding F01–F24 and F26–F35 has at least one test that fails on
the audited head for the expected reason. F25 is external validation and has no
Phase 0 reproduction; it is discharged in Phase 6 alone. The twenty-two
demonstrations in `pr-4-audit-reproductions.py` are the starting point — each
one becomes a test, and the script is deleted when the last one is converted.

## Phase 1 — Define coherent public contracts

Complete this before patching individual call sites.

### 1.1 Check and measurement states

Replace boolean-only assertion results with:

```text
PASS | FAIL | SKIPPED
```

Retain a derived `passed` compatibility field only where necessary, and define it as true only for `PASS`. Add gate policy for unmeasured required checks; default to fail-closed for declared budgets in CI.

Represent usage presence per field. Prefer optional values:

```text
input_tokens: int | null
output_tokens: int | null
total_tokens: int | null
latency_ms: int | null
cost_usd: float | null
```

This preserves a measured zero while distinguishing it from absent data.

**[R] The representation alone does not close F01.** Whatever writes usage must
also stop inventing it. `SubprocessRunner` synthesizes `latency_ms` on three
paths — timeout, non-zero exit, and any parsed episode reporting no usage of
its own — which flips presence to true for every field consumer and turns the
honest skip back into a measured-zero pass. A runner records latency as
measured and leaves tokens and cost null. Paired requirement in 4.2.

**[R] Fail-closed is a breaking change and needs a migration window.** Every
existing suite that declares a budget against a runner reporting no usage goes
green → red on upgrade with no author action. Warn for one minor version with
the rule id in the message so it can be suppressed deliberately, then fail. The
definition of done requires this for every advisory→blocking transition, not
only this one.

### 1.2 One gate-decision object

Introduce one internal `GateDecision` used by CLI exit status and every report renderer:

```text
status: pass | fail | inconclusive | advisory
passed: bool
gate: string | null
reason: string
thresholds: object
```

Render JUnit, SARIF, Code Quality, JSON, and console output from this decision after thresholds are evaluated.

### 1.3 Versioned evidence manifests

Define strict schemas for:

- behavioral task suite;
- transcript v1 and v2 records;
- triggering query suite;
- triggering selection transcript;
- execution environment.

Do not infer a version's required fields from whichever fields happen to be present.

### 1.4 Statistical result contract

Separate these concepts instead of storing them as if interchangeable:

- `task_direction`: candidate wins vs baseline wins, exact sign test;
- `mean_task_effect`: mean per-task score delta and its paired interval;
- `rank_effect`: Wilcoxon signed-rank result;
- `primary_estimand`: the one the configured gate uses;
- `decision`: derived only from the primary estimand's estimate and test.

### Exit criterion

Contract tests and golden JSON fixtures define every state before downstream implementation begins.

## Phase 2 — Make provenance mandatory and tamper-evident

### 2.1 Behavioral suites and transcripts

Add canonical digests:

- `task_sha256`: task ID, input, assertions, and family/cluster ID;
- `suite_sha256`: ordered task digests, rubric, provenance, evaluation procedure version, and collection policy;
- `environment_sha256`: provider, exact model/version, tools, tool-schema digest, sandbox/runtime identity, settings, and collection seed/order.

Requirements:

- every v2 record must contain all three applicable bindings;
- the top-level manifest must contain and validate the same digests;
- suite `provenance.model/settings/provider` must agree with the execution environment;
- v1 remains readable only through the explicit v1 schema;
- v2 accepts only v2 episode records;
- unknown fields are either rejected or explicitly declared forward-compatible;
- duplicate task IDs are fatal;
- identical task inputs require an explicit shared `family_id` and may not increase the independent unit count.

### 2.2 Trigger selection transcripts

Replace the raw mapping with:

```json
{
  "version": 1,
  "catalog_sha256": "...",
  "suite_sha256": "...",
  "selector": {
    "provider": "...",
    "model": "...",
    "settings": {},
    "tool_schema_sha256": "...",
    "seed": 0
  },
  "selections": {
    "case-id": ["skill-id"]
  }
}
```

The catalog digest must include normalized ID, path, name, and description. Reject duplicate catalog IDs, duplicate case IDs, unknown expected/selected IDs, missing cases, and extra selections.

### Exit criterion

Every mutation in the Phase 0 tamper matrix returns usage error `2` before grading starts.

## Phase 3 — Correct grading, parsing, and statistical decisions

### 3.1 Grading

- Exclude `SKIPPED` checks from score denominators.
- Prevent any skipped required check from satisfying `episode_passes`.
- Report measurement coverage by metric and variant.
- Validate every `arguments_contain` value as a supported scalar/string.
- Normalize repository-relative paths and compare path components, not substrings.
- Apply the same exact-path rule to `files_written` and reference usage.

### 3.2 Generic provider parser

Create an explicit normalization layer followed by `Episode.from_dict` validation:

- map only documented aliases;
- map `refusal` to `refused`;
- map token/length/step caps to a non-complete terminal state;
- represent unknown terminal states as `unknown`/`error`, or reject them;
- parse booleans by accepted values rather than `bool(value)`;
- reject malformed step, call, usage, output, and file fields;
- validate non-negative usage — **[R]** the root cause is that the parser
  constructs `Usage`, `Step`, `ToolCall`, and `Episode` directly, so no
  validator runs on the collection path at all (F28). Routing normalization
  output through `Episode.from_dict` fixes the whole class, and no dataclass
  should be constructed from provider data anywhere else;
- preserve successful-run stderr as diagnostic metadata when appropriate.

Provider-specific adapters should own provider-specific stop-reason mappings. The generic adapter must fail safely.

### 3.3 Choose and implement one coherent primary estimand

Recommended policy:

1. Keep the exact sign test as `task_direction_sign_test`; its direction comes from candidate-only vs baseline-only task counts.
2. Use `mean_task_effect` as the default graded-quality gate, tested with a paired task-level randomization/permutation procedure and reported with an interval over the same task-level differences.
3. Require both statistical significance and a configured minimum practical effect before declaring improvement/degradation.
4. Keep Wilcoxon as a secondary robustness result; do not splice its p-value into the mean-effect decision.
5. For clustered task families, resample/test families rather than nominal task IDs.

If the project retains task-direction as the default gate instead, `decision` must follow the sign-test direction and mean effect must remain explicitly secondary.

Additional corrections:

- rename all McNemar-over-rates fields to exact sign-test terminology —
  **[R]** including `docs/behavioral-evaluation.md`, which carries the label in
  three places, and the console line `McNemar p=` in `cli.py`;
- implement correct tied-rank variance or exact dynamic programming above 20
  tasks — **[R]** and use the same dynamic program *below* 20, replacing the
  2ⁿ enumeration rather than sitting beside it (F31);
- remove coverage exclusions from gate-deciding statistical branches;
- compute arbitrary normal quantiles with `statistics.NormalDist().inv_cdf`;
- validate `0 < alpha < 1`, `0 <= min_f1 <= 1`, and `0 <= collision_threshold <= 1`;
- mark intervals uninformative for fewer than two independent families or zero between-unit variance;
- reject unequal sample counts unless a documented missing-data policy is explicitly selected;
- report per-task sample counts rather than one misleading maximum;
- **[R]** compare per-task rates with a tolerance rather than float `>`, so a
  one-ULP difference cannot decide a task's winner (F35);
- **[R]** decide a judge tie-break over all recorded samples, or record in
  `decided_by` that it read one (F34).

### Exit criterion

The primary decision, estimate, interval, and p-value all refer to the same
estimand and cannot disagree by construction.

**[R]** "Cannot disagree" is checkable only against known-good values, and the
package ships no numerical dependency to check against. Commit an oracle
fixture: p-values, intervals, and rank statistics computed once with a
reference implementation and stored as constants, asserted against in CI.
Without it the criterion is reviewed by reading, which is how the current
estimands shipped.

## Phase 4 — Harden collection and execution

### 4.1 Counterbalanced collection

Generate and record a deterministic collection schedule:

- block by task and sample;
- randomize or alternate baseline/candidate order within each block;
- persist seed, actual order, timestamp, provider request ID, model version, and retry count;
- never execute all baseline work before all candidate work;
- **[R]** persist incrementally, so a runner failure part-way through does not
  discard the episodes already collected and paid for (F29). The PR already
  claims this property — "crashing on the first bad task would lose every other
  task's recording" — while `RunnerError` on malformed output does exactly
  that. Either the checkpoint exists or the claim comes out of the PR body.

### 4.2 Process environment

Make the subprocess environment deny-by-default:

- minimal runtime allowlist such as `PATH`, locale, and explicitly configured variables;
- explicit opt-in `inherit_env`;
- block known credential patterns by default;
- do not pass instructions through an environment that is later serialized or logged.

### 4.3 Workspace isolation

Rename the current helper to `WorkspaceCopy` unless real OS/container isolation is added. Wire it into `collect_transcript` when tasks can write files.

Use content hashes and record:

- created files;
- modified files;
- deleted files;
- symlinks and their targets.

Document that a temporary directory alone does not restrict filesystem, process, or network access. For untrusted agents, support an explicit container/process isolation adapter with network policy and resource limits.

### 4.4 Redaction and cost accounting

- Add a redaction hook before transcript serialization.
- Redact secrets from tool arguments, tool results, final output, stderr, and environment-derived metadata.
- Run a secret scanner before `write_transcript`.
- Persist redaction metadata without persisting the secret.
- Wire `estimate_cost` into collection when token fields are measured but cost is absent, recording price-table identity and estimation status.

### Exit criterion

A transcript can be safely reviewed and committed without inheriting host credentials or silently persisting configured secret fixtures.

## Phase 5 — Make triggering and reporting real product features

### 5.1 Catalog scope and identity

- Add include/exclude roots and ignore benchmark fixtures in repository CI.
- Treat duplicate IDs as `trigger.catalog.duplicate-id` errors.
- Validate selected and expected IDs against the active catalog.
- Preserve catalog paths so same-named resources remain distinguishable.
- **[R]** Narrow `_CATALOG_PATTERNS`: `**/skills/**/*.md` admits a skill's own
  `references/*.md`, which is inside the scanned root and genuinely not
  selectable, so include/exclude roots do not cover it (F33).

### 5.2 Real trigger gate

**[R]** `--min-f1` already ships (`cli.py:718`); it is not the missing piece.
What is absent is any way to fail on a catalog error: `trigger.description.empty`
is severity `error`, emits a failing JUnit case and a `trigger.catalog` gate,
and `_cmd_trigger` still returns `OK`. Restate F07 as "the trigger command
cannot fail on catalog errors, and CI exercises neither gate."

Add:

- `--fail-on-severity`;
- `--min-exact-match` — **[R]** and make this the primary floor: it has no
  degenerate branch, whereas precision does;
- optional precision and recall floors, **[R]** but only after defining the
  zero-denominator case. Both currently return `1.0` when nothing fires, so a
  selector that never triggers passes any precision floor (F27);
- versioned cases and selections;
- active-catalog root/exclusion configuration.

Update CI to run the scored post-change catalog with explicit thresholds. A
deliberately bad `before` fixture must fail. **[R]** Today CI passes neither
`--min-f1` nor `--cases`, so the scored half never runs and the static half
cannot fail — the step is decorative on its own repository.

### 5.3 Report consistency

Evaluate policy before calling `_emit_reports`. Use the shared `GateDecision` for:

- process exit;
- suite row;
- task/query rows;
- JUnit failures;
- SARIF/Code Quality severity.

Decide explicitly whether any task regression is a suite gate. If not, task rows must be advisory and cannot make JUnit red while the command exits green.

### 5.4 Wire advertised APIs

Expose or integrate:

- FDR-adjusted multi-comparison sweeps;
- reference-usage analysis;
- query sample-size planning;
- sandbox/workspace collection;
- cost estimation.

If any remains library-only, change the PR description and docs to label it library-only rather than a shipped CLI/CI phase.

### Exit criterion

For every command, console, JSON, JUnit, SARIF, and exit status agree on pass/fail/advisory state.

## Phase 6 — Replace synthetic evidence with defensible validation

### 6.1 Agent corpus

Replace the eight version-number clones with independent scenarios such as:

- clean release;
- rejected push;
- rollback-required deployment;
- missing changelog;
- dirty worktree;
- failing preflight;
- permission failure;
- partial deployment recovery;
- semver-major migration;
- concurrent release conflict.

Assign `family_id` values and count families—not cosmetic task IDs—as independent units.

### 6.2 Trigger corpus

Use held-out queries not written by the description author:

- direct positives;
- paraphrases;
- boundary cases;
- hard negatives;
- multi-skill queries;
- no-skill queries;
- ambiguous queries requiring abstention.

Collect labels from at least two reviewers, record disagreement, and adjudicate before scoring.

### 6.3 External validation

Before broad production-quality claims:

- validate across at least two model providers and multiple current model versions;
- run against real repositories of different sizes and instruction layouts;
- compare harness findings with blinded human review labels;
- measure precision, recall, calibration, inter-rater agreement, and false-gate rate;
- correlate score movement with downstream task success;
- publish known failure modes and confidence bounds.

### Exit criterion

The fixture demonstrates generalization across independent task families, and a held-out report quantifies where the harness is reliable and where it is not.

## Phase 7 — Version schemas, synchronize docs, and harden CI

### 7.1 Versions

- bump machine output to `SCHEMA_VERSION = "2.0.0"` and `/schema/v2`;
- preserve an explicit v1 reader or migration helper;
- bump the rule catalog version for new namespaces/rules;
- keep transcript v2 only if its strict schema is fixed before first release; otherwise publish v3;
- add golden v1/v2 compatibility tests.

### 7.2 Documentation

Correct every claim that currently exceeds implementation:

- budgets are tri-state and fail-closed according to policy;
- v2 environment and suite bindings are mandatory;
- sign test is not labeled McNemar over continuous rates;
- the primary estimand and gate rule are explicit;
- equal sample requirements and family units are enforced;
- workspace copy is not a security sandbox;
- CLI-available vs Python-only capabilities are distinguished;
- transcript sensitivity, redaction, and secret scanning are documented;
- exit-code semantics match every report format.

Update the PR body statistics and capability table after the implementation is final.

### 7.3 CI

Required jobs:

- Python 3.10 through every supported current version, or cap `requires-python`;
- Ruff;
- a real static type checker for the shipped `py.typed` package;
- unit and integration tests;
- statistical oracle tests, including `n > 20`;
- mutation/tamper tests;
- schema golden tests;
- wheel smoke;
- hash-seed determinism;
- scored trigger gate with explicit floors;
- behavioral/agent gate over independent families;
- secret-scanning fixture;
- coverage with no exclusion for gate-deciding branches;
- **[R]** a wall-clock budget on the gate itself, so the statistics cannot
  regress into another exponential branch (F31);
- **[R]** the tamper matrix replayed against the *previous* release's
  fixtures, so a schema change that silently starts accepting old evidence is
  caught by CI rather than by a user.

### Exit criterion

All jobs pass, the bad-control fixtures fail for the intended reasons, and documentation examples reproduce the same statuses as CI.

## [R] Delivery

### This cannot merge as one pull request

Thirty-five findings across seven phases gating one PR is not reviewable, and
the reviewer who reaches Phase 6 will be reading a diff whose Phase 1 contracts
they approved weeks earlier. Split along the dependency graph's own seams:

| PR | Contents | Why it stands alone |
|---|---|---|
| 1 | Phase 0 reproductions + Phase 1 contracts (`GateDecision`, tri-state checks, per-field usage) | the contracts are the interface every later phase is written against |
| 2 | Phase 2 provenance + Phase 3 parsing and statistics | closes every finding that lets a bad change through the gate |
| 3 | Phase 4 collection hardening + Phase 5 triggering and reporting | closes the credential-inheritance and secret-persistence findings |
| 4 | Phase 6 corpora + Phase 7 schema, docs, CI | the evidence claim, which a reader should be able to check last |

PR 2 is the merge gate's correctness and must land before anything describes
the gate as trustworthy.

### The narrower option, and the recommendation

The plan as written has one route: fix everything, then merge. There is a
second, which 5.4 half-proposes without following through — **ship Phases 0–3
as the gate, mark the Phase 4–5 capabilities `experimental` and library-only,
and defer Phase 6.** That turns F18 from a defect into a scope statement and
gets the correctness fixes to users months earlier.

Recommend the narrow route unless transcript collection is already on someone's
critical path. If it is taken, the PR body's capability table must read
`library-only, unstable` beside every Phase 4–5 entry; today it presents them
as shipped phases.

## Suggested commit sequence

1. `test: capture review regressions and tamper cases`
2. `refactor: add tri-state checks, measurement presence, and GateDecision`
3. `fix: bind behavioral and triggering evidence to versioned manifests`
4. `fix: align statistical estimands and correct tied-rank inference`
5. `fix: strictly normalize provider traces and validate identities`
6. `security: isolate collection environment and redact transcripts`
7. `feat: make trigger thresholds, reports, and advertised APIs operational`
8. `test: replace cloned fixtures and add held-out/provider validation`
9. `docs: publish schema v2 and synchronize all claims`
10. `ci: enable complete compatibility, oracle, and real gate matrix`

Keep each commit independently testable and reference the finding IDs it closes.

## Definition of done

PR #4 may be re-reviewed only when:

- **[R]** F01–F35 are mapped to code/tests/docs in the PR description;
- every Phase 0 reproduction passes after the fix and fails on the audited head;
- **[R]** `pr-4-audit-reproductions.py` has been fully converted into tests and
  deleted;
- **[R]** no check moves from advisory to blocking without a documented
  migration window;
- **[R]** every new gate ships with a bad-control fixture that fails for the
  intended reason;
- no v2 evidence can be replayed after relevant task, catalog, selector, model, tool, runtime, or environment mutation;
- unmeasured requirements cannot produce a passing gate;
- the primary statistical decision uses one coherent estimand;
- task families, not cosmetic duplicates, determine inferential sample size;
- command exit and every report format agree;
- malformed/refused/truncated provider traces cannot become clean completions;
- collection does not inherit credentials or persist secrets by default;
- every advertised phase is reachable from the product or explicitly scoped as Python-only;
- schema and rule-catalog versions match their compatibility contracts;
- held-out validation quantifies accuracy and limitations.

