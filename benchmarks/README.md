# Mutation regression suite

A versioned, single-defect mutation **regression suite** for the
harness's deterministic analyzers — deliberately *not* called an
accuracy benchmark: the defects, fixtures, and detectors share authors,
so a perfect score here demonstrates regression protection and defect-
class coverage, not general assessment accuracy. Each pair in
`corpus/manifest.json` is a clean resource plus a copy with exactly one
injected defect class; `corpus/negatives/` holds hard negatives that
must NOT be flagged as invalid (template syntax documented in code
regions, conditional always/never rules).

## Properties enforced by `tests/test_benchmark.py`

- **Ranking accuracy 1.0** — every clean resource outscores its mutation.
- **Detection** — every clean → mutated comparison has a negative total delta
  and is never `improved`; all isolated non-contradiction mutations are
  `degraded`.
- **Non-compensability** — critical defect classes (placeholders,
  missing/invalid frontmatter, and broken anchors) trip the
  critical gate independent of the aggregate score.
- **Metamorphic asymmetry** — reverting a defect is never verdicted
  `degraded` and never introduces a critical regression.
- **Gaming resistance** — assertion spam, irrelevant code fences,
  example-heading spam, and emptying the resource must not produce an
  `improved` verdict; formatting-only changes stay `neutral`.

## Defect classes (v1.1.0)

| Class | Critical | Detector exercised |
|---|---|---|
| placeholder_injection | yes | robustness.placeholders |
| vagueness_rewrite | no | clarity.ambiguity |
| hedging_rewrite | no | clarity.hedging |
| filler_injection | no | efficiency.filler |
| redundancy_duplication | no | efficiency.redundancy |
| runon_sentences | no | clarity.sentence_length |
| frontmatter_removal | yes | structure.frontmatter |
| contradiction_injection | no | robustness.contradictions |
| broken_anchor | yes | robustness.links |
| heading_skip | no | structure.headings |

## Honest scope

These labels are **constructed by mutation**, not human-annotated. This
benchmark demonstrates that the analyzers detect the defect classes they
claim to detect and resist the obvious gaming strategies — it does *not*
demonstrate correlation with human quality judgment or downstream model
performance. Those require human-labeled corpora and task-level
evaluations, which are explicitly out of scope for the deterministic
core (see the README's "Scope and limitations" section). Known
undetected evasions include paraphrased duplication and semantically
vacuous but grammatically imperative instructions.

## Extending the corpus

Add a clean/mutated pair under `corpus/`, register it in
`manifest.json` with a `defect` label and `critical` flag, and bump the
manifest `version`. The test suite picks it up automatically; all
properties above must hold for the new pair or the suite fails.
