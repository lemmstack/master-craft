"""Skill triggering: catalog risk analysis and recorded-selection scoring."""
import json
from pathlib import Path

import pytest

from aiharness.cli import main
from aiharness.triggering import (
    COLLISION_THRESHOLD,
    MIN_DESCRIPTION_WORDS,
    SkillCard,
    TriggerCase,
    TriggerScore,
    analyze_catalog,
    case_outcomes,
    confusion_pairs,
    discover_catalog,
    jaccard,
    load_selections,
    minimum_queries_for,
    score_selections,
)

CORPUS = Path("benchmarks/corpus/triggering")


def card(skill_id, description, path=None):
    return SkillCard(id=skill_id, description=description, path=path or f"{skill_id}.md")


def rule_ids(findings):
    return [finding.rule_id for finding in findings]


class TestJaccard:
    def test_identical_token_sets_score_one(self):
        assert jaccard({"a", "b"}, {"a", "b"}) == 1.0

    def test_disjoint_sets_score_zero(self):
        assert jaccard({"a"}, {"b"}) == 0.0

    def test_empty_set_scores_zero_rather_than_dividing_by_zero(self):
        assert jaccard(set(), {"a"}) == 0.0
        assert jaccard({"a"}, set()) == 0.0


class TestCatalogAnalysis:
    def test_near_identical_descriptions_collide(self):
        """The failure this layer exists for: two skills a selector
        cannot distinguish, which no body linting would ever catch."""
        findings = analyze_catalog(
            [
                card("deploy-staging", "Deploys the application to an environment."),
                card("deploy-production", "Deploys the application to an environment."),
            ]
        )
        assert "trigger.description.collision" in rule_ids(findings)

    def test_distinct_descriptions_do_not_collide(self):
        findings = analyze_catalog(
            [
                card("log-search", "Searches aggregated service logs for a pattern."),
                card("cost-report", "Generates a monthly cloud spend breakdown by team."),
            ]
        )
        assert findings == []

    def test_a_collision_is_reported_once_per_pair(self):
        findings = analyze_catalog(
            [
                card("a", "Deploys the application to an environment."),
                card("b", "Deploys the application to an environment."),
            ]
        )
        assert rule_ids(findings).count("trigger.description.collision") == 1

    def test_threshold_is_configurable(self):
        """The threshold governs the vocabulary matcher, and only it.

        Class-level collision is a separate rule with a separate id and no
        threshold to tune — these two descriptions command one operation
        on one object however the vocabulary knob is set, which is why it
        keeps reporting when the knob is turned to 0.99.
        """
        cards = [
            card("a", "Runs database schema migrations against a target database."),
            card("b", "Runs database schema migrations against a chosen database."),
        ]
        strict = rule_ids(analyze_catalog(cards, collision_threshold=0.99))
        loose = rule_ids(analyze_catalog(cards, collision_threshold=0.3))
        assert "trigger.description.collision" not in strict
        assert "trigger.description.collision" in loose
        assert strict == ["trigger.description.semantic-collision"]

    def test_empty_description_is_an_error(self):
        findings = analyze_catalog([card("x", "   ")])
        assert rule_ids(findings) == ["trigger.description.empty"]

    def test_empty_description_short_circuits_other_checks(self):
        """An empty description should produce one clear finding, not a
        pile of consequential ones."""
        assert len(analyze_catalog([card("x", "")])) == 1

    def test_short_description_is_flagged(self):
        findings = analyze_catalog([card("x", "Deploys things.")])
        assert "trigger.description.too-short" in rule_ids(findings)

    def test_a_long_enough_description_is_not_flagged_as_short(self):
        findings = analyze_catalog(
            [card("x", " ".join(["migrate"] * (MIN_DESCRIPTION_WORDS + 1)))]
        )
        assert "trigger.description.too-short" not in rule_ids(findings)

    def test_description_of_only_common_words_carries_no_signal(self):
        findings = analyze_catalog([card("x", "It is used for the task that you have.")])
        assert "trigger.description.no-distinguishing-terms" in rule_ids(findings)

    def test_findings_carry_the_offending_path(self):
        findings = analyze_catalog([card("x", "", path="skills/x/SKILL.md")])
        assert findings[0].path == "skills/x/SKILL.md"


