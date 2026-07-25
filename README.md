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
aiharness graph --repo .
aiharness prove prompts/summarize.md --runs 10
aiharness behavioral --baseline old.md --candidate new.md \
  --tasks tasks.json --transcript recorded.json
aiharness ci --base origin/main
```

Exit codes are `0` for pass, `1` for a failed quality/policy gate, and `2` for a
usage or configuration error.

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

Three properties make that signal trustworthy, each pinned by the metamorphic
suite in `tests/test_change_invariants.py`:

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
- **Improvement stays visible under the cap.** The reported `total` saturates at
  the catastrophic cap, so two revisions that share one unfixed catastrophic
  metric report identical totals. Direction is measured on `uncapped_total`
  instead, which keeps real progress on every other metric visible while the cap
  still governs the reported score and grade.

Repairs are reported explicitly as well: `resolved_criticals` and
`resolved_validation_errors` list the defects the change fixed, so improvement in
the authoritative layers is visible rather than merely "not a regression".

## Architecture

### 1. Provider adapters

The Claude Code adapter is pinned as `claude-code@2026-07-25` and detects only
Claude-owned locations:

- `.claude/skills/**/SKILL.md` skills;
- `.claude/agents/*.md` subagents;
- `.claude/commands/*.md` commands;
- `.claude/rules/**/*.md` path-scoped or unconditional rules;
- `.claude/settings.json` and `.claude/settings.local.json` hook declarations.

Required fields, malformed known values, invalid or duplicate-key JSON, invalid
hook shapes, and invalid known-field types are authoritative errors. Unknown
frontmatter fields are **forward-compatibility warnings**: provider schemas
evolve, so an unknown field is suppressible with rationale after it is verified
against current provider documentation.

The generic frontmatter metric does not maintain a second field allowlist. The
provider adapter is the single owner of versioned provider fields. The snapshot
covers the current Claude skill fields, subagent fields, rule path scoping,
hook lifecycle events, and command/HTTP/MCP/prompt/agent hook types. Claude
skills correctly treat all frontmatter fields as optional and `description` as
recommended.

A separate adapter validates provider-neutral `SKILL.md` files against the
[Agent Skills specification](https://agentskills.io/specification), including
required metadata, limits, directory/name agreement, nested metadata, and
optional-field types. This prevents a generic Codex/OpenAI-compatible skill
from being mislabeled as Claude.

Frontmatter is parsed with a safe YAML parser. Nested mappings, block scalars,
and lists are supported; duplicate keys, non-mapping roots, and non-string
top-level keys fail closed. Timestamp-looking values remain strings so reports
are JSON-safe.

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

`run_behavioral_eval` executes baseline and candidate instructions over the same
fixed tasks. Deterministic assertions decide first. Ties may be evaluated by a
provenance-aware, content-addressed, order-swapped judge. Model and judge
provenance is mandatory, JSON-safe, included in cache keys, and checked again on
cache reads. Artifacts record model/provider/version, settings, rubric version,
and decisions.

### Running it from the CLI

The harness never calls a model itself. An orchestrator records outputs for both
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
transcript record carries `task_id`, `variant` (`baseline` or `candidate`),
`output`, and the `instructions_sha256` it was recorded under. Editing either
instruction file invalidates its recordings instead of replaying outputs the new
text never produced; a missing record is an error rather than a silent tie.

Exit status is `1` when the candidate lost on task performance, `0` otherwise.
`benchmarks/corpus/behavioral/` holds a committed suite that runs in CI.

A cached judgment enables deterministic replay; it does not make the original
model call deterministic or establish semantic truth. A replayed transcript
shows what the recorded model did on those tasks — it is not evidence about
other models, other tasks, or a rerun at a different temperature.

## CI

The GitHub workflow uses SHA-pinned actions and read-only contents permission.
It runs:

- lint;
- Python 3.10–3.12 tests;
- the branch-coverage floor;
- built-wheel installation smoke tests;
- determinism proofs;
- mutation, false-positive, and integration regressions;
- changed-resource policy gates;
- repository graph analysis;
- behavioral replay of the committed transcript.

Development/build dependencies are constrained in `constraints.txt`.

## Support matrix

| Capability | Status |
|---|---|
| Generic Markdown prompts/agents/skills/references | Supported as heuristic lint |
| Open Agent Skills (`SKILL.md`) | Supported by versioned Agent Skills adapter |
| Claude Code skills, agents, commands, settings hooks | Supported by path-scoped versioned adapter |
| AGENTS.md and CLAUDE.md | Discovered and assessed as generic instructions |
| Claude `.claude/rules` | Supported by path-scoped schema validation and generic lint |
| Block-scalar frontmatter | Supported |
| Nested YAML mappings and duplicate-key rejection | Supported |
| Relative links, fragments, containment, cycles, orphans | Verified by repository graph |
| Progressive disclosure | Findings plus eager/deferred/transitive footprint |
| Referenced shell/Python syntax | Verified |
| Deterministic-offload opportunities | Confidence-qualified review findings |
| External URLs | Not probed |
| Model-specific tokenization | Not supported; approximation identity is reported |
| Provider-specific Copilot, Cursor, Gemini, and MCP schemas | Not yet supported |
| Embedded JSON/TOML/XML/template linting in Markdown | Not yet supported |
| Hook lifecycle semantics beyond declaration shape | Not yet supported |
| Improve/degrade direction separated from the policy gate | Supported; pinned by metamorphic invariants |
| Behavioral comparison from the CLI | Supported via committed recorded transcripts |
| Live model execution during evaluation | Not supported; the harness never calls a model |
| Differential repository-graph comparison between revisions | Not yet supported |
| Independently labeled held-out quality benchmark | Not yet supported |

## Remaining limitations

- Cross-file duplicate detection currently requires exact normalized 30+ word
  blocks; near-duplicate semantic detection remains future work.
- Ambiguity detection remains lexical and cannot fully resolve pronouns, scope,
  precedence, or actor intent.
- Progressive-disclosure thresholds are project defaults and require empirical
  calibration by provider and resource type.
- The 14-case curated corpus controls known false positives but is not external
  human validation.
- Static evaluation cannot demonstrate improved model behavior. The behavioral
  layer can, but only for the recorded model, tasks, and settings named in its
  provenance — it replays recordings and does not sample, so it reports no
  uncertainty interval and generalizes to nothing beyond that transcript.
- Repository-graph analysis is absolute rather than differential: `graph` reports
  the current state of the reference tree, so a change that adds a cycle or
  inflates an eager token footprint is caught as an error on the candidate, not
  as a measured regression against the base revision.
