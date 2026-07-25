# master-craft — aiharness

A **deterministic validation-and-gate harness** for AI resources: agents,
skills, prompts, and reference documents. Given a change to a resource it
produces a reproducible **improved / degraded / mixed / neutral** verdict;
given a new resource it produces an **analysis review** of its materials. It
runs as plain scripts — no agent or LLM required — and can prove its own
determinism.

The system is layered, and each layer reports separately (never collapsed
into one score):

1. **Provider schema validation** (authoritative) — a versioned Claude Code
   adapter validates skills, agents, commands, and `settings.json` hooks
   with structured findings and source spans. Unclaimed formats are labeled
   `generic`, explicitly.
2. **Repository validation** (authoritative) — a typed reference graph:
   containment, cycles, fragments, orphans, duplication, script existence
   and syntax, and eager-vs-transitive token footprints.
3. **Deterministic lint metrics** (heuristic) — 14 static analyzers plus a
   separate non-compensable validity status.
4. **Policy gates** — named policy profiles, expectation checks, and inline
   suppressions with mandatory rationale.
5. **Behavioral evaluation** (optional seam) — fixed task sets with
   deterministic assertions first, blinded debiased judging second, full
   provenance and artifacts.

**What it is not:** a measure of downstream model performance, and its
heuristic layer is review pressure, not ground truth — see
[Scope and limitations](#scope-and-limitations).

```
pip install -e ".[dev]"        # install harness + test tooling
python -m pytest               # full suite; fails below 90% coverage
aiharness --version
```

## How the non-deterministic becomes deterministic

The harness never asks a model anything. Three deterministic layers:

**1. Static metrics (heuristic lint).** Fourteen pure analyzers — functions of
the text alone, with no clocks, randomness, network, or environment
dependence:

| Category | Metrics |
|---|---|
| Structure | frontmatter validity (incl. unknown-field detection), heading hierarchy |
| Clarity | sentence length, ambiguous language, hedging language |
| Actionability | imperative instructions, concrete examples, testable assertions |
| Efficiency | length budget (declared chars/4 approximation), redundancy, filler phrases |
| Robustness | unresolved placeholders, contradictory rules, internal + relative link integrity |

Each scores 0–100 with per-resource-type weights, aggregated into a weighted
total.

**2. Validity (non-compensable).** Separately from the score, critical rules
mark a resource **INVALID**: unresolved placeholders, contradictory
always/never rules, broken links, missing/unparseable frontmatter on
agents/skills, and insufficient content (empty files cannot score as
healthy). An invalid resource's grade is capped at F, and a change that
*introduces* a critical failure is verdicted `degraded` no matter how much
the aggregate score rises. Cosmetic polish cannot buy back a broken gate.

**3. Expectation checks (exact, hard).** Binary assertions you declare per
resource in `.aiharness.json`: `must_contain`, `must_not_contain`,
`must_match` / `must_not_match` (length-guarded regex), `required_sections`
(exact normalized heading match — no substring fuzz), `max_tokens`,
`min_score`. Unknown config keys are rejected, not ignored. A failing check
on a candidate force-fails the change (`gate: expectation_failure`).

Every report is hashed over a canonical JSON form (sorted keys, fixed float
precision, no timestamps), so identical inputs produce byte-identical output —
and `aiharness prove` demonstrates it empirically.

## The three surfaces

**1. Local, against your working tree:**

```bash
aiharness analyze prompts/summarize.md            # initial-creation review
aiharness compare prompts/summarize.md --git-base origin/main
aiharness compare new.md --baseline old.md --json # explicit file baseline
aiharness check prompts/summarize.md              # expectation checks only
aiharness graph                                   # repository reference graph
aiharness prove prompts/summarize.md --runs 10    # determinism proof
```

Exit codes: `0` pass, `1` quality gate failed (degraded / failed checks /
non-determinism), `2` usage error — ready for shell scripting.

**2. GitHub CI:** `.github/workflows/aiharness.yml` (SHA-pinned actions,
read-only permissions) runs the test suite on Python 3.10–3.12 with the ≥90%
coverage gate, a built-wheel install smoke test, a cross-seed determinism
proof, and `aiharness ci --base origin/$BASE`, which discovers every changed
resource, compares each against the base branch, emits `::error`/`::notice`
annotations plus a step summary, and fails the build on any degradation.

New resources are **never waved through**: with no baseline to compare
against, a new resource must be valid, meet the score floor
(`new_resource_min_score`, default 70), and pass any matching expectations —
and a missing expectation spec is called out as a warning, not treated as
approval. Deleted resources are skipped explicitly; non-UTF-8 files fail
with a clear message instead of crashing.

**3. Embedded in an orchestrator:** the whole harness is callable as pure
functions returning plain dicts:

```python
from aiharness import review_resource, evaluate_change, run_expectations

verdict = evaluate_change(
    baseline_text=old_prompt, candidate_text=new_prompt,
    name="prompts/summarize.md",
    spec={"must_contain": ["three bullet points"]},
)
verdict["verdict"]          # "improved" | "degraded" | "mixed" | "neutral"
verdict["gate"]             # None | "critical_failure" | "expectation_failure"
verdict["metric_deltas"]    # per-metric movement
verdict["report_markdown"]  # renders the SAME gated verdict as the JSON
```

JSON payload, markdown report, CLI annotations, and exit code are all derived
from the same gated result and cannot disagree.

## What can and cannot be offloaded to scripts

Everything above is script-only. The one thing static analysis fundamentally
cannot do is **semantic behavioral judgment** — knowing that a reworded
instruction actually elicits better model behavior requires executing it
against a model. The harness shrinks that residue to a single pluggable seam:

```python
from aiharness.judge import CachedJudge, majority_vote

judge = CachedJudge(
    my_llm_judge_fn,
    ".aiharness-judge-cache.json",
    provenance={"model": "claude-sonnet-5", "temperature": 0,
                "judge_version": "1", "rubric_version": "1"},
)
decision = judge.compare_debiased(baseline, candidate, rubric)
```

- The cache key covers baseline, candidate, rubric, **and provenance** —
  changing the model, settings, or judge implementation never reuses stale
  decisions, and every entry records the provenance it was produced under.
- Malformed cache entries are recomputed, never silently accepted.
- `compare_debiased` runs both presentation orders and only declares a winner
  when they agree (position-bias guard); `majority_vote` aggregates multiple
  samples, biasing to "tie".
- A committed cache makes CI **replays** deterministic. It does not make the
  original model call reproducible — temperature 0 reduces but does not
  eliminate provider-side nondeterminism, which is exactly why provenance is
  recorded and merge-blocking judgments should use debiasing + multiple
  samples.

## Proving consistency

1. **`aiharness prove <path> --runs N`** — runs the entire analysis pipeline
   N times and verifies all SHA-256 hashes are identical (exit 1 otherwise).
2. **Cross-process, cross-seed tests** — `tests/test_integration.py` executes
   the pipeline in separate Python processes under different `PYTHONHASHSEED`
   values and asserts byte-identical canonical hashes.
3. **The CI determinism job** — repeats the proof on every PR across three
   hash seeds and asserts a single unique hash.

## Mutation regression suite

`benchmarks/corpus` is a versioned single-defect mutation **regression
suite** (10 defect classes across prompt, agent, and reference resources,
plus hard-negative fixtures).
`tests/test_benchmark.py` enforces: ranking accuracy 1.0 (clean always
outscores mutated), every mutation verdicted `degraded`, critical classes
tripping the non-compensable gate, metamorphic asymmetry (reverting a defect
is never `degraded`), and resistance to obvious gaming (assertion spam,
irrelevant code fences, example-heading spam, emptying the file, and
formatting-only changes). See `benchmarks/README.md` for the honest scope of
what this does and does not establish.

## Provider adapters, repository graph, and offloading

**Claude Code adapter** (`claude-code@2026-07`, versioned): schema validation
for skills (`SKILL.md`), subagents (`agents/*.md`), slash commands
(`commands/*.md`), and the `hooks` section of `.claude/settings.json`.
Validates required/allowed frontmatter fields, name format and length,
description length, tool names (unknown tools are warnings — tool sets
evolve), model aliases, agent colors, skill directory naming, and hook event
names/shapes. Findings are structured — stable rule id, severity, confidence,
analysis type, source line, standard version, remediation — and error-severity
schema findings gate: a change that introduces one is `degraded`
(`gate: schema_failure`), and they are never inline-suppressible.

**Repository graph** (`aiharness graph`): builds the typed reference graph
across resources and validates containment after canonical path resolution
(symlink/`..` escapes are errors), file-vs-directory targets, fragments in
linked documents, cycles, chain depth, orphan references, duplicated 30+
word content blocks, and reports eager vs. transitive token footprints per
entrypoint (progressive disclosure).

**Script/offloading analysis**: scripts referenced by a resource must exist
and pass syntax checks (`bash -n` / Python `compile()`) — errors; missing
shebang or exec bit — warnings. Separately, instructions describing
deterministic operations (parse/count/sort/hash/…) get an *informational*
finding (confidence 0.5) suggesting a script or hook — a review prompt,
never a gate.

## Policies and suppressions

Named policy profiles decide how gates apply per resource class: built-ins
`default` (floor 70, fail on degraded), `strict` (floor 85, fail on mixed
too), `advisory` (report, never fail), plus project-defined profiles under
`policies` in `.aiharness.json`, referenced per resource via
`"policy": "name"`.

False positives in *heuristic* rules have a governed escape hatch:

```markdown
<!-- aiharness-ignore robustness.placeholders reason="documents template syntax" expires="2026-12-31" -->
```

A rationale is mandatory (reasonless suppressions are recorded but not
applied); expiry is enforced only when a date is supplied (`as_of`), keeping
default analysis a pure function of the text. Suppressions are listed in
every report. Error-severity schema/repository findings cannot be suppressed.

## Behavioral evaluation (optional)

`aiharness.behavioral.run_behavioral_eval` runs baseline and candidate
instructions over the same fixed task set on a caller-supplied model
callable: deterministic assertions decide each task first; assertion ties go
to a blinded, order-swapped judge (`CachedJudge.compare_debiased`). Output is
win/loss/tie per task with an aggregate verdict, recorded provenance, and an
optional artifacts file for audit. Behavioral results are reported separately
from static validity. With a deterministic model callable (recorded or
cached), the entire evaluation replays byte-identically.

## Support matrix

| Capability | Status |
|---|---|
| Generic markdown/prose resources (prompt, agent, skill, reference) | Supported |
| Claude Code skills, agents, commands, settings hooks (`claude-code@2026-07`) | Supported — versioned schema adapter with source spans |
| YAML frontmatter subset (scalars, quoted strings, inline/block lists, bools, ints) | Supported; anything else is reported as a parse finding |
| Same-document anchor links | Verified |
| Relative file links, fragments in linked docs, containment, cycles, orphans | Verified via `aiharness graph` (and per-file when analyzing from disk) |
| Referenced shell/Python script existence + syntax | Verified (`bash -n`, `compile()`) |
| Progressive disclosure | Token-footprint reporting (eager vs. transitive) — advisory |
| External URLs | Never probed |
| Token estimate | chars/4 approximation, identity declared in output; not a model tokenizer |
| OpenAI/Codex, Copilot, Cursor, Gemini CLI formats; MCP schemas | **Not supported** — such files fall back to `generic` heuristics, labeled as such |
| Embedded JSON/TOML/XML/template linting inside resources | **Not supported** |
| Hook lifecycle *semantics* (beyond settings.json shape/event validation) | **Not supported** |

## Scope and limitations

Read this before treating a verdict as truth:

- **The mutation corpus is a regression suite, not an accuracy benchmark.**
  It proves the analyzers detect the defect classes they claim (including
  hard negatives: template syntax in code regions, conditional always/never
  rules) and resist obvious gaming. It does **not** prove correlation with
  human quality judgment or downstream task success — that requires
  independently labeled corpora and task-level evals (the behavioral layer
  is the seam for the latter).
- **Known evasions:** paraphrased duplication within a single file
  (cross-file 30+ word blocks *are* caught by `graph`), semantically vacuous
  imperatives, ambiguity beyond the phrase lists (pronoun/scope/precedence
  ambiguity), and hedging that is legitimately required for conditional
  instructions (suppressible with rationale).
- **Contradiction detection is heuristic** and deliberately *not* a validity
  gate — conditional rules ("Always X in staging" / "Never X in
  production") would be false positives. It is weighted heavily in the
  score instead.
- **Interpretation:** schema/repository errors and INVALID are hard stops;
  `degraded` fails by policy; `mixed` is a human-review flag;
  `improved`/`neutral` are advisory. Encode the properties you actually care
  about as expectation checks — those are exact.

## Repository layout

```
aiharness/            the harness package (stdlib-only at runtime)
  detect.py           resource loading + type detection
  frontmatter.py      minimal deterministic YAML-subset parser
  findings.py         structured finding model (rule id, severity, spans)
  providers/          provider adapters (claude_code: versioned schema)
  repograph.py        repository reference graph + progressive disclosure
  offload.py          script validation + offloading-opportunity detection
  metrics.py          the 14 static analyzers
  scorecard.py        weighted aggregation + validity + suppressions
  comparison.py       delta computation + verdicts + critical gates
  expectations.py     golden checks + policies + validated config
  suppressions.py     inline aiharness-ignore comments
  review.py           markdown rendering (always the gated verdict)
  determinism.py      canonical JSON, hashing, proof engine
  judge.py            provenance-aware cached judge + debiasing
  behavioral.py       optional task-set behavioral evaluation
  orchestrator.py     embedding API (review_resource / evaluate_change)
  gitdiff.py          git baseline resolution + changed-file discovery
  cli.py              analyze / compare / check / graph / prove / ci
tests/                390+ tests, ≥90% coverage enforced
benchmarks/           mutation regression suite + hard negatives
examples/             sample agent, skill, and prompt resources
constraints.txt       pinned dev/build tool versions for CI
.aiharness.json       this repo's own resource globs + expectations
```
