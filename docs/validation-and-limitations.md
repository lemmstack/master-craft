# Validation and limitations

[Documentation home](README.md) · [Benchmark corpus](../benchmarks/README.md) ·
[Behavioral evaluation](behavioral-evaluation.md)

The evidence suite is designed to prevent regression and overclaiming. Different
tests support different claims; no single score establishes universal
instruction quality.

## Evidence layers

```mermaid
flowchart TD
    A["Unit and schema tests"] --> B["Known-rule correctness"]
    B --> C["Mutation regressions"]
    C --> D["Hard-negative precision cases"]
    D --> E["Cross-layer integration fixtures"]
    E --> F["Change-attribution invariants"]
    F --> G["Recorded behavioral tasks"]
    G --> H["Independent human benchmark: not yet present"]
```

| Evidence | What it supports | What it does not support |
|---|---|---|
| Unit/provider tests | Implemented rules behave as specified on covered cases | Completeness of provider coverage |
| Mutation corpus | Known injected defect classes rank below their clean source | Accuracy on unseen resources |
| False-positive corpus | Selected legitimate patterns remain clean | A general false-positive rate |
| Integration fixture | Providers, references, scripts, hooks, and offload analysis work together | Real-world repository prevalence |
| Metamorphic invariants | Direction and attribution obey properties independent of labels | Semantic quality of the underlying metrics |
| Behavioral transcript | Recorded task outcomes and within-transcript uncertainty | Other models, tasks, settings, or future reruns |
| Agent trace fixture | Tool-call, budget, and terminal-state grading over recorded episodes | That any live agent behaves as the fixture does |
| Triggering corpus | That description collisions are detected and that rewriting them can improve recorded selection | A general selection accuracy rate |
| Adversarial corpus | That constructions the lexical layer cannot rank are declared rather than reported as neutral | That the lexical layer can rank them |
| Discrimination report | Measured separation per layer over labelled pairs, with intervals | Anything about a model, or about resources not in the corpus |

## Automated quality gates

The project CI exercises:

| Gate | Coverage |
|---|---|
| Ruff | Package and test source |
| Pytest | Python 3.10, 3.11, and 3.12 |
| Coverage | At least 90% branch coverage |
| Wheel smoke test | Build, clean installation, CLI version, analysis, determinism |
| Static determinism | Repeated analysis across `PYTHONHASHSEED` 0, 1, and 42 |
| Behavioral determinism | Identical replay/statistics digest across hash seeds |
| Agent trace determinism | Identical tool-call grading digest across hash seeds |
| Resource gate | Changed AI resources against the branch point |
| Repository graph | Differential full-tree findings |
| Skill selection risk | Catalog collision, class-level collision, and coverage statement |
| Falsification suite | Semantic inversion, additive padding, cross-vocabulary contradiction, semantic collision |
| Layer discrimination | Honest coverage 16/16 with zero silent failures, report regenerated and diffed |
| Report exporters | SARIF, Code Quality, and JUnit structure |
| Rule catalog | Emitted concrete IDs and generative namespaces are registered |
| Replay isolation | No core module imports the collection layer |

Development commands:

```bash
python -m pip install -c constraints.txt -e ".[dev]"
ruff check aiharness tests
python -m pytest
python -m pip install -c constraints.txt build
python -m build --wheel
```

## Mutation regression corpus

`benchmarks/corpus/manifest.json` version `1.1.0` defines 10 clean/mutated
pairs. Each mutation injects exactly one constructed defect.

Enforced properties include:

- every clean resource outscores its mutation;
- every mutation has a negative total delta and is never improved;
- critical mutations trip the non-compensable gate;
- reverting a mutation is never degraded;
- formatting-only edits remain neutral;
- assertion spam, irrelevant code fences, example-heading spam, and emptying a
  resource cannot manufacture an improvement.

These labels and detectors share authors. A perfect mutation ranking is
regression evidence, not an empirical accuracy estimate.

## False-positive corpus

`benchmarks/false_positive_corpus/cases.json` currently holds 22 distinct cases
across 17 categories:

| Coverage group | Representative hard negatives |
|---|---|
| Operative-text exclusions | Template syntax in code, documented links, quoted conditional language |
| Deterministic offload | Real fenced workflow commands vs. example-only scripts |
| Open formats | AGENTS.md/GEMINI.md discovery and Agent Skills metadata |
| Claude Code | Optional skill/command frontmatter, current agent fields, hook events and types |
| Cursor | Glob-attached and always-applied rules |
| Copilot | Scoped instructions, agent prompts, repository instructions |
| MCP | Stdio/remote servers and VS Code `servers` key |

The corpus enforces content uniqueness, category breadth, provider attribution,
valid schema expectations, and an acceptable score floor. Because cases were
curated in response to known risks, they do not yield a population-level
precision number.

## Integration and invariant tests

The headline integration fixture combines:

- a Claude skill;
- a `references/` subtree;
- a deterministic Python validator;
- a valid `.claude/settings.json` command hook.

The test asserts graph edges, provider validation, script syntax, hook script
resolution, and offload findings together.

