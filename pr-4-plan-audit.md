# Audit of the PR #4 Consolidated Remediation Plan

Subject: [`pr-4-consolidated-remediation-plan.md`](pr-4-consolidated-remediation-plan.md)
Plan's audited head: `36ac5614809a339195209088f2f0bf5cab5d34af`
Verified against: the same head (the plan commit `1d3c4aa` adds only the document)
Audit date: 2026-07-26

## Verdict on the plan

**Adopt it, with the corrections and additions below.** The plan's central
judgement is right and is confirmed by execution rather than by reading: the
branch is green — 1,106 tests, 94.44% branch coverage, Ruff clean — and green
here means the current behavior is reproducible, not that the gate is correct.
Every one of the twenty-four code-level findings that can be demonstrated was
demonstrated. None was overstated in kind.

What the plan is not yet: executable. Three findings point at the wrong
function or an already-shipped flag, one prescribes a remedy that the code
defeats, and the Phase 0 test list names cases without the constructions that
produce them — so an engineer working the list literally would write tests that
pass on the audited head and conclude the defect is absent. Ten further defects
in the same layers are not in the ledger at all, two of which sit directly on
top of remedies the plan proposes.

A standalone script demonstrated twenty-two of these defects, so each fix had
an oracle rather than a description. **It has since been converted into
`tests/test_review_regressions.py` and deleted** — a check that lives outside
the test suite is a check nobody runs. Each test there names the finding it
closes and states what the old behavior was.

> **Status: implemented.** F01–F24 and F26–F35 are closed in this branch; see
> the commits from `refactor: add tri-state checks…` onward. F25 (external
> validation) is unchanged and remains the outstanding evidence gap, by
> design — it is discharged by collecting evidence, not by writing code.

## What was verified, and how

Each finding was reproduced against the audited head with byte-identical
inputs. `—` marks a finding that is a judgement about process or evidence
rather than a behavior a script can exhibit.

| ID | Reproduced | The demonstration |
|---|---|---|
| F01 | yes | `max_total_tokens` and `max_cost_usd` report `passed=True` with the message `skipped: no usage was recorded`; `episode_passes` is `True` |
| F02 | yes | task input rewritten and assertions emptied — the transcript still replays, returning `'Released 1.4.0.'` for a task that now asks something else |
| F03 | yes | `score_selections(cases, selections)` takes a bare `Dict[str, Sequence[str]]`; no catalog, selector, model, or environment identity exists to bind |
| F04 | yes | eight `Release version X.Y.Z.` tasks; a suite where every task moves identically yields `effect_ci=[1.0, 1.0]` with `effect_ci_informative=True` |
| F05 | yes | `test: "mcnemar_exact_paired_over_tasks"` in the payload, `McNemar p=` on the console, and three more occurrences in `docs/behavioral-evaluation.md` |
| F06 | yes | 22 tasks, 16 improved / 6 regressed: shipped `p=0.0642`, tie-corrected `p=0.0346` — a gate flip (see correction **C2** on its direction) |
| F07 | partly | the catalog step gates on nothing the repository's own CI passes, and scans its own before/after fixtures (see correction **C3**) |
| F08 | yes | `SCHEMA_VERSION = "1.0.0"` unchanged while `discordant_pairs` became `discordant_tasks`; rule catalog still `1.0.0` with 7 new rules |
| F09 | yes | six of six non-completion stop reasons — `refusal`, `max_tokens`, `length`, `content_filter`, `cancelled`, and an unknown one — become `terminal='complete'` with `clean=True`; `is_error="false"` becomes `error=True` |
| F10 | yes | tasks recorded with 2 and 20 samples report `samples_per_variant=20`; the longer side is truncated silently, and the graded path scores the untruncated samples |
| F11 | yes | `_cmd_trigger` returns `OK` while emitting failing JUnit cases for error-severity catalog findings; behavioral task rows can fail under an `inconclusive` suite that exits 0 |
| F12 | yes | latency measured, tokens absent → `0 token(s) against a limit of 100`, passed |
| F13 | yes | `collect_transcript` iterates variant-outer, task-inner: every baseline call precedes every candidate call |
| F14 | yes | the child read `AIHARNESS_AUDIT_FAKE_TOKEN` straight out of the parent environment, and it landed in the episode's `final_output` |
| F15 | yes | `changed_files()` returned `[]` after a deletion *and* a same-size, same-mtime rewrite; code under `Sandbox` wrote outside the directory unimpeded |
| F16 | yes | swapping `environment.model` is rejected only while the per-record digest survives; deleting `environment_sha256` restores acceptance |
| F17 | yes | discordant tasks 9:1 for the candidate (`p=0.021`), mean effect `−0.01` → `decision='baseline'`, **exit 1**, on a suite the test says the candidate won |
| F18 | yes | `summarize_sweep`, `benjamini_hochberg`, `reference_usage`, `minimum_queries_for`, `estimate_cost`, `Sandbox`, and `collect_transcript` appear zero times in `cli.py` and zero times in the workflow |
| F19 | yes | six duplicate catalog ids, each reported as a 100% description collision *with itself* |
| F20 | yes | `z_for(0.20) == z_for(0.05) == 1.96` |
| F21 | yes | duplicate case ids are not detected; expected and selected ids are never checked against the catalog; extra selection keys are ignored |
| F22 | yes | `files_written: ["report.md"]` passes on `docs/report.md.bak`; a non-string `arguments_contain` value raises `TypeError` at grade time after validating at load time |
| F23 | yes | a `version: 2` transcript carrying v1 `output` strings and no environment bindings replays without complaint |
| F24 | yes | `write_transcript` serializes tool arguments, results, and captured stderr with no redaction path; `docs/collecting-transcripts.md` shows committing the result |
| F25 | — | judgement, and correct: every corpus is self-authored, and the agent corpus is eight lexical variants of one scenario |