class TestDiscovery:
    def test_catalog_is_discovered_from_frontmatter(self):
        cards = discover_catalog(str(CORPUS / "before"))
        assert {c.id for c in cards} == {
            "deploy-staging",
            "deploy-production",
            "rollback",
            "db-migrate",
            "log-search",
            "cost-report",
        }

    def test_files_without_a_description_are_skipped(self, tmp_path):
        skill = tmp_path / "skills" / "x"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: x\n---\n\nBody.\n", encoding="utf-8")
        assert discover_catalog(str(tmp_path)) == []

    def test_files_without_frontmatter_are_skipped(self, tmp_path):
        skill = tmp_path / "skills" / "x"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("# Just a body\n", encoding="utf-8")
        assert discover_catalog(str(tmp_path)) == []

    def test_malformed_frontmatter_is_left_to_the_schema_layer(self, tmp_path):
        skill = tmp_path / "skills" / "x"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(
            "---\nname: [unclosed\n---\n\nBody.\n", encoding="utf-8"
        )
        assert discover_catalog(str(tmp_path)) == []

    def test_unrelated_markdown_is_not_catalogued(self, tmp_path):
        (tmp_path / "README.md").write_text(
            "---\ndescription: A readme.\n---\n", encoding="utf-8"
        )
        assert discover_catalog(str(tmp_path)) == []


class TestScoring:
    def test_perfect_selection_scores_one(self):
        cases = [TriggerCase(query="q", expect=("a",), id="c1")]
        score, details = score_selections(cases, {"c1": ["a"]})
        assert score.precision == 1.0
        assert score.recall == 1.0
        assert score.f1 == 1.0
        assert details[0]["correct"] is True

    def test_over_triggering_costs_precision_not_recall(self):
        cases = [TriggerCase(query="q", expect=("a",), id="c1")]
        score, _details = score_selections(cases, {"c1": ["a", "b"]})
        assert score.recall == 1.0
        assert score.precision == 0.5

    def test_under_triggering_costs_recall_not_precision(self):
        cases = [TriggerCase(query="q", expect=("a", "b"), id="c1")]
        score, _details = score_selections(cases, {"c1": ["a"]})
        assert score.precision == 1.0
        assert score.recall == 0.5

    def test_a_query_expecting_nothing_measures_over_triggering(self):
        """Without negative cases a catalog that fires everything scores
        perfect recall and looks good."""
        cases = [TriggerCase(query="unrelated", expect=(), id="c1")]
        score, details = score_selections(cases, {"c1": ["a"]})
        assert score.false_positives == 1
        assert details[0]["correct"] is False

    def test_a_correct_silence_is_an_exact_match(self):
        cases = [TriggerCase(query="unrelated", expect=(), id="c1")]
        score, _details = score_selections(cases, {"c1": []})
        assert score.exact_match_rate == 1.0

    def test_exact_match_is_stricter_than_f1(self):
        """Loading the right skill plus a wrong one is not a success,
        even though F1 gives it partial credit."""
        cases = [TriggerCase(query="q", expect=("a",), id="c1")]
        score, _details = score_selections(cases, {"c1": ["a", "b"]})
        assert score.f1 > 0
        assert score.exact_match_rate == 0.0

    def test_an_unrecorded_case_is_an_error_not_a_zero(self):
        """Scoring a missing recording as 'selected nothing' would let an
        incomplete transcript look like a precision win."""
        cases = [TriggerCase(query="q", expect=("a",), id="c1")]
        with pytest.raises(ValueError, match="no recorded selection"):
            score_selections(cases, {})

    def test_an_empty_suite_reports_undefined_rather_than_perfect(self):
        """Returning 1.0 on a zero denominator is how a selector that
        fires nothing clears a precision floor: it is never wrong
        because it never answers."""
        score = TriggerScore(0, 0, 0, 0, 0)
        assert score.precision is None
        assert score.recall is None
        assert score.f1 is None
        assert score.exact_match_rate == 0.0

    def test_a_selector_that_fires_nothing_has_undefined_precision(self):
        score = TriggerScore(
            cases=5, true_positives=0, false_positives=0, false_negatives=5,
            exact_matches=0,
        )
        assert score.fired_nothing is True
        assert score.precision is None
        assert score.recall == 0.0
        assert score.f1 is None

    def test_f1_is_zero_when_both_sides_are_zero(self):
        score = TriggerScore(cases=1, true_positives=0, false_positives=1,
                             false_negatives=1, exact_matches=0)
        assert score.f1 == 0.0

    def test_payload_is_json_safe(self):
        cases = [TriggerCase(query="q", expect=("a",), id="c1")]
        score, _details = score_selections(cases, {"c1": ["a"]})
        assert json.loads(json.dumps(score.as_dict()))["f1"] == 1.0


