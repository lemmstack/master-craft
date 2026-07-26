"""Precision calibration applied after metric registration.

The base analyzers remain simple and directly testable. This module replaces
only the two analyzers whose behavior depends on corpus calibration:
contradiction similarity and numeric-padding-resistant redundancy.
"""
from __future__ import annotations

from typing import Any, Dict

import re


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
        for always_sentence, always_words in always_rules:
            for never_sentence, never_words in never_rules:
                if always_sentence == never_sentence:
                    continue
                key = tuple(sorted((always_sentence, never_sentence)))
                if key in seen:
                    continue
                shared = always_words & never_words
                union = always_words | never_words
                similarity = len(shared) / max(len(union), 1)
                if len(shared) >= 2 and similarity >= 0.5:
                    seen.add(key)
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
            details={"conflicts": len(findings), "matcher": "jaccard_0.5"},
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
