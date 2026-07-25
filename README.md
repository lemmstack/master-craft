# master-craft — aiharness

A **deterministic lint-and-gate harness** for AI resources: agents, skills,
prompts, and reference documents. Given a change to a resource it produces a
reproducible **improved / degraded / mixed / neutral** verdict; given a new
resource it produces an **analysis review** of its materials. It runs as plain
scripts — no agent or LLM required — and can prove its own determinism.

**What it is:** deterministic static analysis (a lint score), a separate
non-compensable validity status, hard expectation gates you declare yourself,
and a provenance-aware seam for plugging in model-based judgment.

**What it is not:** a measure of downstream model performance. Heuristic
scores are review pressure, not ground truth — see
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

## Benchmark: what the analyzers demonstrably detect

`benchmarks/corpus` is a versioned single-defect mutation benchmark
(10 defect classes across prompt, agent, and reference resources).
`tests/test_benchmark.py` enforces: ranking accuracy 1.0 (clean always
outscores mutated), every mutation verdicted `degraded`, critical classes
tripping the non-compensable gate, metamorphic asymmetry (reverting a defect
is never `degraded`), and resistance to obvious gaming (assertion spam,
irrelevant code fences, example-heading spam, emptying the file, and
formatting-only changes). See `benchmarks/README.md` for the honest scope of
what this does and does not establish.

## Support matrix

| Capability | Status |
|---|---|
| Generic markdown/prose resources (prompt, agent, skill, reference) | Supported |
| Claude Code-style agent/skill frontmatter (required + known-field validation) | Supported (field-level; not a full schema) |
| YAML frontmatter subset (scalars, quoted strings, inline/block lists, bools, ints) | Supported; anything else is reported as a parse finding |
| Same-document anchor links | Verified |
| Relative file links | Verified when analyzing from disk; skipped for in-memory text |
| External URLs | Never probed |
| Token estimate | chars/4 approximation, identity declared in output; not a model tokenizer |
| OpenAI/Codex, Copilot, Cursor, Gemini CLI formats; MCP schemas | **Not supported** — unknown fields are flagged, no schema validation |
| Embedded code/JSON/regex linting, hook/script execution checks | **Not supported** |
| Repository-level reference graphs, progressive-disclosure analysis | **Not supported** |

## Scope and limitations

Read this before treating a verdict as truth:

- **Heuristic scores are calibrated for review pressure, not correlation
  with model performance.** The benchmark proves the analyzers detect the
  defect classes they claim and resist obvious gaming. It does **not** prove
  correlation with human quality judgment or downstream task success — that
  requires human-labeled corpora and task-level evals, which are out of
  scope for the deterministic core and belong in the judge seam.
- **Known evasions:** paraphrased duplication (redundancy detects exact
  normalized duplicates only), semantically vacuous imperatives, ambiguity
  beyond the phrase lists (pronoun/scope/precedence ambiguity), and hedging
  that is legitimately required for conditional instructions.
- **Interpretation:** treat `degraded` and INVALID as hard stops, `mixed` as
  a human-review flag, `improved`/`neutral` as advisory. Encode the
  properties you actually care about as expectation checks — those are exact.

## Repository layout

```
aiharness/            the harness package (stdlib-only at runtime)
  detect.py           resource loading + type detection
  frontmatter.py      minimal deterministic YAML-subset parser
  metrics.py          the 14 static analyzers
  scorecard.py        weighted aggregation + validity + grades
  comparison.py       delta computation + verdicts + critical gates
  expectations.py     golden checks + validated .aiharness.json config
  review.py           markdown rendering (always the gated verdict)
  determinism.py      canonical JSON, hashing, proof engine
  judge.py            optional cached LLM-judge seam (provenance-aware)
  orchestrator.py     embedding API (review_resource / evaluate_change)
  gitdiff.py          git baseline resolution + changed-file discovery
  cli.py              analyze / compare / check / prove / ci
tests/                300+ tests, ≥90% coverage enforced
benchmarks/           versioned mutation benchmark + adversarial corpus
examples/             sample agent, skill, and prompt resources
.aiharness.json       this repo's own resource globs + expectations
```
