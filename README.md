# master-craft — aiharness

`aiharness` is a deterministic validation, repository-analysis, and policy-gate
harness for AI resources: prompts, agents, skills, commands, hooks, and
reference documents.

It reports five layers separately:

1. **Provider schema validation** — authoritative, versioned adapters.
2. **Repository validation** — references, containment, fragments, cycles,
   reachability, duplication, scripts, and progressive-disclosure footprints.
3. **Deterministic lint** — heuristic prose and structure review signals.
4. **Policy gates** — validity, named profiles, exact expectations, and governed
   suppressions.
5. **Behavioral evaluation** — optional fixed-task execution with deterministic
   assertions and provenance-aware blinded judging.

It is not a universal measure of instruction quality or downstream model
performance. Static lint findings are review evidence, not ground truth.

## Install and run

```bash
pip install -e ".[dev]"
python -m pytest

aiharness analyze prompts/summarize.md
aiharness compare prompts/summarize.md --git-base origin/main
aiharness check prompts/summarize.md
aiharness graph --base origin/main          # differential; omit --base for absolute state
aiharness prove prompts/summarize.md --runs 10
aiharness behavioral --baseline old.md --candidate new.md \
  --tasks tasks.json --transcript recorded.json
aiharness rules                             # the rule catalog
aiharness ci --base origin/main
```

Exit codes are `0` for pass, `1` for a failed quality/policy gate, and `2` for a
usage or configuration error.

## Three ways to consume it

Nothing in the analysis path knows which platform it is running on. The same
run produces whatever the caller asks for.

### Standalone

Every command takes `--json` and emits a versioned envelope:

```json
{ "schema_version": "1.0.0", "kind": "ci", "passed": false, "resources": [...] }
```

`schema_version` follows the compatibility rule that a minor bump only *adds*
fields, so a consumer can pin the major and ignore unknown keys.
`aiharness.schema.check_compatible()` is provided so callers do not hand-roll
version parsing.

### Embedded in an orchestrator

`aiharness.orchestrator` takes text or paths and returns plain dicts, with no
CLI, no filesystem assumptions, and no network:

```python
from aiharness.orchestrator import evaluate_change

result = evaluate_change(baseline_text=old, candidate_text=new, name="agents/reviewer.md")
result["direction"]   # did this change help?      improved | degraded | mixed | neutral
result["verdict"]     # may CI accept it?          improved | degraded | mixed | neutral
result["gate"]        # which non-compensable rule fired, if any
```

The package ships `py.typed`. Rule ids are published by `aiharness rules`, so an
orchestrator can route on them without scraping reports.

### In a pipeline

Three interchange formats, written from one analysis pass by
`--sarif`, `--code-quality`, and `--junit`:

| Format | Consumed by |
|---|---|
| SARIF 2.1.0 | GitHub code scanning, Azure DevOps, IDEs, any SARIF reader |
| Code Climate JSON | GitLab Code Quality, rendered inline on merge requests |
| JUnit XML | GitLab, Jenkins, CircleCI, Azure, Bitbucket, Buildkite test widgets |

`action.yml` is a ready composite GitHub Action; `.gitlab-ci.yml` is a ready
GitLab template. Both are thin: they install the harness, pass a base ref, and
collect artifacts.

```yaml
# GitHub
- uses: lemmstack/master-craft@main
  with:
    base: origin/main
```

```yaml
# GitLab
include:
  - remote: "https://raw.githubusercontent.com/lemmstack/master-craft/main/.gitlab-ci.yml"
```

Both platforms need full history (`fetch-depth: 0`, `GIT_DEPTH: 0`) — see
"Attribution" below for why a shallow clone changes the answer.

## Did this change improve or degrade the resource?

That question has two different answers, and `compare`/`ci` report both rather
than collapsing them:

| Field | Question it answers |
|---|---|
| `direction` | Did this change make the resource better or worse? |
| `verdict` | May CI accept the candidate? |
| `gate` | Which non-compensable rule forced the verdict, if any |

They differ whenever a resource is improved but still not good enough. A change
that repairs three of four defects reports `direction: improved` with
`verdict: degraded` and `gate: policy_failure` — the gate still blocks the
merge, and the report still says the change moved in the right direction.
Nothing that is merely wrong with the candidate is ever attributed to the change.

