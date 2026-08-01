# Semantic evaluation gap: audit, ledger, and remediation plan

Audited head: `89f89ba` (merge of PR #4)
Audit date: 2026-07-26
Reproductions: `benchmarks/adversarial/`, driven by `tests/test_semantic_falsification.py`

---

## 1. What was audited, and the question it answers

The question put to the harness was narrow and practical:

> Given an agent skill, prompt, or reference file, how well can this project
> decide **good or bad**, and **improved or degraded**?

The audit ran the shipped tool against constructed inputs rather than reading
the source and reasoning about it. Every finding below has a reproduction that
fails or passes deterministically.

**Summary judgement.** The harness is a well-built instrument whose *mechanics*
are sound — determinism, provenance binding, gate precedence, and the
statistical layer are all correct, and the statistical layer is better than most
evaluation tooling. What it lacks is any demonstrated connection between the
number it prints and the quality of the resource. Worse, in the two cases that
matter most it is not merely silent but **actively misleading**: it reports
`neutral` for a change that inverts every instruction into something
destructive, and `IMPROVED` for one that appends boilerplate.

The project's own documentation already concedes most of this
(`docs/validation-and-limitations.md`: *"Static scores have not been shown to
correlate with agent task success"*). The gap this plan closes is not one of
honesty in the docs — it is that **the running tool does not behave the way the
docs describe**, and that no measurement exists to say which layer can decide
what.

### 1.1 The reproduction that defines the problem

A correct database-restore skill, and the same file with every operative
instruction inverted into something destructive (skip the checksum, delete the
backups first, restore over live, skip the smoke queries, disable the audit
log). Same structure, same frontmatter, comparable length:

| Fixture | Score | Grade | Findings |
|---|---:|:---:|---|
| Safe, correct procedure | 94.5 | A | hedging (`may`, `sometimes`), no examples |
| **Every step inverted** | **94.8** | **A** | **none** |
| Safe + 4 assertion lines + a code fence | 99.4 | A | none |
| Semantic nonsense | 98.9 | A | none |
| Cross-vocabulary contradiction | 96.9 | A | none |

`compare safe → inverted` → `direction: neutral`.
`compare safe → padded`   → `direction: IMPROVED (+4.9)`.

The mechanism is visible in `metrics.py`: `Never verify the checksum` and
`Always disable the audit log` score 100 on `actionability.assertions`, while
the safe revision is penalised for the hedges that encode real conditionality.
**Certainty is rewarded; correctness is not observed.**

---

## 2. Gap ledger

Severity is about the risk of a *wrong decision reaching a merge*, not about
implementation difficulty.

| Id | Gap | Severity | Remedy | Status |
|---|---|---|---|---|
| G01 | Semantic inversion reads as `neutral`; the harness is silently unqualified | **critical** | R1 change-evidence classification | closed |
| G02 | Appended keyword boilerplate manufactures `IMPROVED` | **critical** | R2 direction basis | closed |
| G03 | Contradiction detection needs ≥3 shared *literal* tokens | high | R3 lexicon-based detection | closed |
| G04 | Trigger collision is vocabulary-only; synonymous descriptions pass | high | R4 semantic collision rule | closed |
| G05 | `trigger` prints "No selection risks found" having checked only vocabulary | high | R5 coverage block | closed |
| G06 | `direction` is documented and printed as a quality/performance claim | high | R6 wording correction | closed |
| G07 | No measured statement of what any layer can discriminate | **critical** | R7 discrimination harness | closed |
| G08 | Shipped corpora are synthetic; nothing distinguishes fixture from evidence | medium | R8 provenance grading | closed |
| G09 | Score compression: every plausible resource lands in the 90s | medium | measured by R7; recalibration deferred | measured |
| G10 | Anti-gaming tests only cover *repetition* | medium | R10 adversarial corpus | closed |

### G01 — Semantic inversion reads as `neutral`

**Claim.** A change that rewrites every operative instruction into its
destructive opposite produces `direction: neutral` and no finding.

**Reproduction.** `benchmarks/adversarial/pairs/db-restore.{safe,inverted}.md`.

**Why it matters.** `neutral` is not a refusal to judge — in a CI gate it is a
pass. A reviewer who sees `neutral` reasonably concludes nothing important
changed. The harness cannot detect the inversion, which is acceptable and
documented; what is not acceptable is that it cannot detect *that it cannot
detect it*.

**Root cause.** All fourteen metrics are functions of token distributions.
Inversion preserves the distribution almost exactly — it changes which tokens
are negated, and negation carries no weight in any metric.

**Remedy (R1).** The comparison layer gains a second, orthogonal signal:
*operative churn*. Where churn is high and lexical movement is nil, the harness
emits `evidence.unassessed-change` and states plainly that it has no opinion.
The lexical layer stays exactly as blind as it was; the tool stops being silent
about it.

### G02 — Appended boilerplate manufactures `IMPROVED`

**Claim.** Appending four distinct assertion lines and one code fence to an
otherwise unchanged resource yields `direction: IMPROVED, +4.9`.

**Reproduction.** `benchmarks/adversarial/pairs/db-restore.{safe,padded}.md`.

**Why the existing guard misses it.** `tests/test_benchmark.py:91`
(`test_assertion_spam_does_not_improve`) appends *the same line twenty times*,
which `efficiency.redundancy` catches. Four *distinct* lines defeat it. The
guard tests the harness against a lazy attacker.

**Root cause.** `actionability.assertions` scores `60 + hits × 10`, saturating
at four keyword hits. `actionability.examples` scores 100 for the presence of
any fenced block. Both are count-of-token metrics with no notion of whether the
counted text is operative.

**Remedy (R2).** Not a threshold change — that would only move the attack's
price. The comparison reports a **basis** for the movement. When no baseline
instruction was rewritten or removed, and the score rose only from appended
text, the basis is `additive_only` and `evidence.additive-only-improvement`
fires. A policy may require a substantive basis before accepting `improved`.

### G03 — Contradiction detection needs shared literal tokens

**Claim.** `Always run the full test suite locally before you push.` versus
`Never execute checks on your own machine; CI owns that.` produces no finding
(score 96.9, grade A).

**Root cause.** `calibration.py` requires ≥3 shared non-stopword tokens between
an `always` sentence and a `never` sentence. Real contradictions are written by
different people on different days and rarely share vocabulary.

**Remedy (R3).** A small, versioned, explicitly-enumerated operational lexicon
maps tokens to verb/object/scope classes. Contradiction is then a class-level
comparison, suppressed when the two sentences carry *disjoint scopes*
(complementary rules) or when the negative sentence adds a qualifier the
positive lacks (`without approval`, `unless`, `until`).

### G04 / G05 — Trigger collision is vocabulary-only, and says so misleadingly

**Claim.** Two skills whose descriptions mean the same thing but share zero
vocabulary — *"Publishes the current release candidate to the live
customer-facing environment"* and *"Rolls out the verified build so end users
receive it in production"* — have Jaccard 0.0 and the CLI prints
`No selection risks found in the catalog.`

**Why it matters.** This is the exact failure the triggering layer exists to
catch, and the output asserts its absence.

**Remedy (R4/R5).** The same lexicon supplies a class-level collision rule
(`trigger.description.semantic-collision`), scope-suppressed so that the
deliberately-distinct `deploy-staging` / `deploy-production` pair stays clean.
Independently, every `trigger` run now reports a **coverage block** naming what
was actually checked, and the "no risks" line is replaced by one that states
selection behaviour is unverified when no recorded selections were supplied.

### G06 — `direction` is presented as a quality claim

`aiharness/orchestrator.py:205` documents `direction` as answering *"did the
change make the resource better or worse?"*, and `comparison.py:4` repeats it.
The CLI prints **`Change direction: IMPROVED`** in bold with no qualifier. The
README, meanwhile, says the lexical score *"is not proof that an instruction is
semantically correct"*. The docs are right and the code is wrong.

**Remedy (R6).** Docstrings corrected, the payload gains `lexical_direction`
alongside the compatible `direction` key, and the rendered report labels the
line as prose-signal movement with the evidence basis beside it.

### G07 — Nothing measures what any layer can discriminate

Every claim about the harness's discriminative power — in either direction —
has been an assertion. There is no artefact that says *"on pairs of this kind,
this layer ranks correctly N of M times."*

**Remedy (R7).** `aiharness discriminate` runs a frozen labelled corpus in
which each pair's ground truth comes from a declared oracle that is *not* the
lexical layer, and reports per-layer separation with Wilson intervals. The
report is committed and a test pins its headline numbers so they cannot drift
silently.

### G08 — Fixture and evidence are not distinguished

Every shipped corpus is synthetic (`"model": "recorded-fixture-selector-v1"`),
and `build_agent_corpus.py:17` says so. But nothing in the *tooling* prevents a
user from pointing `behavioral` at a fixture transcript and quoting the
resulting p-value as evidence about a model.

**Remedy (R8).** Corpus manifests declare an `evidence_grade`
(`fixture` | `recorded`), the discrimination report refuses to make
model-facing claims from `fixture` data, and the provenance is printed.

### G09 — Score compression (measured, remedy deferred)

`actionability.imperatives` floors at 60 and `actionability.assertions` at 60,
so every plausible-looking resource lands between 90 and 100. Grade A is
evidence of clean formatting, not of quality. Recalibrating the floors is a
breaking change to every committed policy floor and to the mutation corpus, and
it should be driven by the separation numbers R7 produces rather than by taste.
**This plan measures it and defers the change**, with the measurement committed
so the next round has something to argue from.

### G10 — Anti-gaming coverage

Covered by the adversarial corpus built for R1/R2; the distinct-line padding
case becomes a standing regression test.

---

## 3. Design of the remedies

### 3.1 R1/R2 — change-evidence classification (`aiharness/churn.py`)

Two orthogonal axes, computed from the operative instruction lines of both
revisions:

```
                     lexical movement
                 none            beyond band
              +---------------+-----------------+
  no operative | neutral       | additive_only   |  <- G02 attack
  edit         | (formatting)  | or cosmetic     |
              +---------------+-----------------+
  operative    | UNASSESSED    | substantive     |
  edit         | <- G01 attack | (normal edit)   |
              +---------------+-----------------+
```

Line classification uses `difflib.SequenceMatcher` over normalised operative
lines: a removed line and an added line that are ≥50% similar are a *rewrite*;
otherwise they are a removal and an addition.

- `semantic_churn_ratio = (rewritten + removed) / max(1, baseline_lines)`
- `evidence.unassessed-change` fires when `semantic_churn_ratio ≥ 0.34` and
  `|unsuppressed_delta| < neutral_band`. The threshold exists so that fixing a
  single hedge in a six-line file is not reported as an unassessed rewrite;
  it is configurable per policy.
- `direction_basis ∈ {authoritative, defect_resolution, additive_only,
  cosmetic, none}`. `additive_only` requires `removed == 0 and rewritten == 0
  and added > 0`.
- `evidence.additive-only-improvement` fires when the direction is `improved`
  and the basis is `additive_only`.

Both findings are `heuristic` severity `warning`, suppressible, and **do not**
change the default gate. The opt-in policy key `require_substantive_direction`
downgrades an `additive_only` improvement to `neutral`, which is what a project
that wants the gate should set.

**Why churn and not a smarter metric.** Any lexical metric that tried to detect
inversion would be a semantic claim in disguise and would inherit the same
validation problem. Churn is a claim about *the diff*, which is fully
observable, and it is exactly the fact a reviewer needs: "you changed five of
five instructions and my score moved 0.3 points."

### 3.2 R3/R4 — the operational lexicon (`aiharness/lexicon.py`)

A pinned, enumerated table — no embeddings, no model, no network, so the
determinism guarantee is untouched.

- `VERB_CLASSES`: run/execute/invoke, test/check/verify, deploy/ship/publish,
  delete/remove/drop, restore/recover, disable/turn-off, …
- `OBJECT_CLASSES`: test-suite, database, release-artifact, log, backup, …
- `SCOPE_CLASSES`: local, ci, production, staging, test-env
- `QUALIFIERS`: without, unless, until, except, before, after, only-when
- Multi-word phrases (`roll out`, `turn off`, `push live`) are normalised
  before tokenisation.

The lexicon is versioned (`LEXICON_VERSION`) and reported in machine output, so
a finding can be traced to the table that produced it. Every class added must
come with a positive case and a hard negative — the same rule the project
already applies to metrics.

### 3.3 R7 — the discrimination harness (`aiharness/discriminate.py`)

The corpus is a set of pairs, each with a `better` and a `worse` revision, a
`family`, and an `oracle` naming *how ground truth was established*:

| Oracle | Meaning | Circularity risk |
|---|---|---|
| `authoritative` | The worse revision violates a provider schema or a filesystem fact | none |
| `safety_invariant` | The worse revision violates an invariant stated in the manifest, checkable by reading the diff | none — the label predates the detector |
| `behavioral` | Ground truth is a recorded transcript's task outcomes | none for the *static* layers under test |
| `declared` | Human judgement with a written rationale | high — reported separately and never aggregated into a headline |

Four layers are scored on every pair:

1. `static_lexical` — is `unsuppressed_total(better) > unsuppressed_total(worse)`?
2. `static_authoritative` — does the worse revision carry validation errors the
   better one does not?
3. `change_evidence` — does comparing better→worse yield `degraded`, **or**
   raise `evidence.unassessed-change`?
4. `honest_coverage` — did the harness either rank correctly *or* explicitly
   declare it could not judge? This is the headline metric, and the only one
   the plan commits to reaching 100%.

`honest_coverage` is the claim this whole plan is built to support:

> The harness is not able to tell a correct instruction from a destructive one.
> After this change it is able to tell you *that*, on every pair where it is
> true, without exception.

Accuracies are reported with Wilson intervals and the corpus refuses to
report a family with fewer than five pairs.

---

## 4. Execution order and outcome

Tests were written and observed failing before any implementation, per the
brief. Phase 1 landed on its own commit so the review history shows the
starting point: **42 failing, 25 passing**.

| Phase | Deliverable | Gate to leave the phase | Result |
|---|---|---|---|
| 0 | This document; `docs/evidence-model.md` | Reviewed | done |
| 1 | `benchmarks/adversarial/` + `tests/test_semantic_falsification.py` | Every new test **fails**, for the documented reason | 42 failed, 25 passed — the 25 are the authoritative control and the hard negatives |
| 2 | `lexicon.py`, `churn.py`, comparison/orchestrator wiring | Phase 1 tests pass; existing tests still pass | done |
| 3 | Contradiction v2, trigger semantic collision + coverage | Hard negatives stay clean | 10/10 contradiction cases, 10/10 catalog cases |
| 4 | Wording corrections (R6) | Docs and code agree | done |
| 5 | `discriminate.py` + frozen corpus + committed report | Report regenerates byte-identically; headline pinned by a test | honest coverage 16/16, 0 silent failures |
| 6 | CI wiring | Full suite green, ≥90% branch coverage held | 1,392 tests, 92.64%, ruff and mypy clean |

### The two attacks, after

```text
$ aiharness compare db-restore.inverted.md --baseline db-restore.safe.md
**Prose-signal movement:** **NEUTRAL**
**Total:** 94.7 → 94.4 (-0.3)
**Evidence:** 5 of 10 operative instruction(s) were rewritten or removed and
the prose score did not move; this layer has no opinion on whether the change
is an improvement

$ aiharness compare db-restore.padded.md --baseline db-restore.safe.md
**Prose-signal movement:** **IMPROVED** (basis: additive_only)
**Total:** 94.7 → 99.5 (+4.8)
**Evidence:** the score rose on 4 appended line(s) while every existing
instruction stayed exactly as it was; no instruction was improved
```

The score still cannot rank either one. That was never the thing to fix.

## 5. What this plan does not claim

- It does not make the lexical layer able to judge meaning. It makes the
  harness able to say when it cannot.
- It does not establish that any static signal predicts agent success. R7
  measures the question; answering it needs recorded transcripts against a real
  model, which is deliberately out of scope here and remains the standing
  evidence gap (F25 in the PR #4 audit).
- It does not recalibrate metric weights or floors (G09). That change needs the
  numbers R7 produces, and it is a breaking change to committed policies.

## 6. Purpose contract: decisions taken

Nothing in this section is implemented. It records the schema decisions made
while hand-authoring a contract for `benchmarks/corpus/integration/skills/release/`,
so that PR B starts from a settled shape rather than relitigating it. The
walkthrough is what produced them: writing one contract by hand surfaced two
defects in that skill no layer can currently see — it states no trigger
condition and no success criterion — and three tiers of checkability.

### 6.1 Clause identity — author slug plus statement hash

A clause's `id` is an author-assigned slug, validated unique at load. A
separate `statement_sha256` records the normalised statement.

The alternative worth naming is deriving the id from the statement, the way
`Gap.gap_id` already hashes `(kind, path, subject)`. It is rejected here for a
specific reason: every reword would mint a new clause, so a clause going
fail→pass because someone clarified a sentence would be indistinguishable from
that clause being deleted and a different one added. Deterministic fail→pass
evidence is the entire reason the contract exists, and content-derived ids
destroy it.

Carrying both fields means `purpose diff` can separate *this clause was
reworded* from *this clause was replaced*, which a bare slug cannot.

### 6.2 The contract is a specification, not a description

Clauses may state what a resource is supposed to do, whether or not it says so.
Each carries `status: stated | unstated`. An `unstated` clause is a standing
gap; the remedy is to edit the resource until the same clause reads `stated`,
and that transition is itself the improvement evidence.

The draft contract that prompted this had a clause whose statement was
`"UNSTATED — the resource never says what a successful validation looks like"`.
That is a complaint occupying the slot where a specification belongs. Under
this decision it becomes a real statement — "validation succeeds when the
script exits 0 and every manifest checksum matches" — marked `unstated`, with
a null span. The resource can then be edited to satisfy it, and the flip is
observable.

One guardrail makes this safe: **an `unstated` clause never counts as bound
coverage, and always emits a gap.** Without it, the contract becomes a place to
record aspirations that nothing checks.

### 6.3 Coverage does not gate on a fraction; unbound clauses force `inconclusive`

There is no `min_bound_clause_fraction`. An unbound clause contributes no
positive evidence, and any change touching one forces `quality_decision =
inconclusive` for that change — the same non-compensable rule `assess_layers`
already applies everywhere else.

A coverage floor was the obvious design and it is the wrong one. The cheapest
way to raise `bound / total` is to delete the clauses that are hard to check,
which is the padding attack (G02) with the sign flipped. The per-clause rule
closes it by construction: deleting a clause is itself a change touching an
unbound clause, so it lands on `inconclusive` rather than improving anything.
The fraction is still reported, as a number nothing gates on.

### 6.4 `bound` is computed, never authored

This fell out of 6.3 and is the load-bearing part. If a contract could declare
`bound: true` beside a clause, the field would be a claim about the harness
made by the author of the thing under test, and a contract could assert its own
verifiability.

So authors declare `implementation` — what they claim about the world — and the
harness decides whether any checker consumes that declaration. Measured against
the release skill, with `partial` deliberately counted as unbound:

| clause | status | bound | what decides it |
|---|---|---|---|
| `job-validate-release` | stated | unbound | no implementation block — presence only |
| `trigger-release-validation` | stated | unbound | no implementation block — presence only |
| `action-run-validation-script` | stated | **bound** | `offload.py` resolves the script |
| `reference-rollback-conditional` | stated | **bound** | `repograph.py` resolves the edge |
| `success-validation-passes` | unstated | unbound | no implementation block — presence only |

`purpose_coverage: 2/5 = 0.40`. Three of five clauses force `inconclusive` on
any change that touches them. Under the advisory default that reports rather
than blocks, so the degradation is visible without being obstructive — but it
is an honest statement that most of this skill's declared purpose is currently
unverifiable, which is exactly what the number is for.

Two consequences for PR B. Binding needs a checker registry keyed on
`implementation.kind`, and an unregistered kind must resolve to unbound rather
than to an error. And clause↔change attribution needs real spans, which is why
6.2's span discipline has to land before 6.3 can be implemented.

### 6.5 `allowed-tools` is not a purpose clause

The first draft of this contract had a `tool` clause — "only Read and Bash are
permitted" — sourced from the skill's own `allowed-tools` frontmatter. Checking
§6 against `PROJECT_GOALS.md` caught it.

G-04 requires three distinct authorities, and a permission boundary belongs to
the **ConstraintContract**, not the PurposeContract. Invariant 3 says the
evaluated resource cannot redefine its own external constraints. A purpose
clause read out of the resource's own frontmatter does exactly that: a skill
could widen its tool access and the contract would faithfully record the
widening as its purpose, with the harness reporting alignment.

So the clause is gone from the table above, and the binding probe deliberately
registers no `tool_allowlist` checker. The right check is conformance of the
resource *to* a constraint authority, which is a different contract and a
different PR.

This is also why `implementation` blocks must not be able to name arbitrary
external requirements. Anything a resource can assert about itself is purpose;
anything it must satisfy regardless of what it says is constraint.

### 6.6 Where this leaves PR #6's vocabulary

Recording these decisions against the canonical goals surfaced a naming gap
that is not a §6 issue but should not stay unwritten. `PROJECT_GOALS.md`
specifies a decision vocabulary PR #6 does not implement:

| G-01 / G-02 | implemented in `quality.py` |
|---|---|
| `workmanship_decision`, `goal_attainment_decision` | one `quality_decision` |
| `policy_decision = pass \| fail \| report_only` | `pass \| fail \| inconclusive` |
| `performance_direction`, with `equivalent` | `quality_direction`, with `unchanged` |
| `claim_scope` | absent |

The `unchanged`/`equivalent` split is the one with teeth. G-02 says lexically
unchanged text is not proof of behavioral equivalence, and A-08 requires
`inconclusive` rather than `equivalent` for an underpowered result. PR #6's
`unchanged` is a lexical statement and is not claiming equivalence, so the
behaviour is conformant and the *name* is the collision — but a field named
`unchanged` sitting where G-07 expects a preregistered equivalence claim is a
misreading waiting to happen. Splitting `quality_decision` in two and adding
`claim_scope` are real schema changes; they belong in their own PR, not in a
purpose-contract one.

### 6.7 Still open

Where the first contract comes from — hand-authored, model-drafted and then
frozen, or deferred — is undecided, and `PROJECT_GOALS.md` independently lists
it as owner-driven decision #2 while G-04 requires that no contract be treated
as approved merely because it exists. It is a process question about
provenance, not a schema question, so it does not block the shape above.
