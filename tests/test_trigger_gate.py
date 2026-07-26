"""The trigger gate: catalog identity, real floors, one decision."""
import json
from pathlib import Path

import pytest

from aiharness.cli import main
from aiharness.findings import Finding
from aiharness.triggering import (
    SkillCard,
    TriggerCase,
    TriggerScore,
    analyze_catalog,
    catalog_digest,
    discover_catalog,
    load_selections,
    trigger_gate,
    trigger_suite_digest,
)

CORPUS = Path("benchmarks/corpus/triggering")


def finding(rule_id, severity):
    return Finding(
        rule_id=rule_id, severity=severity, message="m", analysis_type="repository"
    )


def score(**kwargs):
    defaults = dict(
        cases=10,
        true_positives=9,
        false_positives=1,
        false_negatives=1,
        exact_matches=9,
    )
    defaults.update(kwargs)
    return TriggerScore(**defaults)


class TestCatalogIdentity:
    def test_duplicate_ids_are_an_identity_error(self):
        """Reported as a 100% collision between a card and itself, which
        no description rewrite could fix."""
        cards = [
            SkillCard(id="deploy", description="Deploy the app to staging", path="a/SKILL.md"),
            SkillCard(id="deploy", description="Roll out to production hosts", path="b/SKILL.md"),
        ]
        findings = analyze_catalog(cards)
        ids = [f.rule_id for f in findings]
        assert "trigger.catalog.duplicate-id" in ids
        assert "trigger.description.collision" not in ids
        assert findings[0].severity == "error"

    def test_a_skills_references_are_not_selectable(self):
        """`**/skills/**/*.md` swept in reference documents, inventing
        competitors that could never have been chosen."""
        cards = discover_catalog("benchmarks/corpus/integration", exclude=())
        paths = [card.path for card in cards]
        assert not any("references/" in (path or "") for path in paths)

    def test_excludes_keep_fixtures_out_of_the_repository_catalog(self):
        paths = [card.path or "" for card in discover_catalog(".")]
        assert not any(path.startswith("benchmarks/") for path in paths)

    def test_an_invalid_collision_threshold_is_rejected(self):
        with pytest.raises(ValueError, match="between 0 and 1"):
            analyze_catalog([], collision_threshold=1.5)


class TestSelectionBinding:
    def _cases(self):
        suite = json.loads((CORPUS / "cases.json").read_text(encoding="utf-8"))
        return [
            TriggerCase.from_dict(case, index)
            for index, case in enumerate(suite["cases"])
        ]

    def _selections(self, variant="after"):
        return json.loads(
            (CORPUS / f"selections-{variant}.json").read_text(encoding="utf-8")
        )

    def test_a_bound_transcript_replays(self):
        cases = self._cases()
        cards = discover_catalog(str(CORPUS / "after"), exclude=())
        assert len(load_selections(self._selections(), cases, cards)) == len(cases)

    def test_a_rewritten_description_invalidates_the_recording(self):
        """A description rewrite is precisely what these suites measure,
        so recordings made before one are not evidence about after it."""
        cases = self._cases()
        cards = discover_catalog(str(CORPUS / "before"), exclude=())
        with pytest.raises(ValueError, match="different catalog"):
            load_selections(self._selections("after"), cases, cards)

    def test_a_relabelled_query_invalidates_the_recording(self):
        cases = self._cases()
        cards = discover_catalog(str(CORPUS / "after"), exclude=())
        cases[0] = TriggerCase(
            query="something else entirely", expect=cases[0].expect, id=cases[0].id
        )
        with pytest.raises(ValueError, match="different query suite"):
            load_selections(self._selections(), cases, cards)

    def test_a_selection_naming_an_unknown_skill_is_rejected(self):
        cases = self._cases()
        cards = discover_catalog(str(CORPUS / "after"), exclude=())
        payload = self._selections()
        payload["selections"][cases[0].id] = ["skill-that-does-not-exist"]
        payload["suite_sha256"] = trigger_suite_digest(cases)
        payload["catalog_sha256"] = catalog_digest(cards)
        with pytest.raises(ValueError, match="not in the active catalog"):
            load_selections(payload, cases, cards)

    def test_an_extra_selection_is_rejected(self):
        cases = self._cases()
        payload = self._selections()
        payload["selections"]["a-query-not-in-the-suite"] = []
        payload.pop("suite_sha256")
        payload.pop("catalog_sha256")
        with pytest.raises(ValueError, match="does not declare"):
            load_selections(payload, cases)

    def test_a_repeated_skill_in_one_selection_is_rejected(self):
        cases = self._cases()
        payload = self._selections()
        payload["selections"][cases[0].id] = ["deploy-staging", "deploy-staging"]
        payload.pop("suite_sha256")
        payload.pop("catalog_sha256")
        with pytest.raises(ValueError, match="same skill twice"):
            load_selections(payload, cases)

    def test_a_bare_mapping_is_still_accepted(self):
        """How anyone starts. Accepted, but it binds nothing."""
        cases = self._cases()
        bare = {case.id: [] for case in cases}
        assert load_selections(bare, cases) == bare


