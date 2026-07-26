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

import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

from aiharness.findings import Finding, sort_findings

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
    "**/skills/**/*.md",
    "**/agents/*.md",
    "**/commands/*.md",
    ".claude/skills/**/*.md",
    ".claude/agents/*.md",
    ".claude/commands/*.md",
)


def discover_catalog(root_dir: str) -> List[SkillCard]:
    """Build a catalog from every description-bearing resource in a tree.

    Reads only frontmatter, because that is all a selector sees. A file
    without a ``description`` is skipped rather than added with an empty
    one: it is not offering itself for selection, so it cannot collide.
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
    # catalog does not produce two findings for one problem.
    for index, card in enumerate(cards):
        for other in cards[index + 1:]:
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
    return sort_findings(findings)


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
    def precision(self) -> float:
        """Of the skills that fired, how many should have."""
        denominator = self.true_positives + self.false_positives
        return self.true_positives / denominator if denominator else 1.0

    @property
    def recall(self) -> float:
        """Of the skills that should have fired, how many did."""
        denominator = self.true_positives + self.false_negatives
        return self.true_positives / denominator if denominator else 1.0

    @property
    def f1(self) -> float:
        total = self.precision + self.recall
        return 2 * self.precision * self.recall / total if total else 0.0

    @property
    def exact_match_rate(self) -> float:
        """Fraction of queries where the selection was exactly right.

        Stricter than F1 and closer to what a user experiences: a query
        that loads the right skill plus a wrong one is not a success.
        """
        return self.exact_matches / self.cases if self.cases else 0.0

    def as_dict(self) -> dict:
        return {
            "cases": self.cases,
            "true_positives": self.true_positives,
            "false_positives": self.false_positives,
            "false_negatives": self.false_negatives,
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1": round(self.f1, 4),
            "exact_matches": self.exact_matches,
            "exact_match_rate": round(self.exact_match_rate, 4),
        }


def score_selections(
    cases: Sequence[TriggerCase],
    selections: Dict[str, Sequence[str]],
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
    cases: Sequence[TriggerCase], selections: Dict[str, Sequence[str]]
) -> List[bool]:
    """Per-query exact-match outcomes, for the paired statistics.

    One boolean per query is what makes a triggering A/B comparison feed
    the same task-level machinery as every other behavioral comparison:
    the query is the unit, and :func:`aiharness.stats.summarize_paired`
    treats it exactly as it treats a task.
    """
    _score, details = score_selections(cases, selections)
    return [detail["correct"] for detail in details]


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

    Matching is by path substring against the arguments of read-like
    tool calls, so an absolute path recorded by a runner still matches
    the repository-relative path in the graph.
    """
    lowered = {tool.lower() for tool in read_tools}
    opened: Set[str] = set()
    for episode in episodes:
        for call in getattr(episode, "tool_calls", []):
            if call.name.lower() not in lowered:
                continue
            rendered = " ".join(str(value) for value in call.arguments.values())
            for reference in references:
                if reference in rendered:
                    opened.add(reference)
    unused = [reference for reference in references if reference not in opened]
    return {
        "references": len(references),
        "opened": sorted(opened),
        "never_opened": unused,
        "usage_rate": round(len(opened) / len(references), 4) if references else 1.0,
    }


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
