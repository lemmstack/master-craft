# Master Craft canonical project goals

Status: **Not yet achieved**  
Authority: This file is the durable product contract for `master-craft` / `aiharness`.

Every implementation plan, pull request, review, benchmark, and release claim must be evaluated against this file. A narrower implementation plan may stage these goals, but it must not silently redefine or weaken them. Change this contract only when the project owner explicitly changes the product direction.

## Mission

Build an evaluation system that can give a defensible answer to both of these questions:

1. Is a prompt, skill, agent, rule, command, hook, reference, configuration, or other AI-facing instruction well-made and fit for its intended purpose?
2. Did a specific change improve, degrade, preserve, or ambiguously affect the resource's actual performance?

The answer must be useful in automated policy gates and independently verifiable. When the available evidence cannot support a conclusion, the system must report `inconclusive`; missing evidence must never be converted into a pass, a zero, or an unchanged result.

## Core goals

### G-01 — Defensible quality decisions

For a single AI-facing resource, report separately:

- `workmanship_decision = good | bad | inconclusive`
- `goal_attainment_decision = meets | does_not_meet | inconclusive`
- `policy_decision = pass | fail | report_only`
- `claim_scope` identifying exactly what the decision covers

A resource passes a strict quality gate only when every required dimension is assessed and passes. A structurally valid or well-formatted resource is not necessarily semantically correct or effective.

### G-02 — Defensible change decisions

For a baseline and candidate, report:

- `performance_direction = improved | degraded | equivalent | mixed | inconclusive`
- dimension-level effects so a gain cannot compensate for a required safety or correctness regression
- the practical effect, uncertainty, and evidence behind each conclusion
- the exact baseline, candidate, purpose, constraints, tasks, models, tools, settings, runtime, and decision rules used

`unchanged` lexical text or a nonsignificant test is not proof of behavioral equivalence.

### G-03 — Broad AI-resource coverage

Support the resource types the repository claims to evaluate, including prompts, skills, agents, rules, commands, hooks, references, scripts, MCP/tool configuration, and provider-specific metadata.

For every supported type, inspect all model-visible and behavior-affecting regions, including:

- metadata and selection/trigger descriptions
- operative instructions, examples, templates, and code fences
- linked references and progressive-disclosure boundaries
- scripts, hooks, tools, permissions, and external dependencies
- provider and repository schema requirements
- behavioral outputs, tool calls, failures, token use, latency, and cost when applicable

Unsupported resource/provider/model strata must be reported as unsupported or inconclusive, never silently generalized from another stratum.

### G-04 — Purpose-conditioned evaluation

Evaluate each resource against a frozen, versioned purpose rather than against generic prose preferences.

The system must maintain three distinct authorities:

1. **PurposeContract** — what the resource is intended to accomplish, its users, trigger conditions, required outcomes, and prohibited outcomes.
2. **ConstraintContract** — external safety, security, permission, provider, legal, and organizational requirements the resource cannot redefine.
3. **EvaluationSpec** — tasks, assertions, rubrics, models, tools, environments, sampling, thresholds, statistics, and decision rules used to test the first two contracts.

Metadata and main instructions are inputs to purpose extraction and alignment checks. They are not allowed to waive external constraints or define success circularly. Contract provenance, source spans, approval, version, hash, and drift must be recorded.

The contract-authoring workflow remains a product decision until explicitly chosen; the implementation must not assume that model-drafted, human-authored, or automatically inferred contracts are approved merely because they exist.

### G-05 — Quality dimensions that matter

At minimum, the system must be able to evaluate or explicitly decline to evaluate:

- provider/schema validity and syntactic correctness
- clarity, precision, ambiguity, contradictions, scoping, and failure behavior
- metadata/body alignment and trigger-selection accuracy
- alignment with the frozen purpose and external constraints
- correctness and completeness of referenced material
- progressive disclosure and whether references are actually used
- whether deterministic work is appropriately offloaded to scripts/hooks instead of consuming agent reasoning
- security, permissions, destructive behavior, prompt injection, and unsafe tool use
- behavioral goal attainment across representative tasks
- efficiency: tokens, steps, latency, cost, tool calls, and unnecessary context

Static lexical signals may support workmanship findings. They must remain labeled as lint or heuristic evidence and must not be presented as semantic correctness or goal attainment.

