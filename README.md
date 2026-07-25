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
aiharness ci --base origin/main
```

Exit codes are `0` for pass, `1` for a failed quality/policy gate, and `2` for a
usage or configuration error.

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

## Behavioral evaluation

`run_behavioral_eval` can execute baseline and candidate instructions over the
same fixed tasks. Deterministic assertions decide first. Ties may be evaluated
by a provenance-aware, content-addressed, order-swapped judge. Model and judge
provenance is mandatory, JSON-safe, included in cache keys, and checked again
on cache reads. Artifacts record model/provider/version, settings, rubric
version, and decisions.

A cached judgment enables deterministic replay; it does not make the original
model call deterministic or establish semantic truth.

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
- repository graph analysis.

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
- Static evaluation cannot demonstrate improved model behavior; use behavioral
  tasks and independent reviewers for that claim.