Metamorphic tests assert properties that should hold for arbitrary analyzer
scores:

| Invariant | Expected property |
|---|---|
| Identity | A revision compared with itself is neutral |
| Reversal | Reverting a change inverts direction and score delta |
| Symmetry | Both revisions receive the same logical path and disk context |
| Location independence | Checkout directory names do not change type |
| Catastrophic cap | A shared severe defect does not hide unrelated movement |
| Suppression immunity | Adding only suppressions is not an improvement |
| Branch attribution | Only files changed since the merge base are evaluated |
| Policy specificity | Exact path beats glob; narrower glob beats catch-all |

These are stronger checks on comparison mechanics than another set of hand-
labeled good/bad prompts, but they do not validate the semantic detectors.

## Supported claims

| Claim | Support |
|---|---|
| “The same static input produces the same result.” | Supported by repeat/hash-seed determinism tests |
| “Covered provider fields and repository facts are validated.” | Supported within the pinned adapter/rule snapshot |
| “This change introduced or resolved a covered failure.” | Supported when full Git history and symmetric context are available |
| “Known mutation and hard-negative fixtures do not regress.” | Supported |
| “The candidate changed behavior on these recorded tasks.” | Supported, bounded by transcript provenance and statistics |
| “On the 16 pairs in the adversarial corpus, a change no layer could rank was refused by the strict policy rather than accepted.” | Supported — 16/16, zero silent acceptances, over 7 independent constructions. It is a corpus-bounded claim, not a general one: the corpus is constructed, several pairs are variations on one another, and no held-out sample exists |
| “Every unrankable change is declared.” | Not supported — the claim holds for the constructions in the corpus and has not been measured on real resources |
| “The default policy blocks an unassessed change.” | Not supported — the default reports it and records a gap; `strict` (or `on_inconclusive: fail`) is what blocks |
| “The score proves this instruction is well written.” | Not supported |
| “The score can tell a correct instruction from its destructive opposite.” | Not supported — measured at 0 of 6 |
| “The harness predicts downstream agent success generally.” | Not supported |
| “No finding means the provider format is valid.” | Only when a matching installed adapter is reported |

## Known limitations

| Area | Limitation |
|---|---|
| Heuristic quality | The 14 metrics are lexical; they cannot fully resolve actor intent, pronoun scope, precedence, or semantic consistency. Measured: 0 of 6 semantic inversions ranked, 0 of 5 padding pairs |
| Semantic reach | Contradiction and collision detection use a pinned class table (`aiharness/lexicon.py`), not a model. Vocabulary outside the table classifies as nothing, so misses are the default failure |
| Score compression | Metric floors put every plausible resource between 90 and 100; grade A is evidence of clean formatting. Recalibration is deferred until the discrimination corpus can drive it |
| Independent validity | No frozen, independently human-labeled benchmark or inter-rater agreement study exists |
| Downstream correlation | Static scores have not been shown to correlate with agent task success |
| Behavioral generalization | Statistics apply only to recorded tasks, outputs, model identity, and settings |
| Provider coverage | Unadapted formats receive generic lint without schema validation |
| Standards drift | Adapters pin dated snapshots; unknown fields are warnings |
| Git attribution | Shallow/unrelated history can force ref-tip fallback |
| Token counts | `chars_div_4_approximation`, not provider/model tokenization |
| Links | External URLs are not probed |
| Embedded languages | JSON/TOML/XML/templates inside Markdown are not generally linted |
| Hooks | Declaration shape and referenced command scripts are checked; lifecycle behavior is not |
| Scripts | Syntax and metadata are checked; scripts are never executed |
| Suppression expiry | Enforced only when an API caller supplies `as_of`; normal CLI runs do not |
| Duplicate prose | Cross-file detection requires an exact normalized block of at least 30 words |
| Progressive disclosure | Thresholds are defaults, not empirically calibrated per provider/resource type |

## Outstanding evidence gap

The highest-value missing artifact is an independently labeled, frozen corpus of
real AI resources:

1. define an annotation rubric before sampling;
2. sample across providers and resource types;
3. use multiple blinded human raters;
4. report inter-rater agreement;
5. freeze a held-out test split;
6. measure precision/recall and calibration without tuning on that split;
7. separately correlate static signals with downstream task outcomes.

Until that exists, describe the heuristic layer as review evidence and
regression protection, not an objective quality judge.

## Adding evidence

| Change | Required evidence |
|---|---|
| New deterministic rule | Positive unit case, hard negative, stable rule ID |
| New provider field | Valid and invalid schema cases plus dated standard identity |
| New metric | Mutation, hard negative, gaming-resistance case, weight rationale |
| New lexicon class | A positive case and a hard negative in `benchmarks/adversarial/`, plus a `LEXICON_VERSION` bump |
| New discrimination pair | An oracle independent of the layer under test, and a written rationale |
| Comparison change | Identity, reversal, symmetry, and attribution invariants |
| Behavioral procedure change | Versioned provenance and deterministic replay fixture |
| Report-field change | Exporter tests and schema compatibility review |

See [Benchmark corpus](../benchmarks/README.md) for fixture layout and extension
steps.
