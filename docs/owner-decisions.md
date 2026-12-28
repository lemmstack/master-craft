# Owner decisions

The owner made decisions ① to ⑤ on Aug 4, 2026, in the session that opened
PR #9. Decisions ⑥ to ⑨ are still open. This file is the durable record:
the code that implemented ① to ⑤ was lost when that session's working tree was
reset, so a later session implements against this file.

What survived on this branch (as reported on Aug 4, 2026): 1,554 tests pass,
10 strict xfail, 92.79% branch coverage, acceptance 6 of 16. The lost work was
`contracts.py`, `risk.py`, `effects.py` and the promotion of A-07 and A-08.

## Decided

| # | Decision | Owner's choice | Recommended at the time |
|---|---|---|---|
| ① | Initial supported scope | All 7 current providers | Skills + Claude Code only |
| ② | Purpose-contract authoring | Model-drafted, human-approved, frozen by hash | Same |
| ③ | Constraint authority | Repo-level `constraints.yaml`, CODEOWNERS-gated | Same |
| ④ | Risk tolerance | Balanced: false accept ≤5%, false reject ≤5%, bounded abstention | Safety-first |
| ⑤ | Practical-effect thresholds | ±5pp practical effect, ±2pp equivalence region | Same |

### ① Initial supported scope

`aiharness/strata.py` declares all seven providers with an adapter today as
blocking: generic, agent-skills, agents-md, claude-code, copilot, cursor and
mcp. This makes the permissive default official. Only an unknown runtime or
model reports `unsupported`.

Known trade-off, stated when the choice was made: agents-md has 4 rules and
copilot 7, so a `pass` there rests on less validation than the same word does
for claude-code (19 rules) or agent-skills (13).

### ② Purpose-contract authoring

A model proposes a `PurposeContract`; a human approves it; approval freezes it
with a hash and an approver identity. Unapproved drafts can exist but can never
unlock a gate. The schema is the one already settled in
`semantic-evaluation-gap-plan.md` §6. This gates G-04 (A-01, A-02, A-09).

### ③ Constraint authority

External constraints live in one `constraints.yaml` at the repo root. Changes
to it require CODEOWNERS approval. A resource can't redefine these
constraints. This is what makes A-09 (purpose-aligned but
constraint-violating → fail) possible. Known limit: constraints are per repo,
so two repos can drift apart.

### ④ Risk tolerance

Balanced error budget: false accept ≤5%, false reject ≤5%, with abstention
capped so `inconclusive` can't be returned on an unlimited share of runs.
These are the preregistered acceptance thresholds G-08 validation is measured
against. Known trade-off, stated when the choice was made: one number can't
tell 5% false accept on safety-sensitive resources from 5% on prose quality.

### ⑤ Practical-effect thresholds

Measured on task success rate:

- `improved`: the lower confidence bound is above +5pp.
- `degraded`: the upper confidence bound is below −5pp.
- `equivalent`: the whole interval is inside ±2pp.

This unblocks G-07 (A-07 equivalent, A-08 power accounting) using the tests
already in `stats.py`.

**Corrected sample size.** When this choice was offered, the cost was given as
roughly 200 to 400 paired tasks for an equivalence claim. That was wrong. The
worst-case figure is about 2,400 paired tasks for ±2pp
(z² · p(1 − p) / margin² = 3.84 × 0.25 / 0.0004 ≈ 2,401). For ±5pp it is about
385. A paired design over correlated tasks, and success rates away from 50%,
both lower the real number, but neither should be assumed before measurement.
The session recommended revisiting ⑤ with this figure before building on it.

## Still open

Each was offered with these options and a recommendation (⭐) on Aug 4, 2026.
None has been answered.

**⑥ Default rollout policy**
- (a) ⭐ Risk-tiered: strict on safety-tagged paths, advisory elsewhere
- (b) Advisory everywhere until G-04 lands
- (c) Strict everywhere now

**⑦ Validation governance** (G-08, A-16)
- (a) ⭐ Third-party authored held-out set, thresholds preregistered before first run
- (b) The owner authors it personally; no agent sees it
- (c) Stay deferred

**⑧ Execution budget and sandbox** (G-06 isolation, A-14)
- (a) ⭐ Container-based, no network by default, written threat model first
- (b) OS-level (seccomp or landlock), in-process
- (c) Stay deferred, with no dynamic execution

**⑨ Bundle signing** (raised by the PR #7 review)
- (a) ⭐ Sigstore keyless, with no key custody
- (b) Long-lived project key
- (c) Stay unsigned, and keep saying so in `integrity_scope`

## Next step

The session's own recommendation was to collect ⑥ to ⑨ first, revisit ⑤ with
the corrected sample size, then implement all nine in one pass.