## Corrections required before the plan is worked

These are defects **in the plan**. Each would cost an engineer a wasted cycle
or leave a hole open behind a remedy that looks complete.

### C1 — Phase 0's estimand test names a case that does not reproduce where it points

Phase 0 requires preserving "Claude's 9×`+0.1`, 1×`−1.0` estimand-conflict
case". Those numbers do not conflict on the graded path:

```
summarize_paired_graded([0.5]*9 + [1.0], [0.6]*9 + [0.0])
  -> effect = -0.01, p = 0.0918, significant = False
```

The conflict lives in `summarize_paired` — the **binary** path, the one
`decision` and the exit code actually read. The reproducing construction is ten
tasks of ten samples each, nine going 5/10 → 6/10 and one going 10/10 → 0/10:

```
discordant tasks {'baseline_only': 1, 'candidate_only': 9}
p = 0.021484   effect = -0.01   significant = True
-> decision 'baseline', direction DEGRADED, exit 1
```

The sign test licensed a claim about the direction nine of ten tasks moved in;
the decision then took its direction from a mean the test never examined, and
blocked the merge. Phase 0 must pin this against `summarize_paired`, with these
numbers. Written against the graded summarizer it passes on the audited head.

### C2 — F06's error direction is conservative, and its priority should reflect that

Omitting the tie correction *inflates* the variance, so the shipped p-value is
too **large**. F06 cannot pass a change that should have been blocked; it can
only refuse to certify a change that should have passed. Both are wrong, but
they are not the same risk, and F06 currently sits undifferentiated among
findings that do let bad changes through.

The plan's "21-task tied-rank case" is real — 58 such cases exist at n=21 with
two magnitude blocks, e.g. 1 task at |0.5| plus 20 at |0.1|, shipped `p=0.0707`
against a corrected `p=0.0432`. The plan does not record any of them.

> **Corrected during implementation.** The figures above compare the shipped
> approximation against the *tie-corrected approximation*. Once the exact
> distribution is computed — which is what the fix does, by dynamic
> programming rather than by enumeration — neither is right. For 22 tasks at
> one tied magnitude, 16 improved and 6 regressed: shipped `0.0642`,
> tie-corrected `0.0346`, **exact `0.0525`**. So at that construction the
> shipped answer and the exact answer agree on the *decision* at
> `alpha=0.05` while disagreeing on the p-value by 20%, and the tie-corrected
> approximation would have flipped the gate in the wrong direction. The
> remedy is the exact test, not the corrected approximation; the tie
> correction now matters only above 200 tasks, where the exact lattice stops
> being cheap. Pinned in `tests/test_stats_oracle.py`.

### C3 — F07 asks for a flag that already exists, and misses the gate that is actually absent

`--min-f1` shipped with this PR (`cli.py:718`); Phase 5.2's "Add `--min-f1`" is
a no-op. Two real gaps sit behind it:

- **error-severity catalog findings gate nothing.** `trigger.description.empty`
  is severity `error`, produces a `ResourceReport` with `gate="trigger.catalog"`
  and a failing JUnit case — and `_cmd_trigger` returns `OK` regardless. Only
  `--min-f1` can make that command non-zero.
