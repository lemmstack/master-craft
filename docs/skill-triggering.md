# Skill triggering

[Documentation home](README.md) · [CLI reference](cli-reference.md) ·
[Behavioral evaluation](behavioral-evaluation.md)

A skill's body is invisible until it loads. The only text a selector sees when
deciding *whether* to load it is the frontmatter `description`. A skill can
therefore be flawless inside and never fire, or fire on everything, and no
amount of body linting detects either.

```bash
aiharness trigger --repo .
aiharness trigger --repo . --cases cases.json --selections selections.json
aiharness trigger --repo . --cases cases.json --selections selections.json --min-f1 0.9
```

## Two layers

| Layer | Needs | Answers |
|---|---|---|
| Catalog analysis | Nothing — offline, no model | Can these descriptions be told apart at all? |
| Selection scoring | Recorded selections | Did the right skill actually fire? |

The catalog analysis always runs. It catches the most common triggering failure
— two skills nobody can distinguish — for free, with no suite to maintain.

## Catalog analysis

| Rule | Fires when |
|---|---|
| `trigger.description.empty` | Nothing but the name can select the skill |
| `trigger.description.too-short` | Fewer than six words of selection signal |
| `trigger.description.no-distinguishing-terms` | Description is built only from common words |
| `trigger.description.collision` | Two descriptions overlap past `--collision-threshold` |

Collision uses Jaccard overlap on content words, reported once per pair. The
default threshold is `0.6`; raise it for a catalog of deliberately related
skills, lower it when selection is already unreliable.

## Selection scoring

The suite is a list of labelled queries. Selections are recorded by whatever
selector you use and committed, so scoring replays deterministically.

```json
{
  "cases": [
    {"id": "stage-1", "query": "Push my branch to staging for QA", "expect": ["deploy-staging"]},
    {"id": "prod-1", "query": "Ship the release to production", "expect": ["deploy-production"]},
    {"id": "none-1", "query": "What is the capital of France?", "expect": []}
  ]
}
```

```json
{"stage-1": ["deploy-staging"], "prod-1": ["deploy-production"], "none-1": []}
```

### Negative cases are not optional

A case with `"expect": []` must trigger nothing. Without such cases, a catalog
that fires every skill on every query scores perfect recall and looks healthy.
Over-triggering is only visible against queries that should stay silent.

### Metrics

| Metric | Meaning |
|---|---|
| Precision | Of the skills that fired, how many should have |
| Recall | Of the skills that should have fired, how many did |
| F1 | Harmonic mean of the two |
| Exact match | Fraction of queries where the selection was *exactly* right |

Exact match is stricter than F1 and closer to what a user experiences: loading
the right skill alongside a wrong one is not a success, though F1 gives it
partial credit. Gate on F1 with `--min-f1`; read exact match to understand how
often the selection was actually clean.

The `confusions` output names which skill fired in place of which. An aggregate
F1 says triggering is poor; the confusion pairs say *which two descriptions* to
rewrite.

A case with no recorded selection is an error, not a zero — silently scoring an
unrecorded query as "selected nothing" would let an incomplete transcript look
like a precision win.

## Comparing two catalogs

Selection outcomes are one boolean per query, and the query is the unit of
analysis, so a triggering A/B feeds the same paired statistics as any other
behavioral comparison:

```python
from aiharness.stats import summarize_paired
from aiharness.triggering import TriggerCase, case_outcomes

baseline = [[value] for value in case_outcomes(cases, before_selections)]
candidate = [[value] for value in case_outcomes(cases, after_selections)]
stats = summarize_paired(baseline, candidate)
```

The same floor applies: at least six discordant queries before any result can
reach `alpha=0.05`. `minimum_queries_for(margin)` gives a rough suite size for
a difference worth detecting, before the suite gets built.

## Reference usage

`repograph` answers whether a reference is linked and how many tokens it
defers. It cannot answer whether an agent ever opens it — and a reference that
is never read is not progressive disclosure, it is dead weight that still costs
review attention and still drifts out of date.

`reference_usage(episodes, references)` closes that loop against recorded
traces, reporting which references were opened and which never were. The
per-task form is a `tool_called_with` assertion; see
[trace assertions](behavioral-evaluation.md#trace-assertions).

## Limits

Selections are recorded under one selector, one model, and one catalog. The
score describes that combination and no other. Rewriting a description
invalidates the recording exactly as editing an instruction file invalidates a
behavioral transcript — re-record rather than reinterpret.

The catalog analysis is lexical. Two descriptions that share no vocabulary can
still compete semantically, and the collision rule will not see it.

## What a catalog pass does and does not verify

Comparing descriptions to each other is not observing a selection. Every
`trigger` run therefore prints a coverage line naming what it checked, and a
clean catalog reports "No catalog-level selection risks found" followed by
"selection behavior is unverified" whenever no recorded selections were
supplied. The old wording described both runs identically.

Two collision rules run over a catalog:

| Rule | Basis | Catches |
|---|---|---|
| `trigger.description.collision` | Token overlap above `--collision-threshold` | Descriptions that reuse each other's words |
| `trigger.description.semantic-collision` | Head action, object, and environment classes from `aiharness/lexicon.py` | Descriptions that command the same operation in different words |

The second exists because the first scored 0.0 on *"Publishes the current
release candidate to the live customer-facing environment"* against *"Rolls out
the verified build so end users receive it in production"* and reported the
catalog clean — the exact failure this layer exists to catch.

Environment is what keeps it from over-firing: `deploy-staging` and
`deploy-production` share an action and an object and are precisely the pair a
well-differentiated catalog should contain, so a run whose two descriptions
name different environments is not reported.