Four properties make that signal trustworthy. Each is pinned by a metamorphic
suite (`tests/test_change_invariants.py`, `tests/test_change_attribution.py`)
whose properties hold whatever the analyzers score — which is what makes them a
check on the harness rather than a restatement of it.

- **The comparison point is the branch point.** `ci` resolves the merge base of
  the base ref and `HEAD`. Comparing against the base branch *tip* instead makes
  every commit landed there after the branch point look like part of this
  change, with the two revisions swapped: the base branch's newer text becomes
  the "baseline" and this branch's older text becomes the "candidate", so
  somebody else's improvement is reported as this branch's regression on a file
  the branch never touched. A shallow clone has no merge base to find; the run
  says so rather than silently falling back. `--no-merge-base` restores the
  older behavior deliberately.
- **Symmetric analysis context.** Both revisions are analyzed under the same
  logical path and the same base directory. `ci` reads the baseline from
  `git show` (in memory) and the candidate from the worktree (on disk); without
  alignment only the candidate would resolve relative links and declared
  scripts, so every pre-existing broken link would surface as a defect the
  change introduced. A file compared against itself is always `neutral`.
- **Type stability.** Type detection follows the repository-relative name, not
  the absolute path of the checkout, so a checkout under a directory named
  `skills/` or `prompts/` cannot score the two revisions against different
  weight profiles. When a change genuinely alters the detected type, the result
  carries `comparable: false` and the report warns that the delta is not a
  like-for-like measurement.
- **Movement cannot be manufactured.** Two things would otherwise move the
  signal without the text improving:
  - the catastrophic cap pins `total`, so two revisions sharing one unfixed
    catastrophic metric report identical totals and a real improvement
    elsewhere would read as neutral;
  - a suppression removes a metric from the weighted mean, which *raises* the
    mean whenever the suppressed metric scored below average — so a change
    whose only edit was three suppression comments reported `improved`, 69.0 →
    92.6, grade D → A. An agent optimizing against that learns to write
    suppressions instead of better instructions.

  Direction is therefore measured on `unsuppressed_total`, which is both
  cap-free and suppression-free. Suppression still governs the reported score
  and the policy gate — that is its job — but it is invisible to the movement
  signal, and the report says so when the two numbers disagree.

### What counts as a regression

Authoritative findings are diffed between the two revisions across *every*
layer, not just provider schema. A change that adds a reference to a script
that does not exist introduced that defect, and reports:

```
direction: degraded    gate: repository_failure
introduced_validation_errors: ["offload.script.missing"]
```

The same defect present on both sides is reported as unchanged, still fails the
absolute gate, and carries `gate: policy_failure` — so an orchestrator can tell
"this change broke something" from "this change is fine but the file was
already failing". Repairs are explicit too: `resolved_criticals` and
`resolved_validation_errors` list what the change fixed.

Repository-level properties are differential as well. `aiharness graph --base
REF` checks the base revision out into a throwaway worktree, analyzes both
trees, and reports introduced and resolved findings plus per-entrypoint token
footprint deltas. Only findings the change introduced fail the gate, so
adopting the harness on a repository that already has findings does not make
every unrelated change permanently red. Omit `--base` for the absolute view.

## Architecture

### 1. Provider adapters

The harness validates the formats a repository actually contains, whichever
assistant a team uses. No adapter is privileged; each pins a versioned schema.