class TestGateDecision:
    def test_an_error_severity_finding_fails_the_gate(self):
        """The command returned OK unless --min-f1 was given and missed,
        so an error-severity finding produced a failing JUnit case beside
        a green exit code."""
        decision = trigger_gate([finding("trigger.catalog.duplicate-id", "error")])
        assert decision.passed is False
        assert decision.gate == "trigger.catalog"
        assert decision.exit_code == 1

    def test_warnings_do_not_fail_by_default(self):
        assert trigger_gate([finding("trigger.description.collision", "warning")]).passed

    def test_warnings_fail_when_asked(self):
        decision = trigger_gate(
            [finding("trigger.description.collision", "warning")],
            fail_on_severity="warning",
        )
        assert decision.passed is False

    def test_a_selector_that_fires_nothing_cannot_pass_a_precision_floor(self):
        """Precision was 1.0 on a zero denominator, so the worst possible
        selector cleared any precision gate."""
        silent = score(true_positives=0, false_positives=0, exact_matches=0)
        decision = trigger_gate([], silent, min_precision=0.9)
        assert decision.passed is False
        assert "undefined" in decision.reason

    def test_floors_are_validated(self):
        with pytest.raises(ValueError, match="between 0 and 1"):
            trigger_gate([], score(), min_f1=1.5)

    def test_a_floor_without_a_scored_suite_fails_loudly(self):
        decision = trigger_gate([], None, min_f1=0.9)
        assert decision.passed is False
        assert "no selections were scored" in decision.reason

    def test_a_met_floor_passes(self):
        assert trigger_gate([], score(), min_exact_match=0.8).passed


class TestGateAgreement:
    """Exit status, console, and every report format say the same thing."""

    def _run(self, variant, extra, tmp_path):
        junit = tmp_path / "junit.xml"
        code = main(
            [
                "trigger",
                "--repo", str(CORPUS / variant),
                "--exclude", "none",
                "--cases", str(CORPUS / "cases.json"),
                "--selections", str(CORPUS / f"selections-{variant}.json"),
                "--junit", str(junit),
                *extra,
            ]
        )
        return code, junit.read_text(encoding="utf-8")

    def test_the_bad_control_fails_and_says_so_everywhere(self, tmp_path, capsys):
        code, junit = self._run("before", ["--min-exact-match", "0.8"], tmp_path)
        captured = capsys.readouterr()
        assert code == 1
        assert "FAIL" in captured.out
        assert "<failure" in junit
        assert "triggering/suite" in junit

    def test_the_rewritten_catalog_passes_everywhere(self, tmp_path, capsys):
        code, junit = self._run("after", ["--min-exact-match", "0.8"], tmp_path)
        assert code == 0
        assert "PASS" in capsys.readouterr().out
        # Exit 0 and a red JUnit is the disagreement this exists to
        # prevent: the suite met its floors, so no row may fail.
        assert 'name="triggering/suite"' in junit
        assert "<failure" not in junit

    def test_json_carries_the_same_decision_as_the_exit_code(self, tmp_path, capsys):
        code = main(
            [
                "trigger",
                "--repo", str(CORPUS / "before"),
                "--exclude", "none",
                "--cases", str(CORPUS / "cases.json"),
                "--selections", str(CORPUS / "selections-before.json"),
                "--min-exact-match", "0.8",
                "--json",
            ]
        )
        payload = json.loads(capsys.readouterr().out)["gate"]
        assert code == 1
        assert payload["passed"] is False
        assert payload["exit_code"] == code
        assert payload["thresholds"]["min_exact_match"] == 0.8
