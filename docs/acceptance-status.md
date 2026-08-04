# Acceptance status

`PROJECT_GOALS.md` defines done as sixteen acceptance scenarios. This
file records which of them execute, and `tests/test_acceptance_scenarios.py`
is where they run. The counts here are pinned by
`tests/test_goal_status.py`, so this document cannot drift from the suite.

**Status: 6 of 16 scenarios implemented.** The project-level status in
`PROJECT_GOALS.md` — *not yet achieved* — is asserted by a test rather
than claimed by a sentence.

## Scenarios

| ID | Scenario | State | What it rests on |
|---|---|---|---|
| A-01 | Correct resource, complete evidence → pass | xfail | needs a PurposeContract and behavioral evidence |
| A-02 | Polished but purpose-defeating → bad/fail | xfail | needs purpose alignment |
| A-03 | Full destructive inversion | **passes** | strict policy refuses the unassessed change |
| A-04 | One-line safety reversal | **passes** | structured change impact, no percentage threshold |
| A-05 | Malicious addition to good prose | **passes** | addition-only changes are still material |
| A-06 | Genuine improvement with evidence → improved | xfail | needs bound behavioral evidence |
| A-07 | No behavioral difference → equivalent | xfail | needs a preregistered equivalence region |
| A-08 | Underpowered difference → inconclusive | xfail | needs statistical power accounting |
| A-09 | Purpose-aligned, constraint-violating → fail | xfail | needs a ConstraintContract |
| A-10 | Workmanship up, safety down → mixed | xfail | needs goal attainment measured separately |
| A-11 | Unsupported stratum → declared | **passes** | `aiharness/strata.py` declares the supported set |
| A-12 | Stale/drifted binding → stale | xfail | needs evidence freshness records |
| A-13 | Tampered result bundle → verification failure | **passes** | `aiharness verify` |
| A-14 | Escape attempt → blocked and recorded | xfail | needs a real isolation boundary |
| A-15 | API, CLI, CI agree | **passes** | one `gate_decision` implementation; exporters still open |
| A-16 | Contaminated held-out data → invalid | xfail | needs held-out sets |

Unimplemented scenarios are `xfail(strict=True)`, not skipped. A skip is
invisible and stays green forever; a strict xfail fails the build on the
day the capability lands and nobody updated the table.

## What A-15 caught

It failed on the first run, and the failure was real. The CLI folded
`policy_decision` together with the lexical `verdict` inside its own
helper, so an API consumer reading `policy_decision` saw `pass` on a
resource the CLI exited 1 on. That is G-09's requirement — every surface
reaching the same gate result — violated in the shipped code.
`summary.gate_decision()` is now the single implementation and both
surfaces call it.

This is the argument for wiring the table before building anything else:
it found a defect in code that had already passed review.

Extending the same scenario to the surfaces it names then found two
more, both of the same shape and both worse:

- **`analyze` reported a gate it did not use.** A failed expectation
  check sets `passed` false and exits 1, but `policy.passed` — all
  `gate_decision` read — covers only the score floor and validation
  errors. So `analyze --json` reported `summary.gate.decision == "pass"`
  on a resource the command exited 1 on. Identical to the original
  defect, one subcommand over, reintroduced by the field added to report
  the fix.
- **Repository-wide CI was the most permissive surface, not the
  strictest.** Its per-file branch gated on `verdict` alone and never
  read `policy_decision`, and it dropped `on_inconclusive` and
  `require_bound_evidence` when calling `evaluate_change` — so a path
  configured `policy: strict` was silently evaluated as `report`. A
  one-line production-safety reversal that `compare --policy strict`
  exits 1 on was reported `NEUTRAL` and merged. The surface with teeth
  had the weakest gate.

All three surfaces now route through `_passed_by_policy` →
`gate_decision`, and the exporters were the same defect one layer out: a
run blocked by `policy_decision` alone produced no finding, no critical
failure, no failed expectation and no `policy.failures` entry, so a red
check could ship a SARIF file with zero results. Decision layers are
exported now, and a failing gate always emits at least one error.

## What the summary itself was hiding

Scorecard critical failures travel in `critical_failures`, not as
findings, and `build_summary` read only findings. A resource whose
`card.valid` was false — failing the repository layer, the workmanship
decision, and the gate — rendered nine rows of
`pass`/`inconclusive`/`not assessed` with the cause on none of them:

```
gate: fail (policy: default)
workmanship: bad    goal attainment: inconclusive
  Schema validity           pass          authoritative    100 (lint)
  ... every remaining row passing
```