class TestCaseParsing:
    def test_ids_default_to_positional_names(self):
        assert TriggerCase.from_dict({"query": "q"}, 3).id == "case-3"

    @pytest.mark.parametrize(
        "payload",
        [
            "nope",
            {},
            {"query": "   "},
            {"query": "q", "expect": "a"},
            {"query": "q", "expect": [5]},
            {"query": "q", "id": 5},
        ],
    )
    def test_malformed_cases_are_rejected(self, payload):
        with pytest.raises(ValueError):
            TriggerCase.from_dict(payload, 0)


class TestConfusions:
    def test_confusions_name_the_substituted_skill(self):
        details = [
            {"missed": ["deploy-production"], "spurious": ["deploy-staging"]},
            {"missed": ["deploy-production"], "spurious": ["deploy-staging"]},
            {"missed": ["rollback"], "spurious": ["deploy-staging"]},
        ]
        pairs = confusion_pairs(details)
        assert pairs[0] == ("deploy-production", "deploy-staging", 2)

    def test_correct_cases_produce_no_confusions(self):
        assert confusion_pairs([{"missed": [], "spurious": []}]) == []


class TestPairedOutcomes:
    def test_outcomes_feed_the_task_level_statistics(self):
        """A triggering A/B is the same shape as any other paired
        comparison: one boolean per query, and the query is the unit."""
        from aiharness.stats import summarize_paired

        suite = json.loads((CORPUS / "cases.json").read_text(encoding="utf-8"))
        cases = [
            TriggerCase.from_dict(case, index)
            for index, case in enumerate(suite["cases"])
        ]
        before = load_selections(
            json.loads((CORPUS / "selections-before.json").read_text(encoding="utf-8")),
            cases,
        )
        after = load_selections(
            json.loads((CORPUS / "selections-after.json").read_text(encoding="utf-8")),
            cases,
        )
        # No re-wrapping: case_outcomes returns the shape the statistics
        # document, one query as one unit with one recorded outcome.
        stats = summarize_paired(
            case_outcomes(cases, before), case_outcomes(cases, after)
        )
        assert stats.effect > 0
        assert stats.tasks == len(cases)


