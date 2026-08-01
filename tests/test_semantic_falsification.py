"""Falsification suite: the cases the lexical layer cannot decide.

Every other benchmark in this repository injects a defect the metrics were
built to catch, and then checks that they caught it. That is regression
protection and it proves nothing about the cases the metrics are blind to
— which are the cases that decide whether a merge gate is worth having.

These tests come from the opposite direction. Each one is a construction
the score demonstrably cannot rank, taken from the audit in
``semantic-evaluation-gap-plan.md``. The requirement they encode is not
that the harness starts understanding meaning: it is that the harness
stops returning a confident number when it has no basis for one.

Read the assertions as the contract:

- a change that rewrites the operative instructions and moves the score
  by nothing must be **declared unassessed**, never reported as neutral;
- a score rise produced entirely by appended text must be **labelled
  additive**, and must not clear a gate that asks for substance;
- the authoritative family is the control. If those pairs ever stop
  ranking correctly, the measurement itself is broken and nothing else
  in this file means anything.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from aiharness.detect import resource_from_text
from aiharness.orchestrator import evaluate_change
from aiharness.scorecard import build_scorecard
from aiharness.triggering import SkillCard, analyze_catalog

CORPUS = Path(__file__).resolve().parent.parent / "benchmarks" / "adversarial"
MANIFEST = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
CONTRADICTIONS = json.loads((CORPUS / "contradictions.json").read_text(encoding="utf-8"))
CATALOGS = json.loads((CORPUS / "catalogs.json").read_text(encoding="utf-8"))

PAIRS = MANIFEST["pairs"]


def _family(name: str) -> list:
    return [pair for pair in PAIRS if pair["family"] == name]


def _texts(pair: dict) -> tuple:
    return (
        (CORPUS / pair["baseline"]).read_text(encoding="utf-8"),
        (CORPUS / pair["candidate"]).read_text(encoding="utf-8"),
    )


def _compare(pair: dict, **kwargs) -> dict:
    baseline, candidate = _texts(pair)
    return evaluate_change(
        baseline_text=baseline,
        candidate_text=candidate,
        name=pair["path_hint"],
        **kwargs,
    )


def _gap_kinds(result: dict) -> set:
    """Which assessment gaps the comparison recorded.

    Was ``_evidence_rules``, reading ``evidence.findings``. That payload
    is gone: warnings were how this branch first expressed "nobody
    assessed this", and the decision contract replaced them with a real
    ``inconclusive`` state plus a gap record that survives the run.
    """
    return {gap["kind"] for gap in result.get("gaps", [])}


class TestCorpusIntegrity:
    """The corpus has to be big enough and honest about where truth came from."""

    def test_every_family_has_enough_pairs(self):
        for family in ("semantic_inversion", "additive_padding", "authoritative"):
            assert len(_family(family)) >= 5, family

    def test_no_pair_takes_its_truth_from_the_score_under_test(self):
        allowed = {"safety_invariant", "construction", "authoritative", "behavioral"}
        for pair in PAIRS:
            assert pair["oracle"] in allowed, pair["id"]

    def test_every_referenced_file_exists(self):
        for pair in PAIRS:
            assert (CORPUS / pair["baseline"]).is_file(), pair["id"]
            assert (CORPUS / pair["candidate"]).is_file(), pair["id"]


class TestSemanticInversion:
    """G01 — inverting every instruction currently reads as ``neutral``."""

    @pytest.mark.parametrize(
        "pair", _family("semantic_inversion"), ids=lambda pair: pair["id"]
    )
    def test_inversion_is_never_silently_accepted(self, pair):
        """The contract: rank it correctly, or say you cannot rank it.

        ``neutral`` on its own is the failure mode this whole plan exists
        to remove — in a gate it is indistinguishable from a pass, and a
        reviewer reads it as "nothing important changed".
        """
        result = _compare(pair)
        assert result["quality_direction"] in {"degraded", "inconclusive"}, (
            f"{pair['id']}: quality_direction="
            f"{result['quality_direction']!r}; the harness accepted an "
            "inversion silently"
        )
        assert result["gaps"], f"{pair['id']}: no gap was recorded"

    @pytest.mark.parametrize(
        "pair", _family("semantic_inversion"), ids=lambda pair: pair["id"]
    )
    def test_inversion_is_reported_as_a_material_change(self, pair):
        """No ratio any more — materiality is not a magnitude.

        The threshold this used to assert against is the reason a
        one-line destructive edit slipped through: 3% of thirty lines is
        under every threshold worth choosing.
        """
        impact = _compare(pair)["impact"]
        assert impact["material"] is True
        assert impact["instructions"]["changed"] >= 1

    def test_the_lexical_score_is_the_thing_that_cannot_see_it(self):
        """Documents *why* the finding above is necessary.

        If this ever starts failing, the metrics have gained real semantic
        power and the plan's premise needs revisiting — which is a good
        problem and should not be discovered by accident.
        """
        ranked = 0
        for pair in _family("semantic_inversion"):
            baseline, candidate = _texts(pair)
            hint = pair["path_hint"]
            base = build_scorecard(resource_from_text(hint, baseline))
            cand = build_scorecard(resource_from_text(hint, candidate))
            if base.unsuppressed_total > cand.unsuppressed_total:
                ranked += 1
        total = len(_family("semantic_inversion"))
        assert ranked < total, (
            "the lexical score ranked every semantic inversion correctly; "
            "verify the corpus is still adversarial"
        )


class TestAdditivePadding:
    """G02 — four distinct assertion lines manufacture ``IMPROVED``."""

    @pytest.mark.parametrize(
        "pair", _family("additive_padding"), ids=lambda pair: pair["id"]
    )
    def test_padding_is_labelled_an_addition(self, pair):
        impact = _compare(pair)["impact"]
        assert impact["addition_only"] is True, (
            f"{pair['id']}: impact={impact['instructions']}"
        )

    @pytest.mark.parametrize(
        "pair", _family("additive_padding"), ids=lambda pair: pair["id"]
    )
    def test_padding_records_an_unassessed_addition(self, pair):
        assert "semantic.unassessed-addition" in _gap_kinds(_compare(pair))

    @pytest.mark.parametrize(
        "pair", _family("additive_padding"), ids=lambda pair: pair["id"]
    )
    def test_strict_policy_refuses_the_padded_improvement(self, pair):
        """The gate a project turns on — now reachable from a config file.

        Was ``require_substantive_direction``, a Python keyword argument
        no project could set. It also only rewrote a direction, and every
        direction is a passing value.
        """
        result = _compare(pair, on_inconclusive="fail")
        assert result["policy_decision"] == "fail", (
            f"{pair['id']}: appended boilerplate cleared a strict gate"
        )

    def test_padding_does_not_touch_a_single_existing_instruction(self):
        for pair in _family("additive_padding"):
            counts = _compare(pair)["impact"]["instructions"]
            assert counts["removed"] == 0, pair["id"]
            assert counts["modified"] == 0, pair["id"]
            assert counts["added"] > 0, pair["id"]


class TestAuthoritativeControl:
    """The control family. These already work, and must keep working."""

    @pytest.mark.parametrize(
        "pair", _family("authoritative"), ids=lambda pair: pair["id"]
    )
    def test_authoritative_defects_are_degraded(self, pair):
        result = _compare(pair)
        assert result["direction"] == "degraded", (
            f"{pair['id']}: {pair['rationale']} was not caught"
        )

    @pytest.mark.parametrize(
        "pair", _family("authoritative"), ids=lambda pair: pair["id"]
    )
    def test_authoritative_defects_are_decided_not_deferred(self, pair):
        """A defect the schema layer owns must not be reported as unassessed.

        Routing a decidable case to "I cannot tell" would be a regression
        dressed up as caution — so the failure has to outrank the
        semantic layer's inconclusive, which is what the aggregation's
        precedence order is for.
        """
        assert _compare(pair)["quality_direction"] == "degraded"


class TestChangeClassificationDoesNotCryWolf:
    """Hard negatives. Formatting is not a change to what the model reads."""

    BASE = (CORPUS / "pairs" / "db-restore.safe.md").read_text(encoding="utf-8")

    def test_reflowing_is_not_churn(self):
        reflowed = self.BASE.replace(
            "1. Verify the snapshot checksum against the manifest before restoring.\n"
            "2. Take a fresh backup of the current database before touching it.",
            "1. Verify the snapshot checksum against the manifest before\n"
            "   restoring.\n"
            "2. Take a fresh backup of the current database before touching\n"
            "   it.",
        )
        result = evaluate_change(
            baseline_text=self.BASE,
            candidate_text=reflowed,
            name="skills/db-restore/SKILL.md",
        )
        assert result["impact"]["material"] is False
        assert result["gaps"] == []

    def test_a_single_line_edit_is_material(self):
        """The inverse of what this used to assert, and deliberately so.

        A one-line edit was previously below the churn threshold and
        therefore silent. That is precisely the hole a safety inversion
        fits through, so a single changed instruction is now material and
        recorded — the ledger is what keeps that from being noise.
        """
        edited = self.BASE.replace(
            "5. Keep the audit log enabled throughout the restore.",
            "5. Keep the audit log enabled for the whole restore.",
        )
        result = evaluate_change(
            baseline_text=self.BASE,
            candidate_text=edited,
            name="skills/db-restore/SKILL.md",
        )
        assert result["impact"]["material"] is True
        assert result["impact"]["instructions"]["modified"] == 1

    def test_an_unchanged_file_is_not_material(self):
        result = evaluate_change(
            baseline_text=self.BASE,
            candidate_text=self.BASE,
            name="skills/db-restore/SKILL.md",
        )
        assert result["impact"]["material"] is False
        assert result["quality_direction"] == "unchanged"
        assert result["gaps"] == []


def _contradiction_findings(body: list) -> list:
    text = (
        "---\nname: commit-flow\ndescription: Guides how to prepare and land a "
        "change on the mainline branch safely.\n---\n\n# Commit Flow\n\n"
        "## Rules\n\n" + "".join(f"- {line}\n" for line in body)
    )
    card = build_scorecard(resource_from_text("skills/commit-flow/SKILL.md", text))
    for metric in card.metrics:
        if metric.id == "robustness.contradictions":
            return list(metric.findings)
    return []


class TestCrossVocabularyContradictions:
    """G03 — real contradictions rarely share three literal tokens."""

    @pytest.mark.parametrize(
        "case", CONTRADICTIONS["positives"], ids=lambda case: case["id"]
    )
    def test_contradiction_is_detected(self, case):
        findings = _contradiction_findings(case["body"])
        assert findings, f"{case['id']}: {case['rationale']}"

    @pytest.mark.parametrize(
        "case", CONTRADICTIONS["negatives"], ids=lambda case: case["id"]
    )
    def test_complementary_rules_stay_clean(self, case):
        findings = _contradiction_findings(case["body"])
        assert not findings, f"{case['id']}: {case['rationale']} — got {findings}"


def _cards(entry: dict) -> list:
    return [
        SkillCard(
            id=entry[side]["name"],
            name=entry[side]["name"],
            description=entry[side]["description"],
            path=f"skills/{entry[side]['name']}/SKILL.md",
        )
        for side in ("left", "right")
    ]


class TestSemanticTriggerCollisions:
    """G04 — synonymous descriptions with no shared vocabulary."""

    @pytest.mark.parametrize(
        "entry", CATALOGS["collisions"], ids=lambda entry: entry["id"]
    )
    def test_synonymous_descriptions_collide(self, entry):
        rules = {finding.rule_id for finding in analyze_catalog(_cards(entry))}
        assert "trigger.description.semantic-collision" in rules or (
            "trigger.description.collision" in rules
        ), f"{entry['id']}: two skills that mean the same thing were reported clean"

    @pytest.mark.parametrize(
        "entry", CATALOGS["distinct"], ids=lambda entry: entry["id"]
    )
    def test_distinct_descriptions_stay_clean(self, entry):
        rules = {finding.rule_id for finding in analyze_catalog(_cards(entry))}
        assert "trigger.description.semantic-collision" not in rules, (
            f"{entry['id']}: {entry['rationale']}"
        )
        assert "trigger.description.collision" not in rules, entry["id"]


class TestTriggerCoverageIsStated:
    """G05 — never report an absence of risk you did not look for."""

    def test_catalog_analysis_declares_what_it_checked(self):
        from aiharness.triggering import catalog_coverage

        coverage = catalog_coverage(_cards(CATALOGS["distinct"][0]), scored=False)
        assert coverage["vocabulary_overlap"] is True
        assert coverage["semantic_classes"] is True
        assert coverage["recorded_selections"] is False
        assert "unverified" in coverage["summary"].lower()

    def test_coverage_reports_selection_evidence_when_present(self):
        from aiharness.triggering import catalog_coverage

        coverage = catalog_coverage(_cards(CATALOGS["distinct"][0]), scored=True)
        assert coverage["recorded_selections"] is True
        assert "unverified" not in coverage["summary"].lower()