| Provider | Standard | Covers |
|---|---|---|
| `agents-md` | `agents.md@2026-07-25` | `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `CONVENTIONS.md` |
| `agent-skills` | `agentskills.io/specification@2026-07-25` | provider-neutral `SKILL.md` |
| `claude-code` | `claude-code@2026-07-25` | `.claude/` skills, subagents, commands, rules, settings hooks |
| `cursor` | `cursor-rules@2026-07-25` | `.cursor/rules/**/*.mdc` |
| `github-copilot` | `github-copilot@2026-07-25` | `copilot-instructions.md`, `*.instructions.md`, `*.prompt.md` |
| `mcp` | `modelcontextprotocol@2026-07-25` | `.mcp.json`, `.vscode/mcp.json`, `mcp.json` |

`aiharness.providers.supported_standards()` publishes this list at runtime, so
an orchestrator can tell coverage from silence rather than inferring it from an
absence of findings.

Validation depth follows what each format actually specifies. AGENTS.md is
deliberately minimal — no required frontmatter, no field vocabulary — so its
adapter checks that the file has content, headings, and imperative guidance,
and warns that frontmatter is not part of the convention. Inventing a schema it
does not define would manufacture false positives on correct files. Cursor, by
contrast, has a real activation contract, so its adapter reports a rule with no
`alwaysApply`, no `globs`, and no `description`: that rule can never be selected
and nothing else in a repository would say so.

Required fields, malformed known values, invalid or duplicate-key JSON, invalid
hook shapes, and invalid known-field types are authoritative errors. Unknown
frontmatter fields are **forward-compatibility warnings**: provider schemas
evolve faster than a pinned snapshot, and failing a merge because a field is
newer than this package would make the harness a liability on exactly the
repositories that keep up with their tools.

The generic frontmatter metric does not maintain a second field allowlist. The
provider adapter is the single owner of versioned provider fields.

#### Adding a provider

Adapters are a registry, not a hard-coded list. Publish a package advertising an
entry point:

```toml
[project.entry-points."aiharness.providers"]
acme = "acme_harness.adapter:AcmeAdapter"
```

...or register one in-process with `aiharness.providers.register_adapter()`. An
adapter needs `provider`, `standard`, `detect(path, text)`, and
`validate(path, text, kind)`. Registered adapters take precedence over the
built-ins, so a project can pin a stricter or newer schema for its own tree
without forking. A plugin that fails to load is skipped with a warning rather
than taking a merge gate down with it.

Not yet pinned: Windsurf rules and `.gemini/` are discovered and linted
generically, but their frontmatter contracts are not validated.

### 2. Repository graph and progressive disclosure

`aiharness graph --repo .` canonicalizes the repository root before traversal,
so the documented relative-root invocation works with cross-file links.

The graph validates:

- containment after symlink and `..` resolution;
- file versus directory targets;
- URL-decoded paths and Markdown fragments;
- reference cycles and maximum chain depth;
- orphan references;
- duplicated 30+ word blocks;
- eager, deferred, and transitive approximate token footprints.

Progressive-disclosure findings are emitted for:

- large entrypoints with no references;
- high eager-token fractions;
- excessive reference fan-out;
- oversized references.

These thresholds are default policy heuristics, not provider limits. The
estimator remains explicitly identified as `chars_div_4_approximation`.

### 3. Shared operative-prose parsing

All prose-oriented analyzers use one `operative_prose()` representation.
Fenced code, inline code, HTML comments, block quotes, and example/template
sections are excluded where appropriate. Script declaration analysis uses a
separate representation: fenced workflow commands are retained, while explicit
example/template sections are excluded. This prevents:

- Markdown links shown inside backticks from becoming broken-link errors;
- sample script commands from becoming executable declarations while still
  validating real fenced workflow commands;
- template placeholders in code from becoming unresolved placeholders;
- prose examples from affecting ambiguity, hedging, filler, or offload checks.

A file under `skills/<name>/references/` or `docs/` is classified as a
reference, not as a skill merely because `skills` appears earlier in the path.

### 4. Static metrics and calibration

The 14 deterministic metrics cover:

| Category | Metrics |
|---|---|
| Structure | frontmatter validity, heading hierarchy |
| Clarity | sentence length, ambiguity, hedging |
| Actionability | imperative/direct instruction signal, examples, explicit constraints |
| Efficiency | approximate length budget, redundancy, filler |
| Robustness | placeholders, possible contradictions, link integrity |

Important calibration behavior:

- contradiction detection never compares a sentence with itself;
- complementary scoped rules are not treated as validity failures;
- contradiction weight is intentionally low until external precision is
  demonstrated;
- imperative scoring has a floor and reduced weight because high-quality guides
  contain explanation as well as commands;
- ambiguity, hedging, and filler normalize against instruction-bearing lines
  with a capped denominator, so adding neutral padding cannot dilute a defect;
- links require readable files and ignore documentation-only inline code.

### 5. Non-compensable validity and suppression

Validity is separate from the weighted quality score. Current critical rules
include:

- insufficient content;
- missing or unparseable required frontmatter;
- unresolved placeholders in operative prose;
- broken operative internal/relative links.

Contradiction detection is heuristic and is **not** a validity gate.

Inline suppression syntax:

```markdown
<!-- aiharness-ignore clarity.hedging reason="conditional guidance" expires="2026-12-31" -->
```

Rules:

- `reason` is mandatory;
- optional expiry is enforced when `as_of` is supplied;
- suppression sets the metric weight to zero rather than awarding 100 points;
- original score and weight remain in metric details for audit;
- critical failures are computed before suppression, so suppression cannot turn
  an invalid resource into a valid one;
- authoritative schema/repository errors remain non-suppressible.

### 6. Deterministic script offloading

Script declarations are extracted from prose, links, inline code, and fenced
workflow blocks. Explicit examples are excluded. Referenced shell and Python
files are contained to the resource directory and checked for existence, file
type, UTF-8, and syntax (`bash -n` or `compile()`). Shell scripts are also
checked for a shebang and executable bit.

Claude command-hook script paths are resolved from
`$CLAUDE_PROJECT_DIR`, contained to the project, and subjected to the same
existence and syntax checks. Non-command hook types remain schema-validated but
are not executed.

Opportunity detection reports a deterministic-operation sentence after one
strong signal rather than requiring two keyword hits. Confidence increases
with evidence. When deterministic operations are present and no script is
referenced, the harness emits a stronger warning with remediation. It remains
a review finding, not an assumption that every deterministic-looking sentence
must become code.

## Policies and exact expectations

Built-in profiles:

- `default`: score floor 70; fail on degraded;
- `strict`: score floor 85; fail on mixed and degraded;
- `advisory`: report without failing.

`.aiharness.json` can define project profiles and exact requirements including
`must_contain`, timeout-guarded regex checks, exact normalized headings,
`max_tokens`, and `min_score`. Unknown or duplicate keys, wrong container
types, invalid ranges, and malformed policy values are rejected.

New and changed resources cannot pass merely because their relative score did
not regress: they must be valid, satisfy the selected absolute policy floor,
and pass matching expectations. The default discovery globs include root and
nested `AGENTS.md`, `CLAUDE.md`, `.agents/skills`, `.claude/skills`,
`.claude/agents`, `.claude/commands`, `.claude/rules`, and Claude settings
files.

## Evaluation suites

### Mutation regression suite

`benchmarks/corpus` contains single-defect mutations and hard negatives. It
proves regression behavior for known defect classes. It does not prove general
accuracy, human agreement, or downstream task performance.

Gaming regressions now include both structural attacks identified during
independent review:

- adding neutral imperative-shaped padding cannot convert a vague resource to
  grade A;
- suppression comments cannot increase quality or bypass validity.

### False-positive corpus

`benchmarks/false_positive_corpus/cases.json` contains 14 unique, curated hard
negatives spanning prompts, references, AGENTS.md, open Agent Skills, current
Claude skills, subagents, commands, settings events, hook types, documented
placeholder/link syntax, and fenced script workflows. The standing test
enforces content uniqueness, category breadth, expected provider attribution,
no F grades, and no schema errors.

This is a false-positive regression corpus, not a substitute for a frozen,
independently labeled held-out benchmark with inter-rater agreement.

### Headline-capability integration fixture

`benchmarks/corpus/integration/` includes:

- a Claude skill with a `references/` subtree;
- a deterministic Python validation script;
- a valid `.claude/settings.json` hook declaration.

The integration test exercises graph edges, hook schema validation, script
validation, and offload analysis together. These capabilities therefore cannot
silently regress while line coverage remains high.

### Change-signal invariants

`tests/test_change_invariants.py` asserts properties that must hold for any
resource, whatever the analyzers score it: a revision compared against itself is
`neutral` and introduces no regressions; both revisions are analyzed in the same
context; reverting a change inverts its direction with an equal and opposite
delta; and an improvement stays visible when a pre-existing catastrophic defect
is left unfixed. These are metamorphic properties, so they hold without anyone
labeling what a "good" resource looks like — which is what makes them a check on
the analyzers rather than a restatement of them.

### Behavioral replay corpus

`benchmarks/corpus/behavioral/` holds two revisions of a commit-message
instruction, a two-task suite with deterministic assertions, and a recorded
transcript. It runs in CI, so the behavioral path stays executed rather than
merely covered.

## Behavioral evaluation

The static layers assess how an instruction *reads*. Only this layer measures
what a model *does* with it, and it is the only place the word "performance"
applies.

### Sampling and uncertainty

A single recorded output per task measures one draw from a stochastic process.
Declaring "the candidate improved performance" from two such draws is not a
measurement. A transcript record therefore carries a `samples` array of
repeated draws for the same task under the same instructions, and the result
reports:

- **effect size** — the paired difference in pass rate;
- **a confidence interval** on that difference, from a percentile bootstrap
  that resamples *tasks*, since the task is the unit a claim generalizes over;
- **Wilson score intervals** on each pass rate, because a small suite really
  does produce 5/5 and the normal approximation reports zero width there;
- **an exact McNemar p-value** over paired outcomes. Both revisions answer the
  same tasks, so the pairing is real and only discordant pairs carry
  information — which is also why a suite both revisions pass completely can
  never reach significance however many samples are recorded;
- **the minimum number of discordant pairs** any result would need to reach the
  chosen alpha, because "record more samples" is actionable and "inconclusive"
  alone is not.

`verdict` reports the raw win/loss tally. `decision` additionally asks whether
the difference survives sampling noise: `significance` when at least two samples
per task were recorded, `win-loss` otherwise — with one sample per task there is
no noise estimate to test against, and the payload says so rather than implying
more. `--require-significance` makes the stricter rule mandatory; `--alpha` sets
the level.

The committed corpus reports:

```
Pass rate: 0.13 → 0.93 (effect +0.80, 95% CI [+0.60, +1.00], McNemar p=0.0005)
```

The bootstrap is seeded from the data, so the interval is byte-identical across
runs, machines, and `PYTHONHASHSEED` values. A statistic that moves between runs
cannot gate a merge.

### Running it

The harness never calls a model. An orchestrator records outputs for both
revisions once and commits the transcript; `aiharness behavioral` replays it,
which keeps the evaluation deterministic and runnable in CI without network
access:

```bash
aiharness behavioral --baseline old.md --candidate new.md \
  --tasks tasks.json --transcript recorded.json [--artifacts audit.json] [--json]