class TestCorpus:
    def test_the_before_catalog_collides(self):
        findings = analyze_catalog(discover_catalog(str(CORPUS / "before")))
        assert "trigger.description.collision" in rule_ids(findings)

    def test_the_after_catalog_is_clean(self):
        assert analyze_catalog(discover_catalog(str(CORPUS / "after"))) == []

    def test_rewriting_descriptions_improves_selection(self):
        suite = json.loads((CORPUS / "cases.json").read_text(encoding="utf-8"))
        cases = [
            TriggerCase.from_dict(case, index)
            for index, case in enumerate(suite["cases"])
        ]
        before, _ = score_selections(
            cases,
            load_selections(
                json.loads((CORPUS / "selections-before.json").read_text("utf-8")),
                cases,
            ),
        )
        after, _ = score_selections(
            cases,
            load_selections(
                json.loads((CORPUS / "selections-after.json").read_text("utf-8")),
                cases,
            ),
        )
        assert after.f1 > before.f1
        assert after.exact_match_rate > before.exact_match_rate


class TestSampleSizeHelper:
    def test_a_smaller_margin_needs_more_queries(self):
        assert minimum_queries_for(0.05) > minimum_queries_for(0.2)

    def test_returns_at_least_two(self):
        assert minimum_queries_for(0.99) >= 2

    @pytest.mark.parametrize("margin", [0, 1, -0.1, 1.5])
    def test_impossible_margins_are_rejected(self, margin):
        with pytest.raises(ValueError):
            minimum_queries_for(margin)


class TestTriggerCLI:
    def test_static_analysis_runs_without_a_suite(self, capsys):
        assert main(["trigger", "--repo", str(CORPUS / "before")]) == 0
        assert "collision" in capsys.readouterr().out

    def test_clean_catalog_says_so_and_says_what_it_checked(self, capsys):
        """A clean catalog is not a verified selector.

        The old wording — "No selection risks found in the catalog" —
        described a run that had never observed a selection in the same
        words it would use for one that had.
        """
        assert main(["trigger", "--repo", str(CORPUS / "after")]) == 0
        out = capsys.readouterr().out
        assert "No catalog-level selection risks found." in out
        assert "selection behavior is unverified" in out

    def test_scoring_reports_precision_and_recall(self, capsys):
        code = main(
            [
                "trigger",
                "--repo", str(CORPUS / "before"),
                "--cases", str(CORPUS / "cases.json"),
                "--selections", str(CORPUS / "selections-before.json"),
            ]
        )
        out = capsys.readouterr().out
        assert code == 0
        assert "precision" in out and "confusion:" in out

    def test_min_f1_gates_the_run(self, capsys):
        code = main(
            [
                "trigger",
                "--repo", str(CORPUS / "before"),
                "--cases", str(CORPUS / "cases.json"),
                "--selections", str(CORPUS / "selections-before.json"),
                "--min-f1", "0.9",
            ]
        )
        assert code == 1
        assert "below the floor" in capsys.readouterr().err

    def test_min_f1_passes_the_rewritten_catalog(self):
        code = main(
            [
                "trigger",
                "--repo", str(CORPUS / "after"),
                "--cases", str(CORPUS / "cases.json"),
                "--selections", str(CORPUS / "selections-after.json"),
                "--min-f1", "0.9",
            ]
        )
        assert code == 0

    def test_cases_without_selections_is_a_usage_error(self, capsys):
        code = main(
            ["trigger", "--repo", ".", "--cases", str(CORPUS / "cases.json")]
        )
        assert code == 2
        assert "used together" in capsys.readouterr().err

    def test_json_output_is_enveloped(self, capsys):
        code = main(
            [
                "trigger",
                "--repo", str(CORPUS / "before"),
                "--cases", str(CORPUS / "cases.json"),
                "--selections", str(CORPUS / "selections-before.json"),
                "--json",
            ]
        )
        payload = json.loads(capsys.readouterr().out)
        assert code == 0
        assert payload["kind"] == "triggering"
        assert payload["score"]["f1"] < 1.0
        assert payload["confusions"]

    def test_malformed_suite_is_a_usage_error(self, tmp_path, capsys):
        bad = tmp_path / "cases.json"
        bad.write_text(json.dumps({"cases": []}), encoding="utf-8")
        selections = tmp_path / "sel.json"
        selections.write_text("{}", encoding="utf-8")
        code = main(
            ["trigger", "--repo", ".", "--cases", str(bad), "--selections", str(selections)]
        )
        assert code == 2
        assert "non-empty 'cases'" in capsys.readouterr().err

    def test_non_object_selections_is_a_usage_error(self, tmp_path, capsys):
        selections = tmp_path / "sel.json"
        selections.write_text("[]", encoding="utf-8")
        code = main(
            [
                "trigger",
                "--repo", ".",
                "--cases", str(CORPUS / "cases.json"),
                "--selections", str(selections),
            ]
        )
        assert code == 2
        assert "mapping case id" in capsys.readouterr().err

    def test_missing_recording_is_reported(self, tmp_path, capsys):
        """Scoring an unrecorded query as "selected nothing" would let an
        incomplete transcript look like a precision win."""
        selections = tmp_path / "sel.json"
        selections.write_text(json.dumps({"stage-1": []}), encoding="utf-8")
        code = main(
            [
                "trigger",
                "--repo", str(CORPUS / "after"),
                "--exclude", "none",
                "--cases", str(CORPUS / "cases.json"),
                "--selections", str(selections),
            ]
        )
        assert code == 2
        assert "no recorded selection" in capsys.readouterr().err


