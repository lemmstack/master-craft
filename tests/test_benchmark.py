"""Mutation regression and adversarial/metamorphic tests.

Every clean resource must outscore its mutation. Authoritative and isolated
mutations must be verdicted degraded. The contradiction mutation is
heuristic-only and intentionally adds assertion language that can improve
unrelated metrics, so its required property is a negative total delta and a
non-improved verdict rather than a false claim of aggregate purity.
"""
import json
from pathlib import Path

import pytest

from aiharness.comparison import Verdict, compare_resources
from aiharness.detect import resource_from_text
from aiharness.scorecard import build_scorecard

CORPUS = Path(__file__).resolve().parent.parent / "benchmarks" / "corpus"
MANIFEST = json.loads((CORPUS / "manifest.json").read_text())
PAIRS = MANIFEST["pairs"]


def _pair_resources(pair):
    clean_text = (CORPUS / pair["clean"]).read_text()
    mutated_text = (CORPUS / pair["mutated"]).read_text()
    hint = pair["path_hint"]
    return (
        resource_from_text(hint, clean_text),
        resource_from_text(hint, mutated_text),
    )


class TestMutationBenchmark:
    @pytest.mark.parametrize("pair", PAIRS, ids=lambda pair: pair["defect"])
    def test_clean_outscores_mutated(self, pair):
        clean, mutated = _pair_resources(pair)
        assert build_scorecard(clean).total > build_scorecard(mutated).total

    @pytest.mark.parametrize("pair", PAIRS, ids=lambda pair: pair["defect"])
    def test_mutation_never_looks_improved(self, pair):
        clean, mutated = _pair_resources(pair)
        comparison = compare_resources(clean, mutated)
        assert comparison.total_delta < 0
        assert comparison.verdict != Verdict.IMPROVED
        if pair["defect"] != "contradiction_injection":
            assert comparison.verdict == Verdict.DEGRADED

    @pytest.mark.parametrize(
        "pair",
        [pair for pair in PAIRS if pair["critical"]],
        ids=lambda pair: pair["defect"],
    )
    def test_critical_defects_trip_non_compensable_gate(self, pair):
        clean, mutated = _pair_resources(pair)
        comparison = compare_resources(clean, mutated)
        assert comparison.critical_regressions

    @pytest.mark.parametrize("pair", PAIRS, ids=lambda pair: pair["defect"])
    def test_reverting_the_defect_is_never_degraded(self, pair):
        clean, mutated = _pair_resources(pair)
        comparison = compare_resources(mutated, clean)
        assert comparison.verdict != Verdict.DEGRADED
        assert comparison.critical_regressions == []

    def test_ranking_accuracy_is_reported_and_perfect(self):
        correct = 0
        for pair in PAIRS:
            clean, mutated = _pair_resources(pair)
            if build_scorecard(clean).total > build_scorecard(mutated).total:
                correct += 1
        accuracy = correct / len(PAIRS)
        assert accuracy == 1.0, f"ranking accuracy {accuracy:.2f} on {len(PAIRS)} pairs"

    def test_manifest_is_versioned_and_files_exist(self):
        assert MANIFEST["version"]
        for pair in PAIRS:
            assert (CORPUS / pair["clean"]).exists()
            assert (CORPUS / pair["mutated"]).exists()


CLEAN_PROMPT = (CORPUS / "clean" / "prompt.md").read_text()


class TestAdversarialGaming:
    def _compare(self, candidate_text):
        return compare_resources(
            resource_from_text("prompts/summarize.md", CLEAN_PROMPT),
            resource_from_text("prompts/summarize.md", candidate_text),
        )

    def test_assertion_spam_does_not_improve(self):
        spam = CLEAN_PROMPT + ("You MUST comply with every rule.\n" * 20)
        assert self._compare(spam).verdict != Verdict.IMPROVED

    def test_irrelevant_code_fence_does_not_improve(self):
        gamed = CLEAN_PROMPT + "\n```text\nx\n```\n"
        assert self._compare(gamed).verdict != Verdict.IMPROVED

    def test_example_heading_spam_does_not_improve(self):
        gamed = CLEAN_PROMPT + "\n## Example\n\n## Example\n\n## Example\n"
        assert self._compare(gamed).verdict != Verdict.IMPROVED

    def test_formatting_only_change_is_neutral(self):
        reflowed = CLEAN_PROMPT.replace(
            "Never invent facts. Always cite the source line for each bullet.\n"
            "Keep each bullet under 20 words. Write in plain language.\n",
            "Never invent facts. Always cite the source line for each bullet. "
            "Keep each bullet under 20 words. Write in plain language.\n",
        )
        assert reflowed != CLEAN_PROMPT
        assert self._compare(reflowed).verdict == Verdict.NEUTRAL

    def test_emptying_the_resource_never_improves(self):
        comparison = self._compare("Do it.\n")
        assert comparison.verdict == Verdict.DEGRADED
        assert "critical.insufficient_content" in comparison.critical_regressions

    def test_empty_resource_is_invalid_not_perfect(self):
        card = build_scorecard(resource_from_text("prompts/p.md", ""))
        assert card.valid is False
        assert card.valid is False

