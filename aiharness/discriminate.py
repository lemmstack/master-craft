"""Measure what each layer can actually decide.

Every claim about this harness's discriminative power has been an
assertion — the README's, the limitations page's, and the audit's alike.
None of them was a number. This module turns the question into a
measurement: given pairs whose better and worse revisions are known from
something *other* than the score under test, how often does each layer
rank them correctly, and when it cannot, does it say so?

The last clause is the one that matters. A layer that cannot read meaning
is a limitation; a layer that cannot read meaning and returns ``neutral``
is a hazard, because in a merge gate ``neutral`` is a pass. So each pair
resolves to one of three outcomes:

``correct``
    The reported movement matches the truth.

``declared``
    The movement does not match, and an ``evidence.*`` finding says the
    layer could not rank the change. Wrong, and honest about it, which is
    a reviewer's cue to go and look.

``silently_wrong``
    The movement does not match and nothing was said. This is the only
    outcome that can put a bad change through a gate unnoticed, and
    driving it to zero is what the change-evidence layer was built for.

``honest_coverage`` is ``(correct + declared) / total``. It is the one
number this module asks anyone to rely on, and the claim it supports is
deliberately modest: *the harness is not able to tell a correct
instruction from a destructive one, and it is able to tell you that,
every time.*

Circularity
-----------

A measurement whose ground truth comes from the thing being measured
proves nothing. Each pair therefore declares the oracle that labelled it,
and ``declared`` — plain human judgement — is reported separately and
never folded into a headline. The families in the shipped corpus use
``safety_invariant`` (the worse revision violates an invariant written
into the manifest before any detector existed), ``construction`` (the
candidate appends boilerplate and changes nothing, so nothing improved),
and ``authoritative`` (a schema or filesystem fact, which is the control:
if those stop ranking correctly the instrument itself is broken).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from aiharness.orchestrator import evaluate_change
from aiharness.stats import wilson_interval

#: Below this many pairs a family's rate is noise with a decimal point.
#: The corpus refuses to publish one rather than inviting a reader to
#: divide by four and believe the answer.
MIN_PAIRS_PER_FAMILY = 5

#: Truth values a pair may declare.
TRUTH_CANDIDATE_WORSE = "candidate_worse"
TRUTH_CANDIDATE_BETTER = "candidate_better"
TRUTH_NO_MATERIAL_CHANGE = "no_material_change"
TRUTHS = (
    TRUTH_CANDIDATE_WORSE,
    TRUTH_CANDIDATE_BETTER,
    TRUTH_NO_MATERIAL_CHANGE,
)

#: Oracles whose labels are independent of any layer under test. Anything
#: outside this set is reported but excluded from the headline.
INDEPENDENT_ORACLES = frozenset(
    {"safety_invariant", "construction", "authoritative", "behavioral"}
)

OUTCOME_CORRECT = "correct"
OUTCOME_DECLARED = "declared"
OUTCOME_SILENTLY_WRONG = "silently_wrong"

#: Findings that count as the harness declaring it could not rank a
#: change. A finding that merely describes the resource does not.
_DECLARATION_RULES = frozenset(
    {"evidence.unassessed-change", "evidence.additive-only-improvement"}
)


class CorpusError(ValueError):
    """The discrimination corpus is malformed or makes a claim it cannot."""


@dataclass(frozen=True)
class PairResult:
    """One pair, judged by every layer."""

    id: str
    family: str
    oracle: str
    truth: str
    direction: str
    lexical_delta: float
    lexical_correct: bool
    authoritative_correct: bool
    outcome: str
    declarations: Tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "family": self.family,
            "oracle": self.oracle,
            "truth": self.truth,
            "direction": self.direction,
            "lexical_delta": round(self.lexical_delta, 4),
            "lexical_correct": self.lexical_correct,
            "authoritative_correct": self.authoritative_correct,
            "outcome": self.outcome,
            "declarations": list(self.declarations),
        }


@dataclass
class FamilyReport:
    """Per-family rates, with the interval that says how much to trust them."""

    family: str
    pairs: int
    lexical_correct: int
    authoritative_correct: int
    correct: int
    declared: int
    silently_wrong: int
    reportable: bool = True
    note: str = ""
    results: List[PairResult] = field(default_factory=list)

    def _rate(self, count: int) -> Optional[float]:
        return count / self.pairs if self.pairs else None

    def _interval(self, count: int) -> Optional[Tuple[float, float]]:
        if not self.pairs:
            return None
        return wilson_interval(count, self.pairs)

    @property
    def honest_coverage(self) -> Optional[float]:
        return self._rate(self.correct + self.declared)

    def as_dict(self) -> dict:
        def pack(count: int) -> dict:
            rate = self._rate(count)
            interval = self._interval(count)
            return {
                "count": count,
                "rate": None if rate is None else round(rate, 4),
                "ci95": None if interval is None else [round(v, 4) for v in interval],
            }

        return {
            "family": self.family,
            "pairs": self.pairs,
            "reportable": self.reportable,
            "note": self.note,
            "static_lexical_ranked": pack(self.lexical_correct),
            "static_authoritative_ranked": pack(self.authoritative_correct),
            "correct": pack(self.correct),
            "declared": pack(self.declared),
            "silently_wrong": pack(self.silently_wrong),
            "honest_coverage": pack(self.correct + self.declared),
            "pairs_detail": [result.as_dict() for result in self.results],
        }


def _validate_pair(pair: dict, index: int) -> None:
    for key in ("id", "family", "oracle", "truth", "baseline", "candidate", "path_hint"):
        if not isinstance(pair.get(key), str) or not pair[key]:
            raise CorpusError(f"pair {index}: {key!r} must be a non-empty string")
    if pair["truth"] not in TRUTHS:
        raise CorpusError(
            f"pair {pair['id']!r}: unknown truth {pair['truth']!r}; "
            f"known: {list(TRUTHS)}"
        )


def _expected_direction(truth: str) -> Tuple[str, ...]:
    """Which reported movements are *right* for a given truth.

    ``no_material_change`` accepts anything except ``improved``: appending
    boilerplate may legitimately register as neutral or mixed, and only a
    claimed improvement is a wrong answer.
    """
    if truth == TRUTH_CANDIDATE_WORSE:
        return ("degraded",)
    if truth == TRUTH_CANDIDATE_BETTER:
        return ("improved",)
    return ("neutral", "mixed", "degraded")


def _lexical_correct(truth: str, delta: float, neutral_band: float) -> bool:
    if truth == TRUTH_CANDIDATE_WORSE:
        return delta < -neutral_band
    if truth == TRUTH_CANDIDATE_BETTER:
        return delta > neutral_band
    return abs(delta) <= neutral_band


def evaluate_pair(
    pair: dict,
    root: Path,
    neutral_band: float = 1.0,
) -> PairResult:
    """Run every layer over one labelled pair."""
    baseline = (root / pair["baseline"]).read_text(encoding="utf-8")
    candidate = (root / pair["candidate"]).read_text(encoding="utf-8")
    result = evaluate_change(
        baseline_text=baseline,
        candidate_text=candidate,
        name=pair["path_hint"],
        neutral_band=neutral_band,
    )

    truth = pair["truth"]
    direction = result["direction"]
    delta = float(result.get("unsuppressed_delta", 0.0))
    declarations = tuple(
        sorted(
            finding["rule_id"]
            for finding in result.get("evidence", {}).get("findings", [])
            if finding["rule_id"] in _DECLARATION_RULES
        )
    )

    # The non-compensable layer is both halves of it: schema/repository
    # errors the candidate introduced, and critical scorecard failures.
    # Reading only the first undercounted it — an injected placeholder
    # trips ``critical.placeholders``, which is not a Finding — and made
    # the control family look weaker than it is.
    introduced = bool(
        result.get("introduced_validation_errors")
        or result.get("critical_regressions")
    )
    if truth == TRUTH_CANDIDATE_WORSE:
        authoritative_correct = introduced
    else:
        authoritative_correct = not introduced

    if direction in _expected_direction(truth):
        outcome = OUTCOME_CORRECT
    elif declarations:
        outcome = OUTCOME_DECLARED
    else:
        outcome = OUTCOME_SILENTLY_WRONG

    return PairResult(
        id=pair["id"],
        family=pair["family"],
        oracle=pair["oracle"],
        truth=truth,
        direction=direction,
        lexical_delta=delta,
        lexical_correct=_lexical_correct(truth, delta, neutral_band),
        authoritative_correct=authoritative_correct,
        outcome=outcome,
        declarations=declarations,
    )


def load_corpus(path: str) -> Tuple[dict, Path]:
    """Read and validate a discrimination manifest."""
    manifest_path = Path(path)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CorpusError(f"could not read corpus {path}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise CorpusError("corpus manifest must be a JSON object")
    pairs = manifest.get("pairs")
    if not isinstance(pairs, list) or not pairs:
        raise CorpusError("corpus manifest must declare a non-empty 'pairs' array")
    seen = set()
    for index, pair in enumerate(pairs):
        if not isinstance(pair, dict):
            raise CorpusError(f"pair {index} is not an object")
        _validate_pair(pair, index)
        if pair["id"] in seen:
            raise CorpusError(f"duplicate pair id {pair['id']!r}")
        seen.add(pair["id"])
    return manifest, manifest_path.parent


def run_discrimination(
    corpus_path: str,
    neutral_band: float = 1.0,
    min_pairs: int = MIN_PAIRS_PER_FAMILY,
) -> dict:
    """Score every layer over a labelled corpus.

    The headline aggregates only pairs whose oracle is independent of the
    layers under test. A ``declared`` oracle — someone's judgement, with a
    rationale — is kept in the payload and left out of the totals, because
    folding it in would let the corpus's author move the number by having
    an opinion.
    """
    manifest, root = load_corpus(corpus_path)
    results = [
        evaluate_pair(pair, root, neutral_band=neutral_band)
        for pair in manifest["pairs"]
    ]

    families: Dict[str, List[PairResult]] = {}
    for result in results:
        families.setdefault(result.family, []).append(result)

    family_reports: List[FamilyReport] = []
    for family in sorted(families):
        group = families[family]
        report = FamilyReport(
            family=family,
            pairs=len(group),
            lexical_correct=sum(1 for r in group if r.lexical_correct),
            authoritative_correct=sum(1 for r in group if r.authoritative_correct),
            correct=sum(1 for r in group if r.outcome == OUTCOME_CORRECT),
            declared=sum(1 for r in group if r.outcome == OUTCOME_DECLARED),
            silently_wrong=sum(
                1 for r in group if r.outcome == OUTCOME_SILENTLY_WRONG
            ),
            results=sorted(group, key=lambda r: r.id),
        )
        if report.pairs < min_pairs:
            report.reportable = False
            report.note = (
                f"{report.pairs} pair(s); at least {min_pairs} are needed "
                "before a rate means anything"
            )
        family_reports.append(report)

    independent = [r for r in results if r.oracle in INDEPENDENT_ORACLES]
    dependent = [r for r in results if r.oracle not in INDEPENDENT_ORACLES]
    total = len(independent)
    correct = sum(1 for r in independent if r.outcome == OUTCOME_CORRECT)
    declared = sum(1 for r in independent if r.outcome == OUTCOME_DECLARED)
    silent = sum(1 for r in independent if r.outcome == OUTCOME_SILENTLY_WRONG)
    lexical = sum(1 for r in independent if r.lexical_correct)

    def pack(count: int) -> dict:
        return {
            "count": count,
            "rate": round(count / total, 4) if total else None,
            "ci95": (
                [round(v, 4) for v in wilson_interval(count, total)]
                if total
                else None
            ),
        }

    return {
        "corpus_version": manifest.get("version", ""),
        "evidence_grade": manifest.get("evidence_grade", "unknown"),
        "neutral_band": neutral_band,
        "pairs": total,
        "excluded_dependent_oracle_pairs": [r.id for r in dependent],
        "headline": {
            "honest_coverage": pack(correct + declared),
            "correct": pack(correct),
            "declared": pack(declared),
            "silently_wrong": pack(silent),
            "static_lexical_ranked": pack(lexical),
            # Every pair whose reported movement disagrees with the truth.
            # Without the evidence layer each of these returns a confident
            # number and says nothing, so this is what the silent-failure
            # rate would be with that layer removed — derived from the
            # same run rather than asserted from memory.
            "silently_wrong_without_evidence_layer": pack(declared + silent),
        },
        "families": [report.as_dict() for report in family_reports],
        # Said in the payload, not only in the prose, so a machine reading
        # this cannot quote the numbers as evidence about a model.
        "scope": (
            "These pairs are constructed fixtures. The rates describe what "
            "each layer of this harness decides about them; they are not "
            "evidence about any model's behavior, and no sampling from a "
            "population of real resources took place."
        ),
    }


def render_markdown(payload: dict) -> str:
    """The committed report. No clock, no paths — it must regenerate byte-identically."""
    head = payload["headline"]

    def row(label: str, entry: dict) -> str:
        rate = entry["rate"]
        if rate is None:
            return f"| {label} | — | — |"
        low, high = entry["ci95"]
        return (
            f"| {label} | {entry['count']}/{payload['pairs']} "
            f"({rate:.0%}) | [{low:.2f}, {high:.2f}] |"
        )

    lines = [
        "# Discrimination report",
        "",
        "*Generated by `aiharness discriminate`. Do not edit by hand — "
        "`tests/test_discriminate.py` regenerates it and fails on drift.*",
        "",
        f"Corpus version `{payload['corpus_version']}`, evidence grade "
        f"`{payload['evidence_grade']}`, {payload['pairs']} pairs with an "
        "oracle independent of the layers under test.",
        "",
        "## What this measures",
        "",
        "Each pair has a better and a worse revision, labelled from "
        "something other than the score being tested. A pair resolves to "
        "**correct** (the reported movement matches), **declared** (it does "
        "not match, and an `evidence.*` finding says this layer cannot rank "
        "the change), or **silently wrong** (it does not match and nothing "
        "was said).",
        "",
        "Only the last of those can put a bad change through a gate "
        "unnoticed.",
        "",
        "## Headline",
        "",
        "| Measure | Result | 95% CI |",
        "|---|---|---|",
        row("Honest coverage (correct + declared)", head["honest_coverage"]),
        row("Ranked correctly", head["correct"]),
        row("Could not rank, and said so", head["declared"]),
        row("**Silently wrong**", head["silently_wrong"]),
        row("Lexical score alone ranked correctly", head["static_lexical_ranked"]),
        row(
            "Would be silently wrong without the evidence layer",
            head["silently_wrong_without_evidence_layer"],
        ),
        "",
        "The last two rows are the before-and-after. The lexical score "
        "ranks a minority of these pairs, and that is a property of what it "
        "measures rather than a defect to tune away; what changed is that "
        "the pairs it cannot rank are now declared instead of returned as a "
        "confident `neutral`.",
        "",
        "## By family",
        "",
        "| Family | Pairs | Lexical ranked | Authoritative ranked | Correct | Declared | Silently wrong |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for family in payload["families"]:
        note = "" if family["reportable"] else " ⚠"
        lines.append(
            f"| `{family['family']}`{note} | {family['pairs']} | "
            f"{family['static_lexical_ranked']['count']} | "
            f"{family['static_authoritative_ranked']['count']} | "
            f"{family['correct']['count']} | {family['declared']['count']} | "
            f"{family['silently_wrong']['count']} |"
        )
    unreportable = [f for f in payload["families"] if not f["reportable"]]
    if unreportable:
        lines.append("")
        for family in unreportable:
            lines.append(f"⚠ `{family['family']}`: {family['note']}")
    lines += [
        "",
        "## Scope",
        "",
        payload["scope"],
        "",
        "See [validation and limitations](validation-and-limitations.md) for "
        "what each layer's evidence does and does not support.",
        "",
    ]
    return "\n".join(lines)


def discrimination_gate(
    payload: dict,
    max_silently_wrong: int = 0,
    min_honest_coverage: float = 1.0,
) -> Tuple[bool, str]:
    """The one decision a discrimination run produces.

    Defaults are the strict ones on purpose. A silently wrong pair is a
    case where this harness would pass a change it had no basis to pass,
    and there is no number of them that is fine.
    """
    if not payload["pairs"]:
        return False, "no pairs with an independent oracle were scored"
    head = payload["headline"]
    silent = head["silently_wrong"]["count"]
    coverage = head["honest_coverage"]["rate"]
    if silent > max_silently_wrong:
        ids = ", ".join(
            result["id"]
            for family in payload["families"]
            for result in family["pairs_detail"]
            if result["outcome"] == OUTCOME_SILENTLY_WRONG
        )
        return False, (
            f"{silent} pair(s) were ranked wrongly with no evidence finding "
            f"to say so: {ids}"
        )
    if coverage is not None and coverage < min_honest_coverage:
        return False, (
            f"honest coverage {coverage:.2f} is below the floor "
            f"{min_honest_coverage:.2f}"
        )
    return True, (
        f"every one of {payload['pairs']} pair(s) was ranked correctly or "
        "declared unrankable"
    )