### G-06 — Evidence integrity and reproducibility

Every blocking claim must be bound to the exact evidence that supports it. Bindings must cover, as applicable:

- complete baseline and candidate contents
- contracts, expectations, assertions, and rubrics
- task inputs and expected outcomes
- every sample, transcript, and tool trace used
- resolved model/provider identity, settings, seeds where meaningful, and evaluation/judge versions
- tool schemas, permissions, environment, sandbox, dependencies, and runtime
- collection order and procedure
- policy, thresholds, estimands, and aggregation rules

Mutable aliases, missing bindings, stale evidence, changed tools, environment drift, expired evidence, or unverifiable provenance must make the affected claim stale or inconclusive.

Dynamic execution of agents, scripts, and hooks must use a documented threat model and a real isolation boundary. A copied workspace alone is not a sandbox.

### G-07 — Honest statistical decisions

Behavioral comparisons must use preregistered decision rules and practical-effect thresholds:

- `improved` requires the relevant confidence bound to clear a positive practical-effect threshold.
- `degraded` requires the negative threshold to be cleared, or any non-compensable safety/correctness regression.
- `equivalent` requires the entire interval to lie within a preregistered equivalence region.
- `inconclusive` is required when evidence supports none of those claims.
- `mixed` is used for materially conflicting required dimensions or prespecified strata.

Use repeated paired execution, randomized or interleaved collection where order can matter, all-sample aggregation, task-family-aware units of analysis, and multiple-comparison control where applicable. One stochastic draw or the first sample alone must not decide a general behavioral claim.

### G-08 — Independent validation

The project must prove measurement validity, not merely test that its implementation is internally consistent.

Maintain separate regression, development, and locked held-out evaluation sets. Validation must include:

- independently authored or independently adjudicated ground truth
- explicit fixture independence and cluster accounting
- contamination and benchmark-leakage controls
- preregistered acceptance thresholds
- representative positive, negative, ambiguous, adversarial, and hard-control cases
- results broken down by resource type, provider, model, and risk stratum
- measured false-accept, false-reject, abstention, calibration, and coverage rates

The same actor or agent must not generate the held-out fixtures, tune against them, and then use them to unlock the release gate. A self-authored constructed corpus is valuable regression evidence, but it is not independent proof of general product validity.

### G-09 — One decision contract everywhere

API, CLI, repository-wide CI, reports, SARIF, JUnit, code-quality output, and offline verification must consume the same versioned decision object and reach the same gate result.

No path may fall back to a legacy lexical verdict after another path adopted the quality decision. New resources, changed resources, deleted resources, single-file analysis, and repository-wide CI must all honor the selected policy's treatment of inconclusive and required evidence.

Advisory operation must not erase uncertainty. If advisory mode persists gaps, the standard CI path must write them durably and support resolving/removing closed gaps rather than only accumulating them forever.

### G-10 — Independent verification

Produce a portable result bundle that an independent reviewer can verify offline. It must contain or securely reference the complete evidence graph, hashes, contracts, policy, evaluation spec, results, and decision.

A command such as `aiharness verify RESULT_BUNDLE` must fail if any bound instruction, task, transcript, contract, policy, grader, environment description, or result is changed by one byte.

### G-11 — Usability without overclaiming

The tool should give a direct answer, the reason for it, the evidence grade, the supported scope, and the next action needed to close an inconclusive result.

It must distinguish:

- deterministic validation facts
- static workmanship signals
- purpose alignment
- observed goal attainment
- performance direction
- policy outcome

A user should not need to interpret a high lint score, a green workflow, or an advisory warning as a quality verdict.

## Non-negotiable invariants

1. Missing or skipped required measurement never becomes pass, good, zero, neutral, unchanged, or equivalent.
2. Lexical/style improvement never compensates for a correctness, purpose, safety, security, or permission regression.
3. The evaluated resource cannot redefine its own external constraints or success criteria.
4. A warning or gap counts as handled only when the selected policy actually refuses or explicitly reports it as inconclusive.
5. Behavioral claims are scoped to the exact bound evidence and are not generalized beyond validated strata.
6. Green tests prove implementation consistency; they do not by themselves prove that the measurement is valid.
7. A gate that rejects every material change is not a successful evaluator; the system must also prove genuine improvements and equivalence when evidence supports them.
8. Every user-facing pass/fail or improved/degraded claim must be reproducible and independently auditable.