def test_collision_threshold_default_is_documented():
    assert 0 < COLLISION_THRESHOLD < 1


class TestReferenceUsage:
    """Closing the loop from 'is it linked' to 'is it ever read'."""

    def test_an_opened_reference_is_detected(self):
        from aiharness.trace import Episode, Step, ToolCall
        from aiharness.triggering import reference_usage

        episode = Episode(
            steps=(
                Step(
                    role="assistant",
                    tool_calls=(
                        ToolCall("Read", {"path": "/repo/references/rollback.md"}),
                    ),
                ),
            )
        )
        report = reference_usage([episode], ["references/rollback.md"])
        assert report["opened"] == ["references/rollback.md"]
        assert report["never_opened"] == []
        assert report["usage_rate"] == 1.0

    def test_a_never_opened_reference_is_reported(self):
        from aiharness.trace import Episode
        from aiharness.triggering import reference_usage

        report = reference_usage([Episode()], ["references/unused.md"])
        assert report["never_opened"] == ["references/unused.md"]
        assert report["usage_rate"] == 0.0

    def test_non_read_tools_do_not_count_as_opening(self):
        from aiharness.trace import Episode, Step, ToolCall
        from aiharness.triggering import reference_usage

        episode = Episode(
            steps=(
                Step(
                    role="assistant",
                    tool_calls=(ToolCall("Bash", {"command": "rm references/x.md"}),),
                ),
            )
        )
        assert reference_usage([episode], ["references/x.md"])["never_opened"]

    def test_no_references_is_full_usage_rather_than_a_zero_divide(self):
        from aiharness.trace import Episode
        from aiharness.triggering import reference_usage

        assert reference_usage([Episode()], [])["usage_rate"] == 1.0

    def test_the_agent_corpus_opens_its_reference(self):
        from aiharness.behavioral import load_transcript
        from aiharness.jsonutil import load_json_file
        from aiharness.trace import episodes_from_record
        from aiharness.triggering import reference_usage

        transcript = load_json_file("benchmarks/corpus/agent/transcript.json")
        records, _environment, _version = load_transcript(transcript)
        candidate = [
            episode
            for index, record in enumerate(records)
            if record["variant"] == "candidate"
            for episode in episodes_from_record(record, f"record {index}")
        ]
        baseline = [
            episode
            for index, record in enumerate(records)
            if record["variant"] == "baseline"
            for episode in episodes_from_record(record, f"record {index}")
        ]
        assert reference_usage(candidate, ["references/rollback.md"])["usage_rate"] == 1.0
        assert reference_usage(baseline, ["references/rollback.md"])["usage_rate"] == 0.0