```

The task suite declares `provenance` (provider, model, settings,
evaluation_version), an optional `rubric`, and `tasks[]` with an `id`, an
`input`, and `assertions` using the same schema as `.aiharness.json` specs. Each
transcript record carries `task_id`, `variant` (`baseline` or `candidate`), the
`instructions_sha256` it was recorded under, and either `output` (one draw) or
`samples` (repeated draws). Editing either instruction file invalidates its
recordings instead of replaying outputs the new text never produced; a missing
record is an error rather than a silent tie.

Exit status is `1` when the candidate lost on task performance, `0` otherwise.

A cached judgment enables deterministic replay; it does not make the original
model call reproducible or establish semantic truth. A replayed transcript
shows what the recorded model did on those tasks under the settings named in
its provenance — it is not evidence about other models, other tasks, or a rerun
at a different temperature.

## CI

`.github/workflows/aiharness.yml` runs lint, Python 3.10–3.12 tests, the branch
coverage floor, built-wheel install smoke tests, determinism proofs (including
the behavioral replay across hash seeds), the mutation/false-positive/integration
regressions, changed-resource policy gates with SARIF upload to code scanning,
differential repository-graph analysis, and behavioral replay.

`.gitlab-ci.yml` runs the equivalent, publishing `codequality` and `junit`
reports so findings land on the merge request rather than in a job log.

Development and build dependencies are pinned in `constraints.txt`.

### Rule ids are a contract

Suppressions, policies, and stored reports all reference rule ids, so a rename
silently turns every suppression written against it into a no-op. `aiharness
rules --json` publishes the catalog. It is exhaustive for concrete ids and
namespace-based where an adapter composes ids from the resource kind and the
offending field — claiming an exhaustive enumeration of a generative id space
would be a list nobody could keep true. A test scans the source and fails on an
id that is neither enumerated nor covered by a registered namespace.

## Support matrix

| Capability | Status |
|---|---|
| AGENTS.md / CLAUDE.md / GEMINI.md instruction files | Supported by the `agents-md` adapter |
| Open Agent Skills (`SKILL.md`) | Supported by versioned Agent Skills adapter |
| Claude Code skills, agents, commands, rules, settings hooks | Supported by path-scoped versioned adapter |
| Cursor project rules (`.mdc`), including activation reachability | Supported |
| GitHub Copilot instructions and prompt files | Supported |
| MCP server configuration, including inlined-credential detection | Supported |
| Third-party provider adapters | Supported via entry-point plugins |
| Windsurf rules, `.gemini/` | Discovered and linted; schema not pinned |
| Generic Markdown prompts/agents/skills/references | Supported as heuristic lint |
| Relative links, fragments, containment, cycles, orphans | Verified by repository graph |
| Progressive disclosure | Findings plus eager/deferred/transitive footprint |
| Referenced shell/Python syntax | Verified |
| Improve/degrade direction separated from the policy gate | Supported; pinned by metamorphic invariants |
| Differential repository-graph comparison between revisions | Supported via `graph --base` |
| Merge-base change attribution | Supported; a missing merge base is reported |
| Behavioral comparison with effect size, CI, and significance | Supported via recorded multi-sample transcripts |
| Versioned JSON contract (`schema_version`) | Supported on every command |
| SARIF 2.1.0 / GitLab Code Quality / JUnit XML | Supported on every command |
| GitHub Action and GitLab CI template | Shipped |
| Published rule catalog | Supported via `aiharness rules` |
| External URLs | Not probed |
| Model-specific tokenization | Not supported; approximation identity is reported |
| Embedded JSON/TOML/XML/template linting in Markdown | Not yet supported |
| Hook lifecycle semantics beyond declaration shape | Not yet supported |
| Live model execution during evaluation | Not supported; the harness never calls a model |
| Independently labeled held-out quality benchmark | Not yet supported |

## Remaining limitations

These are the boundaries of what the harness can support, stated so that no
result is read as more than it is.

**The heuristic layer is the weakest one.** The 14 lint metrics are lexical.
Ambiguity detection cannot resolve pronouns, scope, precedence, or actor
intent; cross-file duplicate detection needs exact normalized 30-word blocks;
progressive-disclosure thresholds are project defaults awaiting empirical
calibration per provider and resource type. The movement signal is only as good
as the metrics underneath it, and a `mixed` verdict on a genuinely good edit is
a lint precision problem rather than a defect in the change path.

**No independently labeled benchmark exists.** The mutation corpus and the
22-case false-positive corpus are curated regression fixtures whose defects and
detectors share an author. They prove the harness does not regress on known
cases. They are not evidence of accuracy on unseen material, there is no
inter-rater agreement study, and no correlation between static scores and
downstream agent success has been demonstrated. This remains the outstanding
P0 evidence gap.

**Behavioral results generalize only as far as their transcript.** The layer
replays recordings rather than sampling live, so it reports what the recorded
model did on those tasks under the settings named in its provenance. The
confidence interval quantifies sampling variation *within that transcript*; it
says nothing about another model, other tasks, or a rerun at a different
temperature.

**Attribution depends on history being present.** Merge-base resolution needs a
clone that contains the branch point. On a shallow clone the run reports that it
could not find one and falls back to the ref itself; the fallback is announced,
not silent, but the result is then subject to the attribution problem described
above.

**Coverage is bounded by the adapters installed.** A format with no adapter is
linted generically, which catches prose problems and no schema problems.
`supported_standards()` reports what is actually covered — do not infer coverage
from an absence of findings.

Accordingly, this supports deterministic linting, repository validation,
attribution-correct regression gating, and — where a multi-sample transcript
exists — a bounded behavioral performance claim. It must not be represented as
a universal or conclusive evaluator of whether arbitrary AI instructions are
"well written".
