# master-craft — aiharness

A deterministic testing harness for AI resources: **agents, skills, prompts,
and reference documents**. Given a change to a resource it produces a
reproducible **improved / degraded / mixed / neutral** verdict; given a new
resource it produces an **analysis review** of its materials. It runs as plain
scripts — no agent or LLM required — and can prove its own determinism.

```
pip install -e ".[dev]"        # install harness + test tooling
python -m pytest               # full suite; fails below 90% coverage
aiharness --version
```

## How the non-deterministic becomes deterministic

The harness never asks a model anything. It scores resources with **pure
static analyzers** — functions of the text alone, with no clocks, randomness,
network, or environment dependence — and turns quality into numbers you can
diff:

| Category | Metrics |
|---|---|
| Structure | frontmatter validity, heading hierarchy |
| Clarity | sentence length, ambiguous language, hedging language |
| Actionability | imperative instructions, concrete examples, testable assertions |
| Efficiency | length budget, redundancy, filler phrases |
| Robustness | unresolved placeholders, contradictory rules, internal link integrity |

Each metric scores 0–100 with a per-resource-type weight (a prompt is not
graded like a reference doc). The weighted total plus per-metric deltas drive
the verdict. On top of the heuristics sit **expectation checks** — hard,
binary assertions you declare per resource in `.aiharness.json`
(`must_contain`, `must_not_match`, `required_sections`, `max_tokens`,
`min_score`, …). A failed expectation on the candidate version force-fails the
change (`gate: expectation_failure`) regardless of metric movement.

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

**2. GitHub CI:** `.github/workflows/aiharness.yml` runs three jobs — the
test suite with the ≥90% coverage gate, a cross-seed determinism proof, and
`aiharness ci --base origin/$BASE`, which discovers every changed resource
(via the `resource_globs` in `.aiharness.json`), compares each against the
base branch, emits `::error`/`::notice` annotations and a step summary, and
fails the build on any degradation.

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
verdict["metric_deltas"]    # per-metric movement
verdict["report_markdown"]  # human-readable evaluation

review = review_resource(text=new_agent, name="agents/planner.md")
review["scorecard"], review["report_markdown"]
```

An orchestrator agent that just drafted a prompt revision calls
`evaluate_change` before accepting it; a supervisor calls `review_resource`
on newly created materials. No subprocess needed, though the CLI works too.

## What can and cannot be offloaded to scripts

Everything above is script-only. The one thing static analysis fundamentally
cannot do is **semantic behavioral judgment** — knowing that a reworded
instruction actually elicits better model behavior requires executing it
against a model. The harness shrinks that residue to a single pluggable seam:

```python
from aiharness.judge import CachedJudge, majority_vote

judge = CachedJudge(my_llm_judge_fn, ".aiharness-judge-cache.json")
decision = judge.compare(baseline, candidate, rubric="Which elicits more precise output?")
```

`CachedJudge` content-addresses every decision (SHA-256 of baseline +
candidate + rubric). Run the LLM judge once — at temperature 0 — commit the
cache file, and every CI replay of that comparison is fully deterministic and
model-free. `majority_vote` aggregates multiple samples/rubrics and biases to
"tie" on ambiguity. The deterministic core never imports or requires any of
this.

## Proving consistency

Three independent mechanisms:

1. **`aiharness prove <path> --runs N`** — runs the entire analysis pipeline
   N times and verifies all SHA-256 hashes are identical (exit 1 otherwise).
2. **Cross-process, cross-seed tests** — `tests/test_integration.py` executes
   the pipeline in separate Python processes under different `PYTHONHASHSEED`
   values (which randomizes hash iteration order between processes) and
   asserts byte-identical canonical hashes.
3. **The CI determinism job** — repeats the proof on every PR across three
   hash seeds and asserts a single unique hash.

## Repository layout

```
aiharness/            the harness package (stdlib-only at runtime)
  detect.py           resource loading + type detection
  frontmatter.py      minimal deterministic YAML-subset parser
  metrics.py          the 14 static analyzers
  scorecard.py        weighted aggregation + grades
  comparison.py       delta computation + verdicts
  expectations.py     golden checks + .aiharness.json config
  review.py           markdown report rendering
  determinism.py      canonical JSON, hashing, proof engine
  judge.py            optional cached LLM-judge seam
  orchestrator.py     embedding API (review_resource / evaluate_change)
  gitdiff.py          git baseline resolution + changed-file discovery
  cli.py              analyze / compare / check / prove / ci
tests/                211 tests, ≥90% coverage enforced
examples/             sample agent, skill, and prompt resources
.aiharness.json       this repo's own resource globs + expectations
```

## Interpreting verdicts

- **improved / degraded** — the weighted total moved beyond the neutral band
  (default ±1.0, configurable via `neutral_band`).
- **mixed** — the total stayed inside the band but individual metrics moved
  ≥5 points in *both* directions; a human should look.
- **neutral** — nothing moved meaningfully (e.g. cosmetic rewording).

The heuristics are calibrated for review pressure, not absolute truth: treat
a `degraded` verdict as a hard stop, `mixed` as a review flag, and pair the
metrics with expectation checks for the properties you actually care about —
those are exact.
