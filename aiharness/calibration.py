"""Precision calibration applied after metric registration.

The base analyzers remain simple and directly testable. This module replaces
only the two analyzers whose behavior depends on corpus calibration:
contradiction similarity and numeric-padding-resistant redundancy.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Set

import re

from aiharness.lexicon import (
    EXCEPTION_QUALIFIERS,
    LEXICON_VERSION,
    classify,
    scopes_conflict,
    shared_subject,
    states_one_ordering,
)


def _contradiction_matcher(
    always_sentence: str,
    never_sentence: str,
    always_words: Set[str],
    never_words: Set[str],
) -> Optional[str]:
    """Which rule, if any, says these two directives conflict.

    Two matchers, in order of how much they assume.

    ``literal`` is the original: enough shared vocabulary that the two
    sentences are visibly about one subject. It is precise and it misses
    almost every real contradiction, because two rules written months
    apart do not share words — one says "run the tests locally", the
    other says "execute checks on your own machine".

    ``lexicon`` closes that gap by comparing what each directive
    *commands* rather than what it says: the head action and the objects,
    mapped through ``aiharness.lexicon``. It carries two suppressions,
    both of which exist because writing the hard negatives first showed
    the matcher firing on rules that agree:

    - different environments — "always run the migration in staging" and
      "never run the migration in production" are complementary, and the
      environment a rule is about is the first one it names;
    - an exception on the prohibition — "never deploy *without* an
      approval" narrows the positive rule beside it rather than
      contradicting it.

    One suppression sits ahead of *both* matchers: a pair that states one
    ordering rule twice ("always capture the logs before you restart",
    "never restart before the logs are captured") agrees with itself, and
    the literal matcher was reporting it — enough shared vocabulary,
    opposite polarity, no conflict. That was a live false positive before
    the hard negatives were written down.

    Returns the matcher's name so ``details.matched_by`` can say which
    one fired, or ``None`` when neither does.
    """
    positive = classify(always_sentence)
    negative = classify(never_sentence)
    if states_one_ordering(positive, negative):
        return None

    shared = always_words & never_words
    union = always_words | never_words
    if len(shared) >= 2 and len(shared) / max(len(union), 1) >= 0.5:
        return "literal"

    same_subject, _shared_classes = shared_subject(positive, negative)
    if not same_subject:
        return None
    if scopes_conflict(positive, negative):
        return None
    if negative.qualifiers & EXCEPTION_QUALIFIERS:
        return None
    return "lexicon"


def apply_metric_calibration() -> None:
    from aiharness import metrics
    from aiharness.textregions import instruction_lines

    stopwords = set(metrics._STOPWORDS) | {
        "always", "never", "every", "any", "use", "files", "file",
    }

    def contradiction(resource):
        weight = {
            metrics._A: 1.0,
            metrics._S: 1.0,
            metrics._P: 1.0,
            metrics._R: 0.5,
        }.get(resource.type, 0.0)
        if weight == 0:
            return metrics.MetricResult(
                id="robustness.contradictions",
                name="Contradictory rules",
                score=100.0,
                weight=0.0,
                findings=[],
                details={"applicable": False},
            )
        always_rules: list[tuple[str, set[str]]] = []
        never_rules: list[tuple[str, set[str]]] = []
        for sentence in metrics.sentences_of(resource.body):
            lowered = sentence.lower()
            words = {
                word for word in metrics.words_of(lowered)
                if word not in stopwords
            }
            if re.search(r"\balways\b", lowered):
                always_rules.append((sentence, words))
            if re.search(r"\bnever\b", lowered):
                never_rules.append((sentence, words))
        findings: list[str] = []
        seen: set[tuple[str, str]] = set()
        matched_by: set[str] = set()
        for always_sentence, always_words in always_rules:
            for never_sentence, never_words in never_rules:
                if always_sentence == never_sentence:
                    continue
                key = tuple(sorted((always_sentence, never_sentence)))
                if key in seen:
                    continue
                matcher = _contradiction_matcher(
                    always_sentence, never_sentence, always_words, never_words
                )
                if matcher is None:
                    continue
                seen.add(key)
                matched_by.add(matcher)
                findings.append(
                    "possible contradiction between 'always' rule "
                    f"({always_sentence!r}) and 'never' rule ({never_sentence!r})"
                )
        result = metrics.MetricResult(
            id="robustness.contradictions",
            name="Contradictory rules",
            score=max(0.0, 100.0 - len(findings) * 50.0),
            weight=weight,
            findings=findings,
            details={
                "conflicts": len(findings),
                "matcher": "jaccard_0.5+lexicon",
                "matched_by": sorted(matched_by),
                "lexicon_version": LEXICON_VERSION,
            },
        )
        return result

    contradiction.metric_id = "robustness.contradictions"  # type: ignore[attr-defined]
    contradiction.metric_name = "Contradictory rules"  # type: ignore[attr-defined]

    def redundancy(resource):
        weight = {
            metrics._A: 1.0,
            metrics._S: 1.0,
            metrics._P: 1.0,
            metrics._R: 1.0,
        }.get(resource.type, 0.0)
        if weight == 0:
            return metrics.MetricResult(
                id="efficiency.redundancy",
                name="Redundancy",
                score=100.0,
                weight=0.0,
                findings=[],
                details={"applicable": False},
            )
        normalized: list[str] = []
        for line in instruction_lines(resource.body):
            words = [
                "#" if word.isdigit() else word.lower()
                for word in metrics.words_of(line)
            ]
            key = " ".join(words)
            if key:
                normalized.append(key)
        if not normalized:
            score = 100.0
            findings: list[str] = []
            duplicates = 0
        else:
            duplicates = len(normalized) - len(set(normalized))
            ratio = duplicates / len(normalized)
            score = max(0.0, 100.0 - ratio * 200.0)
            findings = (
                [f"{duplicates} of {len(normalized)} operative content lines are duplicates"]
                if duplicates else []
            )
        return metrics.MetricResult(
            id="efficiency.redundancy",
            name="Redundancy",
            score=score,
            weight=weight,
            findings=findings,
            details={
                "lines": len(normalized),
                "duplicates": duplicates,
                "numeric_literals_canonicalized": True,
            },
        )

    redundancy.metric_id = "efficiency.redundancy"  # type: ignore[attr-defined]
    redundancy.metric_name = "Redundancy"  # type: ignore[attr-defined]

    replacements: Dict[str, Any] = {
        contradiction.metric_id: contradiction,  # type: ignore[attr-defined]
        redundancy.metric_id: redundancy,  # type: ignore[attr-defined]
    }
    metrics.ALL_ANALYZERS[:] = [
        replacements.get(analyzer.metric_id, analyzer)
        for analyzer in metrics.ALL_ANALYZERS
    ]
    metrics.analyze_contradictions = contradiction
    metrics.analyze_redundancy = redundancy