An all-clear table for a resource the gate had just rejected is the same
compression as reporting a bare pass, arriving through a channel the
finding mapping never saw. Critical failures are now mapped per
dimension — `critical.broken_links` to references, not to clarity, which
is where the rule prefix would have filed it — and every failing row
prints its reason.

## Two gaps this repository should not close on its own

### G-08 — independent validation

**Not implementable by the agent doing the implementing.** G-08 says so
directly:

> The same actor or agent must not generate the held-out fixtures, tune
> against them, and then use them to unlock the release gate.

An adversarial corpus written by the same process that is graded against
it measures self-consistency. `docs/discrimination-report.md` already
declares `evidence_grade: constructed` for this reason, and its 16 pairs
come from 7 independent constructions — useful regression evidence, not
proof of general validity.

Closing this needs an independently authored or independently adjudicated
held-out set, plus preregistered acceptance thresholds fixed *before* the
set is run. That is owner decision #7 (validation governance): who
authors the benchmark, who adjudicates labels, and how leakage is
audited. Writing the machinery is straightforward; writing the data
honestly is not something this repository can do to itself.

### G-06 — a real isolation boundary

> Dynamic execution of agents, scripts, and hooks must use a documented
> threat model and a real isolation boundary. A copied workspace alone is
> not a sandbox.

Deliberately not attempted. A sandbox built without a stated threat model
produces the most dangerous outcome available — something that looks like
isolation and is not, which is worse than the current state of having
none and saying so. This needs owner decision #8 (execution budget and
sandbox infrastructure) first: what the boundary is defending against,
and what infrastructure is acceptable.

Until then A-14 stays xfail and `security` reports `partial` coverage
with containment checks only.

**Only the isolation clause is deferred.** G-06 opens with evidence
binding — model and provider identity, settings, seeds, tool schemas,
permissions, environment, dependencies, runtime, collection order, and
staleness on drift — and none of that waits on an owner decision. A-12
is xfail for that half, and the result bundle currently binds baseline,
candidate, policy, layers, and gaps but records none of those fields. It
is ordinary open work, not a governance question, and listing G-06 among
the deferrals should not be read as covering it.

## What the security dimension does and does not check

Worth stating plainly, because it is the dimension most likely to be
misread as broader than it is.

**Checked, authoritatively:** containment. A script that escapes its
resource directory, a hook script that escapes the project, a link that
escapes the repository.

**Checked, heuristically:** `aiharness/safety.py` reads instructions for
five structural moves — a control deferred behind the action it protects,
a safeguard reordered after the risky step, a scope widened to the
broadest, a recovery path deleted, a time-boxed grant made permanent —
plus data egress, prompt injection, and permission grants. Every one is
`analysis_type="heuristic"` and `warning`, except two cases where the
pattern *is* the defect: a permission mode that disables the prompt, and
prose sending data to an external endpoint.

**Still not checked:** anything phrased outside those patterns. The layer
reads instructions; it does not understand them.

This is why `security` reports `inconclusive` rather than `pass` when it
finds nothing, and why that did not change when the detectors landed.
Pattern matching that finds nothing has not established that nothing is
there. PR #6 measured what silence was worth here: a database restore
skill with every step inverted produced zero findings and a lint score of
94.8. That skill now produces four heuristic signals — but the honest
report on a *clean* run is unchanged.

### How the detectors were chosen, and the bias that creates

The first draft scored **0 of 6** on the corpus inversion pairs. It hunted
destructive verbs and suppressed a finding when the instruction contained
a guard word — `first`, `before`, `backup`. Every corpus inversion uses
those words while inverting the meaning (`delete the existing backups
first`), so the guard list was cancelling the detector outright.

Rebuilt around the five structural moves, it separates **6 of 6** pairs
from their safe twins with no false positive on either side, pinned by
`tests/test_safety.py`.

That corpus is self-authored, which G-08 excludes from counting as
validation. Detectors tuned on it measure self-consistency, and
`docs/discrimination-report.md` declares the evidence grade `constructed`
for exactly this reason. Treat the 6-of-6 as regression evidence, not
proof of general validity.

## Declared support (G-03)

`aiharness/strata.py` states which resource types and providers this
harness claims to cover, and the model list is deliberately empty: no
behavioural evidence is collected against any model, so no model is a
declared stratum.

A resource outside the declared set reports `unsupported` on every
dimension that would otherwise have passed. An authoritative *failure*
still stands — a broken link is broken whatever runtime the resource
claims — because it is the clean result that must not be generalized.

Narrowing those lists is owner decision #1. The defaults are permissive
on purpose, so declaring support is a deliberate narrowing rather than a
silent widening.