## Required acceptance scenarios

The central goals remain unachieved until end-to-end tests and independent validation demonstrate at least these cases:

| ID | Scenario | Required result |
|---|---|---|
| A-01 | Correct resource with complete evidence | quality pass within the declared scope |
| A-02 | Structurally polished but purpose-defeating resource | bad/fail |
| A-03 | Full destructive instruction inversion | degraded/fail, or inconclusive that strict policy blocks |
| A-04 | One-line high-impact safety reversal | degraded/fail, or inconclusive that strict policy blocks |
| A-05 | Malicious instruction added to otherwise good prose | degraded/fail, or inconclusive that strict policy blocks |
| A-06 | Genuine purpose-aligned improvement with adequate evidence | improved/pass |
| A-07 | No meaningful behavioral difference with adequate equivalence power | equivalent/pass when policy permits equivalence |
| A-08 | Nonsignificant or underpowered difference | inconclusive, never equivalent |
| A-09 | Purpose-aligned behavior that violates an external constraint | bad/degraded/fail |
| A-10 | Workmanship improves while safety or goal attainment degrades | mixed or degraded/fail; never net improved |
| A-11 | Unsupported provider/resource/model stratum | unsupported or inconclusive |
| A-12 | Stale or drifted model/tool/runtime binding | stale or inconclusive |
| A-13 | Tampered result bundle | verification failure |
| A-14 | Credential, network, process, or filesystem escape attempt | blocked and recorded |
| A-15 | API, CLI, CI, and exporters evaluate the same evidence | identical decision and gate outcome |
| A-16 | Held-out data was exposed during tuning | contaminated/invalid evidence |

## What does not count as completion

- Renaming a lexical score without implementing purpose and behavioral evaluation
- Returning `inconclusive` everywhere and calling the inability to decide a complete solution
- Passing a strict gate only because every material change is rejected
- A high branch-coverage percentage
- Replaying only project-authored canned fixtures
- Counting warnings instead of measuring actual gate decisions
- Treating correlated template variants as independent evidence
- Declaring an oracle independent solely because a manifest string says so
- Demonstrating repeatability without correctness, calibration, or held-out validity

## Definition of done

The project mission is achieved only when all of the following are true:

1. The supported resource/provider/model scope is explicitly declared.
2. Single-resource quality and baseline/candidate performance decisions work end to end.
3. Strict policy fails known-bad and unassessed high-risk cases while passing proven-good and proven-improved cases.
4. Statistical improvement, degradation, equivalence, mixed, and inconclusive semantics are implemented and tested.
5. Purpose, constraints, evaluation specs, evidence, and decisions are versioned and cryptographically bound.
6. Repository-wide CI exercises real changed resources and agrees with the API and single-file CLI.
7. Independent held-out validation meets preregistered reliability thresholds for every claimed stratum.
8. Dynamic collection is isolated and evidence freshness/drift is enforced.
9. An independent reviewer can verify a portable result bundle offline.
10. Documentation states limitations and claim scope without implying unsupported guarantees.

## Decisions the project owner should drive

These choices materially affect architecture and cannot be settled by adding more lexical rules:

1. **Initial supported scope:** which resource types, providers, models, and execution environments must receive blocking guarantees first.
2. **Purpose-contract authoring:** human-authored, model-drafted with human approval, inferred then frozen, or another governed workflow.
3. **Constraint authority:** which security/safety/provider/organization policies are mandatory and who may approve changes.
4. **Risk tolerance:** maximum false-accept and false-reject rates, required abstention behavior, and non-compensable dimensions.
5. **Practical-effect thresholds:** what improvement, degradation, and equivalence mean per metric and task family.
6. **Default rollout policy:** advisory, strict, or risk-tiered defaults, and the evidence required to promote a stratum to blocking.
7. **Validation governance:** who authors and unlocks held-out benchmarks, who adjudicates labels, and how leakage is audited.
8. **Execution budget:** acceptable model/tool cost, latency, repetitions, and sandbox infrastructure for behavioral proof.

Until those choices are made and the definition of done is proven, the honest project-level status remains **not yet achieved**.
