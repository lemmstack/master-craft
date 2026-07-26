"""Skill triggering: does the right skill load, and only the right one?

A skill's body is invisible until it loads. The only text the model sees
when deciding *whether* to load it is the frontmatter ``description``.
So a skill can be flawless inside and still never fire, or fire on
everything, and no amount of body linting detects either.

This module answers that in two layers, matching the harness's split
between what can be decided deterministically and what needs recordings.

**Static (no model).** Descriptions are compared against each other and
against a small set of structural rules: near-duplicate descriptions that
make selection a coin flip, descriptions too vague to match anything
specific, and descriptions that never say what they are *for*. These are
findings, produced offline, in CI, with no network.

**Replayed (recorded selections).** Given a suite of queries labelled
with the skills that should fire, and a recorded selection per query,
report precision, recall, and F1 — plus the specific confusions. The
selector is supplied by the caller and its outputs are committed, so
this replays deterministically like every other behavioral layer.

The unit of analysis is the **query**, matching
:mod:`aiharness.stats`: adding queries sharpens the estimate, and a
suite of three queries cannot support a claim about triggering in
general no matter how confident its numbers look.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from aiharness.findings import Finding, sort_findings
from aiharness.gate import GateDecision
from aiharness.stats import validate_unit_interval

#: Words carrying no selective signal. A description built only from
#: these matches every query and distinguishes nothing.
_STOPWORDS = frozenset(
    """
    a an and are as at be but by for from has have how in into is it its of on
    or that the this to use used uses using was were what when where which who
    will with you your it's helps help assist assists task tasks work works
    """.split()
)

#: Below this, a description is too short to select on reliably.
MIN_DESCRIPTION_WORDS = 6

#: Jaccard similarity above which two descriptions are treated as
#: competing for the same queries.
COLLISION_THRESHOLD = 0.6

_WORD_RE = re.compile(r"[a-z0-9][a-z0-9'-]*")


def _tokens(text: str) -> Set[str]:
    return {
        word
        for word in _WORD_RE.findall(text.lower())
        if word not in _STOPWORDS and len(word) > 1
    }


def jaccard(left: Set[str], right: Set[str]) -> float:
    """Overlap of two token sets, 0.0 when either is empty."""
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


@dataclass(frozen=True)
class SkillCard:
    """What the model sees when choosing among skills."""

    id: str
    description: str
    name: str = ""
    path: Optional[str] = None

    @property
    def tokens(self) -> Set[str]:
        return _tokens(f"{self.name} {self.description}")


#: Files whose frontmatter advertises a selectable resource. Skills are
#: the canonical case; agents and commands are selected the same way and
#: carry the same risk, so they share the catalog.
_CATALOG_PATTERNS = (
    "**/SKILL.md",
    "**/agents/*.md",
    "**/commands/*.md",
    ".claude/agents/*.md",
    ".claude/commands/*.md",
)

#: Directories holding a skill's *supporting* files. Their contents load
#: after the skill fires and are never offered to the selector, so
#: cataloguing them invents competitors that could not have been chosen.
#: The ``**/skills/**/*.md`` pattern used to sweep every one of them in.
_NOT_SELECTABLE = ("references", "reference", "scripts", "assets")

#: Directories excluded by default. Benchmark fixtures deliberately
#: contain colliding descriptions — that is what they are for — and
#: reporting them as findings against the repository that ships them
#: makes the catalog gate permanently, uselessly red.
DEFAULT_CATALOG_EXCLUDES = ("benchmarks/**", "**/node_modules/**", "**/.venv/**")


def discover_catalog(
    root_dir: str,
    include: Sequence[str] = (),
    exclude: Sequence[str] = DEFAULT_CATALOG_EXCLUDES,
) -> List[SkillCard]:
    """Build a catalog from every description-bearing resource in a tree.

    Reads only frontmatter, because that is all a selector sees. A file
    without a ``description`` is skipped rather than added with an empty
    one: it is not offering itself for selection, so it cannot collide.

    ``include`` narrows discovery to the given globs; ``exclude`` drops
    matches. Both matter for the gate to mean anything — a repository
    that ships trigger fixtures would otherwise report its own test data
    as a catalog defect.
    """
    import fnmatch
    from pathlib import Path

    from aiharness.frontmatter import parse_frontmatter, split_frontmatter

    root = Path(root_dir).resolve()
    cards: List[SkillCard] = []
    seen: Set[str] = set()
    for path in sorted(root.rglob("*.md")):
        if ".git" in path.parts or not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if not any(fnmatch.fnmatch(rel, pattern) for pattern in _CATALOG_PATTERNS):
            continue
        if any(part in _NOT_SELECTABLE for part in path.relative_to(root).parts[:-1]):
            continue
        if include and not any(fnmatch.fnmatch(rel, pattern) for pattern in include):
            continue
        if any(fnmatch.fnmatch(rel, pattern) for pattern in exclude):
            continue
        if rel in seen:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        frontmatter_text, _body = split_frontmatter(text)
        if frontmatter_text is None:
            continue
        try:
            data = parse_frontmatter(frontmatter_text)
        except ValueError:
            # Malformed frontmatter is the schema layer's finding to
            # report, not this one's; skip rather than double-report.
            continue
        description = data.get("description")
        if not isinstance(description, str):
            continue
        name = data.get("name")
        seen.add(rel)
        cards.append(
            SkillCard(
                id=name if isinstance(name, str) and name else rel,
                description=description,
                name=name if isinstance(name, str) else "",
                path=rel,
            )
        )
    return cards


def _finding(rule_id, severity, message, path, remediation=None) -> Finding:
    return Finding(
        rule_id=rule_id,
        severity=severity,
        message=message,
        analysis_type="repository",
        path=path,
        remediation=remediation,
    )


def analyze_catalog(
    cards: Sequence[SkillCard],
    collision_threshold: float = COLLISION_THRESHOLD,
) -> List[Finding]:
    """Structural risks in a skill catalog, decided without a model.

    These are the failure modes that make triggering unreliable no matter
    which model is selecting: two descriptions that say the same thing,
    a description with no distinguishing content, and a description that
    describes the skill's subject without saying when to use it.
    """
    findings: List[Finding] = []
    validate_unit_interval(collision_threshold, "collision_threshold")

    # Duplicate identity first: two resources answering to one id make
    # every selection ambiguous, and the recorded selection cannot say
    # which one fired. Reported as an identity error rather than as a
    # 100%-overlap collision between a card and itself, which is what the
    # pairwise pass below produced and which no description rewrite could
    # ever fix.
    by_id: Dict[str, List[SkillCard]] = {}
    for card in cards:
        by_id.setdefault(card.id, []).append(card)
    duplicates = {
        card_id for card_id, group in by_id.items() if len(group) > 1
    }
    for card_id in sorted(duplicates):
        group = by_id[card_id]
        paths = sorted(str(card.path) for card in group)
        for card in group[1:]:
            findings.append(
                _finding(
                    "trigger.catalog.duplicate-id",
                    "error",
                    f"{len(group)} selectable resources share the id "
                    f"{card_id!r} ({', '.join(paths)}); a recorded selection "
                    "cannot say which one fired",
                    card.path,
                    remediation=(
                        "Give each resource a unique 'name', or scope them so "
                        "only one is discoverable"
                    ),
                )
            )

    for card in cards:
        words = card.description.split()
        if not card.description.strip():
            findings.append(
                _finding(
                    "trigger.description.empty",
                    "error",
                    f"skill {card.id!r} has no description, so nothing but its "
                    "name can select it",
                    card.path,
                    remediation="Describe what the skill does and when to use it",
                )
            )
            continue
        if len(words) < MIN_DESCRIPTION_WORDS:
            findings.append(
                _finding(
                    "trigger.description.too-short",
                    "warning",
                    f"skill {card.id!r} has a {len(words)}-word description; "
                    f"fewer than {MIN_DESCRIPTION_WORDS} words rarely carries "
                    "enough signal to select on",
                    card.path,
                    remediation="State the subject and the triggering situation",
                )
            )
        if not card.tokens:
            findings.append(
                _finding(
                    "trigger.description.no-distinguishing-terms",
                    "warning",
                    f"skill {card.id!r} has a description built only from "
                    "common words, which cannot distinguish it from any other",
                    card.path,
                    remediation="Name the concrete nouns, formats, or tools involved",
                )
            )

    # Pairwise collisions. Reported once per pair, on the later path, so a
    # catalog does not produce two findings for one problem. Cards that
    # share an id are skipped: that is the identity error above, and
    # reporting it twice suggests two problems with two fixes.
    for index, card in enumerate(cards):
        for other in cards[index + 1:]:
            if card.id == other.id:
                continue
            score = jaccard(card.tokens, other.tokens)
            if score >= collision_threshold:
                findings.append(
                    _finding(
                        "trigger.description.collision",
                        "warning",
                        f"skills {card.id!r} and {other.id!r} have "
                        f"{score:.0%} description overlap; a query matching one "
                        "will tend to match the other",
                        other.path,
                        remediation=(
                            "Differentiate the descriptions by naming what each "
                            "one handles that the other does not"
                        ),
                    )
                )
                continue
            # Vocabulary overlap only sees collisions that share words.
            # Two skills that both promote a build to production, written
            # by two people, share almost none — "publishes the release
            # candidate to the live environment" and "rolls out the
            # verified build so end users receive it" scored 0.0 and were
            # reported clean, which is the exact failure this layer
            # exists to catch.
            shared, classes = _semantic_overlap(card, other)
            if shared:
                findings.append(
                    _finding(
                        "trigger.description.semantic-collision",
                        "warning",
                        f"skills {card.id!r} and {other.id!r} describe the same "
                        f"operation ({', '.join(classes)}) in different words; "
                        "a selector has no basis to prefer one",
                        other.path,
                        remediation=(
                            "Name the condition that picks one over the other — "
                            "the environment, the trigger, or the input each "
                            "one expects"
                        ),
                    )
                )
    return sort_findings(findings)


def _semantic_overlap(left: SkillCard, right: SkillCard) -> Tuple[bool, List[str]]:
    """Whether two cards command the same operation in different words.

    Both name and description are classified, because a selector sees
    both and a name often carries the verb the description leaves
    implicit (``back-out`` beside "restores production to the last known
    good artifact").

    Scope is what keeps this from swallowing catalogs that are correctly
    differentiated: ``deploy-staging`` and ``deploy-production`` share an
    action and an object and are exactly the pair a good catalog *should*
    contain.
    """
    from aiharness.lexicon import classify, scopes_conflict, shared_subject

    left_classes = classify(f"{left.name} {left.description}")
    right_classes = classify(f"{right.name} {right.description}")
    if scopes_conflict(left_classes, right_classes):
        return False, []
    return shared_subject(left_classes, right_classes)


def catalog_coverage(
    cards: Sequence[SkillCard], scored: bool = False
) -> Dict[str, Any]:
    """What a catalog run actually checked, stated alongside its findings.

    A run that compared descriptions to each other and found nothing used
    to print "No selection risks found in the catalog." It had not
    observed a single selection. Absence of a finding in a layer is not
    absence of risk, and saying so in the same words as a real all-clear
    is how a reviewer comes to believe the triggering layer verified
    something it never looked at.
    """
    from aiharness.lexicon import LEXICON_VERSION

    if scored:
        summary = (
            f"{len(cards)} description(s) compared for vocabulary and "
            "class-level overlap, scored against recorded selections"
        )
    else:
        summary = (
            f"{len(cards)} description(s) compared for vocabulary and "
            "class-level overlap; selection behavior is unverified because "
            "no recorded selections were supplied"
        )
    return {
        "catalog_size": len(cards),
        "vocabulary_overlap": True,
        "semantic_classes": True,
        "recorded_selections": bool(scored),
        "lexicon_version": LEXICON_VERSION,
        "summary": summary,
    }


@dataclass
class TriggerCase:
    """One labelled query.

    ``expect`` is the set of skills that *should* fire. An empty set is
    meaningful and important: it is a query that must trigger nothing,
    which is how over-triggering gets measured at all.
    """

    query: str
    expect: Sequence[str] = field(default_factory=tuple)
    id: str = ""

    @classmethod
    def from_dict(cls, data: dict, index: int = 0) -> "TriggerCase":
        if not isinstance(data, dict):
            raise ValueError(f"trigger case {index}: must be an object")
        query = data.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError(
                f"trigger case {index}: 'query' must be a non-empty string"
            )
        expect = data.get("expect", [])
        if not isinstance(expect, list) or not all(
            isinstance(item, str) and item for item in expect
        ):
            raise ValueError(
                f"trigger case {index}: 'expect' must be an array of skill ids"
            )
        case_id = data.get("id") or f"case-{index}"
        if not isinstance(case_id, str):
            raise ValueError(f"trigger case {index}: 'id' must be a string")
        return cls(query=query, expect=tuple(expect), id=case_id)


@dataclass(frozen=True)
class TriggerScore:
    """Selection quality over a labelled suite."""

    cases: int
    true_positives: int
    false_positives: int
    false_negatives: int
    exact_matches: int

    @property
    def precision(self) -> Optional[float]:
        """Of the skills that fired, how many should have.

        ``None`` when nothing fired at all. The previous value was
        ``1.0``, which reads as perfect precision and is how a selector
        that never triggers passes a precision floor: it is never wrong
        because it never answers. Undefined is the truthful report, and
        a gate has to decide what to do with it rather than be handed a
        number that flatters the worst possible selector.
        """
        denominator = self.true_positives + self.false_positives
        return self.true_positives / denominator if denominator else None

    @property
    def recall(self) -> Optional[float]:
        """Of the skills that should have fired, how many did.

        ``None`` when the suite expected nothing anywhere — a pure
        negative suite measures over-triggering and says nothing about
        recall.
        """
        denominator = self.true_positives + self.false_negatives
        return self.true_positives / denominator if denominator else None

    @property
    def f1(self) -> Optional[float]:
        """Harmonic mean of precision and recall, or ``None``.

        Undefined whenever either component is, rather than substituting
        a value for the missing one.
        """
        precision, recall = self.precision, self.recall
        if precision is None or recall is None:
            return None
        total = precision + recall
        return 2 * precision * recall / total if total else 0.0

    @property
    def fired_nothing(self) -> bool:
        """Whether the selector produced no selections at all."""
        return self.true_positives + self.false_positives == 0

    @property
    def exact_match_rate(self) -> float:
        """Fraction of queries where the selection was exactly right.

        Stricter than F1 and closer to what a user experiences: a query
        that loads the right skill plus a wrong one is not a success.
        """
        return self.exact_matches / self.cases if self.cases else 0.0

    def as_dict(self) -> dict:
        def maybe(value: Optional[float]) -> Optional[float]:
            return None if value is None else round(value, 4)

        return {
            "cases": self.cases,
            "true_positives": self.true_positives,
            "false_positives": self.false_positives,
            "false_negatives": self.false_negatives,
            "precision": maybe(self.precision),
            "recall": maybe(self.recall),
            "f1": maybe(self.f1),
            "fired_nothing": self.fired_nothing,
            "exact_matches": self.exact_matches,
            # The primary floor: unlike precision it has no undefined
            # branch, and a query that loads the right skill plus a wrong
            # one is not a success by any reading.
            "exact_match_rate": round(self.exact_match_rate, 4),
        }


def catalog_digest(cards: Sequence[SkillCard]) -> str:
    """Identity of the catalog a selection was recorded against.

    Covers each card's id, path, name, and description — everything the
    selector could see. Rewriting a description is exactly the change
    these suites exist to measure, so recordings made before it must not
    replay as if they were made after.
    """
    payload = [
        {
            "id": card.id,
            "path": card.path or "",
            "name": card.name,
            "description": card.description,
        }
        for card in sorted(cards, key=lambda item: (item.id, item.path or ""))
    ]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def load_selections(
    payload: Any,
    cases: Sequence[TriggerCase],
    cards: Sequence[SkillCard] = (),
) -> Dict[str, List[str]]:
    """Read a selection transcript and check it describes *this* suite.

    A bare ``{case_id: [skill_id]}`` mapping records an outcome with no
    statement of what produced it. The same file replays identically
    after the catalog is rewritten, after the selector changes model, and
    after the queries are relabelled — so the number it yields is not
    evidence about anything in particular.

    The versioned form binds the catalog, the suite, and the selector.
    The bare form is still accepted, because a mapping typed by hand is
    how anyone starts, but it is reported as unbound.
    """
    if not isinstance(payload, dict):
        raise ValueError("selections must be an object")

    if "selections" not in payload:
        # Bare mapping: every value must still be a list of ids.
        return _validated_selections(payload, cases, cards, bound=False)

    version = payload.get("version", 1)
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError("selection transcript 'version' must be a positive integer")
    selector = payload.get("selector")
    if selector is not None and not isinstance(selector, dict):
        raise ValueError("selection transcript 'selector' must be an object")

    declared_catalog = payload.get("catalog_sha256")
    if declared_catalog is not None and cards:
        actual = catalog_digest(cards)
        if declared_catalog != actual:
            raise ValueError(
                "these selections were recorded against a different catalog "
                "(a description, id, name, or path changed); re-record them, "
                "because a description rewrite is precisely what this suite "
                "measures"
            )
    declared_suite = payload.get("suite_sha256")
    if declared_suite is not None:
        actual_suite = trigger_suite_digest(cases)
        if declared_suite != actual_suite:
            raise ValueError(
                "these selections were recorded against a different query "
                "suite (a query, expectation, or its order changed); "
                "re-record them"
            )
    return _validated_selections(payload["selections"], cases, cards, bound=True)


def trigger_suite_digest(cases: Sequence[TriggerCase]) -> str:
    """Identity of a labelled query suite, including order."""
    payload = [
        {"id": case.id, "query": case.query, "expect": sorted(case.expect)}
        for case in cases
    ]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _validated_selections(
    raw: Any,
    cases: Sequence[TriggerCase],
    cards: Sequence[SkillCard],
    bound: bool,
) -> Dict[str, List[str]]:
    if not isinstance(raw, dict):
        raise ValueError("selections must map case id to a list of skill ids")
    known_ids = {card.id for card in cards}
    case_ids = {case.id for case in cases}
    selections: Dict[str, List[str]] = {}
    for case_id, fired in raw.items():
        if not isinstance(case_id, str) or not case_id:
            raise ValueError("selection keys must be non-empty case ids")
        if not isinstance(fired, list) or not all(
            isinstance(item, str) and item for item in fired
        ):
            raise ValueError(
                f"selection for case {case_id!r} must be an array of skill ids"
            )
        if len(set(fired)) != len(fired):
            raise ValueError(
                f"selection for case {case_id!r} lists the same skill twice"
            )
        selections[case_id] = list(fired)

    # An extra selection is a query that is not in the suite, which means
    # the recording and the suite disagree about what was asked.
    extra = sorted(set(selections) - case_ids)
    if extra:
        raise ValueError(
            f"selections cover case(s) {extra} that the suite does not "
            "declare; the recording and the suite describe different runs"
        )
    if known_ids:
        unknown = sorted(
            {skill for fired in selections.values() for skill in fired} - known_ids
        )
        if unknown:
            raise ValueError(
                f"selections name skill(s) {unknown} that are not in the "
                "active catalog; the recording predates a rename, or the "
                "catalog scope is wrong"
            )
        unknown_expected = sorted(
            {skill for case in cases for skill in case.expect} - known_ids
        )
        if unknown_expected:
            raise ValueError(
                f"the suite expects skill(s) {unknown_expected} that are not "
                "in the active catalog; they can never fire"
            )
    return selections


def score_selections(
    cases: Sequence[TriggerCase],
    selections: Mapping[str, Sequence[str]],
) -> Tuple[TriggerScore, List[dict]]:
    """Score recorded selections against labelled expectations.

    ``selections`` maps case id to the skills that fired. A case with no
    recorded selection is an error rather than a zero: silently scoring
    an unrecorded query as "selected nothing" would let an incomplete
    transcript look like a precision win.
    """
    missing = [case.id for case in cases if case.id not in selections]
    if missing:
        raise ValueError(
            f"no recorded selection for case(s) {missing}; re-record the suite"
        )

    true_positives = false_positives = false_negatives = exact = 0
    details: List[dict] = []
    for case in cases:
        expected = set(case.expect)
        actual = set(selections[case.id])
        hits = expected & actual
        spurious = actual - expected
        misses = expected - actual
        true_positives += len(hits)
        false_positives += len(spurious)
        false_negatives += len(misses)
        correct = not spurious and not misses
        exact += correct
        details.append(
            {
                "id": case.id,
                "query": case.query,
                "expected": sorted(expected),
                "selected": sorted(actual),
                "correct": correct,
                "missed": sorted(misses),
                "spurious": sorted(spurious),
            }
        )
    score = TriggerScore(
        cases=len(cases),
        true_positives=true_positives,
        false_positives=false_positives,
        false_negatives=false_negatives,
        exact_matches=exact,
    )
    return score, details


def case_outcomes(
    cases: Sequence[TriggerCase], selections: Mapping[str, Sequence[str]]
) -> List[List[bool]]:
    """Per-query exact-match outcomes, shaped for the paired statistics.

    One query is one unit, with one recorded outcome, so the result is a
    list of single-sample lists — the shape
    :func:`aiharness.stats.summarize_paired` documents, where the outer
    sequence is units and the inner one is that unit's samples.

    It used to return a bare list of booleans while the docstring
    promised the statistics consumed it directly; they raised
    ``TypeError`` instead, and every caller quietly re-wrapped each
    value. Returning the documented shape is the fix, because the
    re-wrapping was invisible in the call site and easy to get wrong.
    """
    _score, details = score_selections(cases, selections)
    return [[bool(detail["correct"])] for detail in details]


def confusion_pairs(details: Sequence[dict]) -> List[Tuple[str, str, int]]:
    """Which skill fired in place of which, most frequent first.

    An aggregate F1 says triggering is poor; this says *which two skills*
    the selector cannot tell apart, which is the thing a description
    rewrite has to fix.
    """
    counts: Dict[Tuple[str, str], int] = {}
    for detail in details:
        for missed in detail["missed"]:
            for spurious in detail["spurious"]:
                counts[(missed, spurious)] = counts.get((missed, spurious), 0) + 1
    return [
        (missed, spurious, count)
        for (missed, spurious), count in sorted(
            counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]


def reference_usage(
    episodes: Sequence["object"],
    references: Sequence[str],
    read_tools: Sequence[str] = ("Read", "open", "cat", "view"),
) -> dict:
    """Which declared references were actually opened during a run.

    ``repograph`` already answers whether a reference is *linked* and how
    many tokens it defers. It cannot answer whether the agent ever opens
    it, and a reference that is never read is not progressive disclosure
    — it is dead weight that still costs review attention and still
    drifts out of date.

    Matching compares normalized path components, so an absolute path
    recorded by a runner still matches the repository-relative path in
    the graph while ``rollback.md.bak`` does not count as a read of
    ``rollback.md``.
    """
    from aiharness.pathmatch import path_matches

    lowered = {tool.lower() for tool in read_tools}
    opened: Set[str] = set()
    for episode in episodes:
        for call in getattr(episode, "tool_calls", []):
            if call.name.lower() not in lowered:
                continue
            for value in call.arguments.values():
                if not isinstance(value, str):
                    continue
                for reference in references:
                    if path_matches(value, reference):
                        opened.add(reference)
    unused = [reference for reference in references if reference not in opened]
    return {
        "references": len(references),
        "opened": sorted(opened),
        "never_opened": unused,
        "usage_rate": round(len(opened) / len(references), 4) if references else 1.0,
    }


def trigger_gate(
    findings: Sequence[Finding],
    score: Optional[TriggerScore] = None,
    fail_on_severity: str = "error",
    min_f1: Optional[float] = None,
    min_exact_match: Optional[float] = None,
    min_precision: Optional[float] = None,
    min_recall: Optional[float] = None,
) -> GateDecision:
    """The one decision a trigger run produces.

    Previously the command returned success unless ``--min-f1`` was
    given and missed, so an ``error``-severity catalog finding produced a
    failing JUnit case and a green exit code at the same time.

    A selector that fires nothing fails any floor it is measured
    against. Its precision is undefined rather than perfect, and
    treating undefined as passing is how the worst possible selector
    clears a precision gate.
    """
    severities = ("error", "warning", "info")
    threshold = severities.index(fail_on_severity) if fail_on_severity in severities else 0
    blocking = [
        finding
        for finding in findings
        if finding.severity in severities
        and severities.index(finding.severity) <= threshold
    ]
    thresholds = {
        "fail_on_severity": fail_on_severity,
        "min_f1": min_f1,
        "min_exact_match": min_exact_match,
        "min_precision": min_precision,
        "min_recall": min_recall,
    }
    if blocking:
        rule_ids = sorted({finding.rule_id for finding in blocking})
        return GateDecision.failed(
            "trigger.catalog",
            f"{len(blocking)} catalog finding(s) at or above "
            f"{fail_on_severity}: {', '.join(rule_ids)}",
            **thresholds,
        )

    floors = (
        ("f1", min_f1, None if score is None else score.f1),
        ("exact_match_rate", min_exact_match, None if score is None else score.exact_match_rate),
        ("precision", min_precision, None if score is None else score.precision),
        ("recall", min_recall, None if score is None else score.recall),
    )
    for name, floor, actual in floors:
        if floor is None:
            continue
        validate_unit_interval(floor, f"min_{name}")
        if score is None:
            return GateDecision.failed(
                "trigger.selection",
                f"a {name} floor of {floor:.2f} was requested but no "
                "selections were scored; pass --cases and --selections",
                **thresholds,
            )
        if actual is None:
            return GateDecision.failed(
                "trigger.selection",
                f"{name} is undefined because the selector fired nothing, "
                f"so a floor of {floor:.2f} cannot be met",
                **thresholds,
            )
        if actual < floor:
            return GateDecision.failed(
                "trigger.selection",
                f"{name} {actual:.2f} is below the floor {floor:.2f}",
                **thresholds,
            )

    if score is None:
        return GateDecision.ok("no catalog findings at or above the gate", **thresholds)
    return GateDecision.ok(
        f"selection met every floor (exact match {score.exact_match_rate:.2f})",
        **thresholds,
    )


def minimum_queries_for(margin: float, alpha: float = 0.05) -> int:
    """Rough query count needed to resolve a difference of ``margin``.

    A normal approximation at the worst-case variance (p=0.5), so it is
    an optimistic floor rather than a promise. Its purpose is to answer
    "is a 12-query suite anywhere near enough to detect a 5-point
    change" before the suite gets built, when the answer is cheap to act
    on.
    """
    if not 0 < margin < 1:
        raise ValueError("margin must be between 0 and 1")
    from aiharness.stats import z_for

    z = z_for(alpha)
    return max(2, math.ceil((z * z * 0.5) / (margin * margin)))
