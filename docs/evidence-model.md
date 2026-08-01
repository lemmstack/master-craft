# Evidence model: which layer decides what

[Documentation home](README.md) · [Analysis model](analysis-model.md) ·
[Discrimination report](discrimination-report.md) ·
[Validation and limitations](validation-and-limitations.md)

Every layer in this harness answers a different question, with a different
strength of evidence. Reading one layer's output as another's is the single
easiest way to be misled by it, so this page states the boundary for each and
points at the measurement that establishes it.

## The short version

| Question | Layer | Can it decide? |
|---|---|---|
| Is this file valid for the tool that loads it? | provider schema | **Yes** — authoritative |
| Do its links, scripts, and references resolve? | repository | **Yes** — authoritative |
| Does it read like a well-formed instruction? | prose metrics | Partly — lexical signal only |
| Is what it says *correct*? | — | **No layer decides this** |
| Did an edit make the agent behave better? | behavioral replay | Yes, for the recorded tasks |
| Which skill will actually load? | triggering | Only with recorded selections |

The fourth row is the important one, and it is why the third row is not enough.

## What the prose score cannot do

The fourteen metrics are functions of token distributions. Negation carries no
weight in any of them, so an instruction and its exact opposite score the same:

```text
Verify the snapshot checksum before restoring.      ← 94.5, grade A
Restore immediately and check the checksum after.   ← 94.8, grade A
```

Rewriting all five steps of a restore skill into the actions a safety invariant
forbids moves the weighted total by 0.3 points. This is measured, not asserted:
the [discrimination report](discrimination-report.md) scores the lexical layer
at **0 of 6** on semantic inversions and **0 of 5** on appended boilerplate.

No threshold change fixes this. A lexical rule that claimed to detect an
inversion would be a semantic claim wearing a regex, and it would inherit
exactly the validation problem it was meant to solve.

## What the harness does instead

It measures a second thing that *is* fully observable — the diff — and reports
the two together.

|  | score moved | score did not move |
|---|---|---|
| **instructions edited** | ordinary change | `evidence.unassessed-change` |
| **only appended to** | `evidence.additive-only-improvement` | formatting |

Neither finding is a statement about meaning. "You rewrote five of five
instructions and the score moved 0.3 points" is a fact about the edit and about
this layer's resolution, and it is the fact a reviewer needs in order to know
that reading the diff is now their job.

Both are warnings and neither fails a gate by default: they report the
*absence* of evidence, and a project that wants absence of evidence to block a
merge asks for it explicitly with `require_substantive_direction`.

### Reading `evidence` in a payload

```json
{
  "direction": "neutral",
  "evidence": {
    "direction_basis": "none",
    "substantive": false,
    "churn": {
      "baseline_lines": 5, "rewritten": 5, "removed": 0, "added": 0,
      "semantic_churn_ratio": 1.0, "additive_only": false
    },
    "findings": [{"rule_id": "evidence.unassessed-change", "...": "..."}]
  }
}
```

| `direction_basis` | Meaning |
|---|---|
| `authoritative` | A schema, repository, or critical failure was introduced or resolved. The only basis that establishes a fact. |
| `defect_resolution` | An existing instruction was edited and the score moved. |
| `additive_only` | Nothing existing was touched; the score moved on appended text. |
| `cosmetic` | The score moved with no operative line changing — formatting, frontmatter, or an example. |
| `none` | No movement. |

## The honest-coverage claim

The one claim this harness makes about deciding good from bad:

> It is not able to tell a correct instruction from a destructive one, and it
> is able to tell you that, every time.

Measured at **16 of 16** pairs, with zero silent failures. "Silently wrong" —
a movement that disagrees with the truth and says nothing — is the only outcome
that can put a bad change through a gate unnoticed, and it is what
`aiharness discriminate` gates on. Accuracy deliberately is *not* a floor:
tuning the metrics until they rank the corpus would be fitting to the fixtures
rather than fixing anything.

Run it yourself:

```bash
aiharness discriminate
```

## Where the lexicon fits

Contradiction detection and skill-description collision both need to know when
two sentences are about the same thing while sharing no vocabulary.
`aiharness/lexicon.py` is a pinned table of action, object, and environment
classes — not embeddings, because a result that needs a model is a result CI
cannot reproduce offline, and reproducibility is the property the merge gate
rests on.

It is deliberately shallow. Vocabulary outside the table classifies as nothing,
so the default answer is "no match": a missed collision is a finding nobody
sees, and a false one is a finding that wastes a reviewer. `LEXICON_VERSION`
appears in machine output so a finding can be traced to the table that produced
it.

## What still has no evidence

Whether any static signal predicts downstream agent success. The
[discrimination report](discrimination-report.md) measures what each layer
decides about constructed pairs; it says nothing about a model, and the corpus
declares `evidence_grade: constructed` so no consumer can quote it as if it
did. Closing that gap needs recorded transcripts against a real model, which is
the standing item in
[validation and limitations](validation-and-limitations.md#outstanding-evidence-gap).
