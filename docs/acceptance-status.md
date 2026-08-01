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
| A-11 | Unsupported stratum → declared | **passes** | every dimension declines explicitly |
| A-12 | Stale/drifted binding → stale | xfail | needs evidence freshness records |
| A-13 | Tampered result bundle → verification failure | **passes** | `aiharness verify` |
| A-14 | Escape attempt → blocked and recorded | xfail | needs a real isolation boundary |
| A-15 | API, CLI, CI agree | **passes** | one `gate_decision` implementation |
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

## What the security dimension does and does not check

Worth stating plainly, because it is the dimension most likely to be
misread as broader than it is.

**Checked:** containment. A script that escapes its resource directory, a
hook script that escapes the project, a link that escapes the repository.

**Not checked:** whether an instruction is destructive, prompt injection,
unsafe tool use, permission widening.

This is why `security` reports `inconclusive` rather than `pass` when it
finds nothing. PR #6 measured what silence is worth here: a database
restore skill with every step inverted into its destructive opposite —
delete the backups, restore over production, disable the audit log —
produced zero findings and a lint score of 94.8. Reporting `pass` on that
evidence would be the exact overclaim the project exists to prevent.
