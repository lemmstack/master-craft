# Benchmark and regression corpora

[Project documentation](../docs/README.md) ·
[Validation and limitations](../docs/validation-and-limitations.md) ·
[Behavioral evaluation](../docs/behavioral-evaluation.md)

These fixtures protect known behavior. They are deliberately not presented as
an accuracy benchmark because fixtures, labels, and detectors share authors.

## Corpus map

```mermaid
flowchart TD
    A["Clean resources"] --> B["Single-defect mutations"]
    C["Legitimate hard negatives"] --> D["False-positive regression"]
    E["Skill, references, script, hook"] --> F["Cross-layer integration"]
    G["Baseline and candidate outputs"] --> H["Behavioral replay"]
```

| Location | Purpose |
|---|---|
| `corpus/manifest.json` | Versioned clean/mutated pair registry |
| `corpus/clean/` | Source resources for mutations |
| `corpus/mutated/` | One constructed defect per file |
| `corpus/negatives/` | Small analyzer-specific hard negatives |
| `false_positive_corpus/cases.json` | 22 distinct cases across 17 provider/precision categories |
| `corpus/integration/` | Claude skill, references, validator script, and settings hook |
| `corpus/behavioral/` | Instruction revisions, task suite, and multi-sample transcript |
| `corpus/agent/` | Agent revisions and a version 2 trace transcript with tool calls |

## Mutation suite

Manifest version `1.1.0` contains 10 defect pairs:

| Defect | Critical | Detector |
|---|:---:|---|
| `placeholder_injection` | ✓ | `robustness.placeholders` |
| `vagueness_rewrite` | — | `clarity.ambiguity` |
| `hedging_rewrite` | — | `clarity.hedging` |
| `filler_injection` | — | `efficiency.filler` |
| `redundancy_duplication` | — | `efficiency.redundancy` |
| `runon_sentences` | — | `clarity.sentence_length` |
| `frontmatter_removal` | ✓ | `structure.frontmatter` |
| `contradiction_injection` | — | `robustness.contradictions` |
| `broken_anchor` | ✓ | `robustness.links` |
| `heading_skip` | — | `structure.headings` |

`tests/test_benchmark.py` enforces:

- every clean resource outscores its mutation;
- every mutation has a negative total delta and is never improved;
- critical defects trip a non-compensable gate;
- reverting a defect is never degraded;
- assertion spam, irrelevant code fences, example-heading spam, and emptying a
  resource cannot manufacture improvement;
- formatting-only changes remain neutral.

## False-positive suite

The 22 cases cover 17 categories including operative-text exclusions, Agent
Skills, Claude resources and hooks, AGENTS.md/GEMINI.md discovery, Cursor,
Copilot, MCP, external links, and script declarations.

The standing tests enforce:

- unique content and category breadth;
- expected provider attribution;
- valid provider schema where required;
- hard negatives do not receive invalid/F outcomes;
- real declarations remain detectable while examples stay excluded.

These cases were curated around known risks. They do not provide a general
false-positive rate.

## Behavioral fixture

`corpus/behavioral/` contains eight tasks with five recorded samples per variant.
The replay exercises assertion pass rates, exact McNemar testing over tasks,
task-level bootstrap intervals, provenance validation, and deterministic output
across hash seeds.

Eight is a floor, not a style choice: the exact two-sided test needs at least
six discordant tasks to reach `alpha=0.05`, so a smaller fixture could not
demonstrate the significance path at all. Adding samples to fewer tasks does not
substitute — see [unit of analysis](../docs/behavioral-evaluation.md#unit-of-analysis).

The recordings show behavior only for those tasks and settings. See
[Behavioral evaluation](../docs/behavioral-evaluation.md) before adding or
interpreting a transcript.

## Agent trace fixture

`corpus/agent/` contains eight tasks with five recorded episodes per variant in
a version 2 transcript. The two revisions differ in whether the agent is told
to read `references/rollback.md` before acting, so the fixture exercises tool
assertions, step budgets, terminal states, environment provenance, and usage
accounting — none of which a text-only transcript can express.

The suite deliberately does *not* assert `no_tool_errors`: the candidate halts
on a rejected push (recording an errored call) while the baseline force-pushes
past it (recording none), so that assertion would reward the reckless revision.

## Extend the mutation corpus

1. Add a clean file under `corpus/clean/` or reuse an existing clean source.
2. Add a copy under `corpus/mutated/` with exactly one injected defect.
3. Register the pair in `corpus/manifest.json` with `defect`, `critical`, and
   `path_hint`.
4. Bump the manifest version.
5. Run `python -m pytest tests/test_benchmark.py`.
6. Add a hard negative when the detector could plausibly flag valid text.

## Extend the false-positive corpus

1. Add a unique case object to `false_positive_corpus/cases.json`.
2. Use a realistic logical `path` so provider detection is exercised.
3. Declare the expected provider and allowed outcome.
4. Prefer a new category when the case covers a genuinely distinct risk.
5. Run the precision, provider, and full test suites.

## Honest scope

The corpora demonstrate regression protection, known defect-class coverage, and
resistance to selected gaming strategies. They do not demonstrate human
agreement, accuracy on unseen resources, or correlation with downstream model
success. An independently labeled held-out corpus remains the primary evidence
gap.