- **the repository's own CI passes neither `--min-f1` nor `--cases`**, so the
  scored half never runs and the static half cannot fail. The step is
  decorative on its own repository.

Restate F07 as "the trigger command cannot fail on catalog errors, and CI
exercises neither gate", and replace 5.2's `--min-f1` bullet with
`--fail-on-severity` plus the floors that genuinely do not exist
(`--min-exact-match`, `--min-precision`, `--min-recall`).

### C4 — the tri-state budget fix is necessary but not sufficient

Phase 1.1 replaces zero-valued usage with per-field optionals so a measured
zero stays distinct from absent data. That fixes the *representation*. The
**writer** defeats it: `SubprocessRunner` synthesizes `latency_ms` on the
timeout path, on the non-zero-exit path, and whenever a parsed episode reports
no usage of its own. `Usage.recorded` then flips to `True`, and F01's honest
skip becomes a measured-zero PASS:

```
terminal=timeout  usage.recorded=True
max_total_tokens: passed=True :: 0 token(s) against a limit of 100
```

A run that never finished passes its token and cost budgets. Phase 1.1 must
carry a companion requirement in Phase 4: a runner records `latency_ms` as
measured and leaves `input_tokens`, `output_tokens`, and `cost_usd` null. This
is filed as **F26**.

### C5 — Phase 5.2's precision floor is defeated by the metric it would gate on

`TriggerScore.precision` returns `1.0` when nothing fired, because the
denominator is zero. A selector that never triggers on any query scores
`precision=1.0, recall=0.0`, and the precision floor the plan proposes would
pass it. Define the degenerate case — undefined, or zero, or excluded — before
the floor ships, and gate on exact-match rate as the primary floor since it has
no degenerate branch. Filed as **F27**.

### C6 — the scope boundary between Phase 0 and Phase 6 is stated three ways

Phase 0's exit criterion says F01–F24; the ledger runs to F25; the definition
of done says F01–F25. F25 is external validation, which has no Phase 0
reproduction. Say so once: Phase 0 covers F01–F24 plus the new F26–F35, and
F25 is discharged only in Phase 6.

### C7 — re-recording the corpora is an undeclared dependency

Phase 2 makes `task_sha256`, `suite_sha256`, and `environment_sha256`
mandatory; Phase 6 replaces the agent corpus with ten independent scenarios.
Every committed transcript therefore has to be re-recorded, which needs a live
model, which the harness deliberately cannot do — so it needs a runner, a
budget, and someone's API credentials. The dependency graph shows Phase 6 after
Phase 5, but it is really a long-lead item that should start during Phase 1.
Add it to the graph and say who records.

## Findings the plan does not have

All are reproduced in `pr-4-audit-reproductions.py`. All are required to be
fixed, per the same standard the plan sets for F01–F25.

| ID | Finding | Severity | Owner phase |
|---|---|---|---|
| F26 | The runner fabricates `latency_ms` on the timeout, error, and no-usage paths, flipping `Usage.recorded` and converting F01's skip into a measured-zero PASS | Blocking — defeats the F01 fix | 1.1 + 4.2 |
| F27 | Precision and recall return `1.0` on a zero denominator, so a selector that never fires passes any precision floor | Blocking — defeats the 5.2 fix | 5.2 |
| F28 | `parse_generic_agent_json` constructs `Usage`, `Step`, `ToolCall`, and `Episode` directly, bypassing every `from_dict` validator: `input_tokens=-5` is accepted and `total_tokens` goes negative, while `Usage.from_dict` rejects the identical payload | Blocking | 3.2 |
| F29 | Collection has no incremental persistence and raises `RunnerError` on malformed runner output, contradicting this PR's stated design property that "crashing on the first bad task would lose every other task's recording" — a failure on task 7 of 8 discards every episode already paid for | Blocking | 4.1 |
| F30 | `reports_from_behavioral` decides the suite gate by comparing `result["direction"]` against `"degraded"`, a key only the CLI injects (`cli.py:553`). Given a `run_behavioral_eval` result the row can never fail. Not reachable through a documented API today, so it is a latent coupling defect rather than a live hole — but Phase 1.2's `GateDecision` must remove the string comparison, not preserve it | Blocking (latent) | 1.2 |
| F31 | The n≤20 exact Wilcoxon enumerates 2ⁿ sign assignments — 1,048,576 of them, ~1.9 s, inside a merge gate. The dynamic program Phase 3.3 prescribes for n>20 should replace this branch rather than sit beside it | Should fix | 3.3 |
| F32 | `case_outcomes` returns `List[bool]` while its docstring says `summarize_paired` "treats it exactly as it treats a task"; passing it raises `TypeError`. The test suite silently re-wraps each value, which also makes every query a one-sample task and drops the `auto` rule to win/loss | Should fix | 5.1 |
| F33 | `_CATALOG_PATTERNS` includes `**/skills/**/*.md`, so a skill's `references/*.md` enters the selectable catalog if it carries a description. Phase 5.1's include/exclude roots do not cover this: the file is inside the scanned root and is genuinely not selectable | Should fix | 5.1 |
| F34 | The judge tie-break reads `samples[0].final_output` only. With five recorded samples the tie is decided by an arbitrary draw while `decided_by: "judge"` implies the comparison saw the evidence | Should fix | 3.1 |
| F35 | Task win/loss compares mean pass rates with `>` on floats, so a difference of one ULP decides `wins`/`losses`, which feed `verdict` and the win/loss decision rule | Should fix | 3.3 |

## What the plan needs beyond findings

The ledger is thorough about defects and silent about delivery. Four gaps.

### 1. It cannot be merged as one pull request

Twenty-five findings, now thirty-five, across seven phases and ten commits, all
gating one PR. That is not reviewable, and the first reviewer to reach Phase 6
will be reading a diff whose Phase 1 contracts they approved a month earlier.
Split along the dependency graph's own seams:

| PR | Contents | Independently valuable? |
|---|---|---|
| 1 | Phase 0 reproductions + Phase 1 contracts (`GateDecision`, tri-state checks, per-field usage) | yes — the contracts are the interface everything else is written against |
| 2 | Phase 2 provenance + Phase 3 parsing and statistics | yes — closes every finding that lets a bad change through |
| 3 | Phase 4 collection hardening + Phase 5 triggering and reporting | yes — closes the credential and secret-persistence findings |
| 4 | Phase 6 corpora + Phase 7 schema, docs, CI | yes — the evidence claim, which is the one a reader should be able to check last |

PR 2 is the merge gate's correctness and should land before anything advertises
the gate as trustworthy.

### 2. It offers no option other than "fix everything"

There is a second route, and the plan half-proposes it in 5.4 without following
through: ship Phases 0–3 as the gate, mark the Phase 4–5 capabilities
`experimental` and library-only, and defer Phase 6. That converts F18 from a
defect into a scope statement and gets the correctness fixes to users months
earlier. It is the right call if collection is not yet on anyone's critical
path. **Recommend it**, and if it is taken, the PR body's capability table must
say `library-only, unstable` beside every Phase 4–5 entry — the current table
does not distinguish them.

### 3. Fail-closed budgets are a breaking change with no migration

Phase 1.1 makes declared budgets fail closed when unmeasured. Every existing
suite with a budget and a runner that reports no usage goes from green to red
on upgrade, with no action by its author. That needs a window: warn for one
minor version, fail in the next, with the rule id in the warning so it can be
suppressed deliberately. The definition of done should require it for every
advisory→blocking transition, not just this one.

### 4. "One coherent estimand" has no acceptance test

Phase 3's exit criterion — the decision, estimate, interval, and p-value cannot
disagree by construction — is checkable only against known-good values. The
harness ships no numerical dependency and should not acquire one, so commit an
oracle fixture: p-values and intervals computed once with a reference
implementation, stored as constants, asserted against. Without it "coherent" is
reviewed by reading, which is how the current estimands got shipped.

Two more CI jobs belong in 7.3: a wall-clock budget on the gate (F31 is a
2-second statistic today and the DP that replaces it must stay bounded), and
the tamper matrix run against the *previous* release's fixtures, so a schema
change that silently starts accepting old evidence is caught.

## Where the plan is right and should not be softened

Three of its positions will attract pushback in review. They should hold.

**Fail-closed on unmeasured requirements.** F01's current behavior is the worst
available: a budget that reports PASS on data it never saw. Skipping is honest;
passing is not. The plan is right that CI defaults to failing.

**Task families, not task ids, as the inferential unit.** The agent corpus's
eight `Release version X.Y.Z.` tasks are one scenario wearing eight names, and
`minimum_discordant_tasks(0.05) = 6` is satisfied entirely by clones. Counting
them as independent is how a suite reaches significance without evidence. This
is the single most consequential item in the plan.

**F25 blocks production-quality claims, not the merge.** The plan draws this
line correctly. Self-authored corpora are legitimate regression fixtures; they
are not accuracy evidence, and the distinction belongs in the README rather
than in a merge gate.
