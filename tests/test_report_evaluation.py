"""Behavioral and triggering results exported through the report model."""
import json
import xml.etree.ElementTree as ET
from pathlib import Path

from aiharness.behavioral import (
    load_tasks,
    load_transcript,
    replay_model_fn,
    run_behavioral_eval,
)
from aiharness.cli import main
from aiharness.jsonutil import load_json_file
from aiharness.report import render_code_quality, render_junit, render_sarif
from aiharness.report.evaluation import (
    reports_from_behavioral,
    reports_from_triggering,
)
from aiharness.report.model import all_items

AGENT = Path("benchmarks/corpus/agent")
TRIGGER = Path("benchmarks/corpus/triggering")


def agent_result():
    suite = load_json_file(str(AGENT / "tasks.json"))
    transcript = load_json_file(str(AGENT / "transcript.json"))
    baseline = (AGENT / "baseline.md").read_text(encoding="utf-8")
    candidate = (AGENT / "candidate.md").read_text(encoding="utf-8")
    records, environment, version = load_transcript(transcript)
    tasks = load_tasks(suite["tasks"])
    result = run_behavioral_eval(
        baseline_instructions=baseline,
        candidate_instructions=candidate,
        tasks=tasks,
        model_fn=replay_model_fn(
            records,
            baseline,
            candidate,
            tasks,
            environment=environment,
            version=version,
            suite_sha256=suite.get("suite_sha256", ""),
        ),
        provenance=suite["provenance"],
    )
    result["direction"] = "improved"
    return result


def degraded_result():
    """A synthetic regression. The corpus cannot be swapped to produce one
    because the instruction digest correctly refuses the replay."""
    return {
        "decision": "baseline",
        "decision_rule": "significance",
        "direction": "degraded",
        "verdict": "baseline",
        "statistics": {
            "baseline_pass_rate": 0.9,
            "candidate_pass_rate": 0.2,
            "effect": -0.7,
            "p_value": 0.008,
            "significant": True,
            "effect_ci_informative": True,
            "note": "difference is unlikely under the no-effect hypothesis",
        },
        "graded_statistics": {"significant": True},
        "tasks": [
            {
                "task_id": "t1",
                "winner": "baseline",
                "decided_by": "assertions",
                "samples": 5,
                "baseline_pass_rate": 1.0,
                "candidate_pass_rate": 0.2,
            }
        ],
    }


class TestBehavioralReports:
    def test_a_suite_row_carries_the_verdict(self):
        """A per-task view cannot express 'not significant': every task
        can look improved while the comparison supports no claim."""
        reports = reports_from_behavioral(agent_result())
        suite = next(r for r in reports if r.path == "behavioral/suite")
        assert suite.direction == "improved"
        assert suite.passed is True
        assert any("decision:" in message for message in suite.messages)

    def test_one_row_per_task(self):
        reports = reports_from_behavioral(agent_result())
        task_rows = [r for r in reports if r.path.startswith("task/")]
        assert len(task_rows) == 10
        assert all(row.passed for row in task_rows)

    def test_trace_movement_appears_in_the_messages(self):
        reports = reports_from_behavioral(agent_result())
        row = next(r for r in reports if r.path == "task/clean-release")
        joined = " ".join(row.messages)
        assert "steps" in joined and "tool calls" in joined
        assert "tokens" in joined and "cost" in joined
        assert "Read" in joined

    def test_a_regressed_task_produces_an_error_finding(self):
        reports = reports_from_behavioral(degraded_result())
        row = next(r for r in reports if r.path == "task/t1")
        assert row.passed is False
        assert [item.rule_id for item in row.items] == [
            "behavioral.task.regressed"
        ]
        assert row.items[0].severity == "error"

    def test_only_a_degradation_fails_the_suite_gate(self):
        """An inconclusive result is an absence of evidence, not a
        failure; failing on it would punish every honest small suite."""
        assert reports_from_behavioral(degraded_result())[0].passed is False
        inconclusive = degraded_result()
        inconclusive["direction"] = "inconclusive"
        assert reports_from_behavioral(inconclusive)[0].passed is True

    def test_a_graded_disagreement_is_surfaced(self):
        result = degraded_result()
        result["statistics"]["significant"] = False
        result["graded_statistics"] = {
            "significant": True,
            "baseline_pass_rate": 0.4,
            "candidate_pass_rate": 0.8,
            "p_value": 0.02,
        }
        suite = reports_from_behavioral(result)[0]
        assert any("partial credit moved" in m for m in suite.messages)

    def test_a_degenerate_interval_is_called_out(self):
        result = degraded_result()
        result["statistics"]["effect_ci_informative"] = False
        suite = reports_from_behavioral(result)[0]
        assert any("point estimate" in m for m in suite.messages)

    def test_a_library_result_without_a_direction_key_still_gates(self):
        """The exporter compared result["direction"] against "degraded",
        a value only the CLI wrote. Given a run_behavioral_eval result
        the suite row could never fail, however badly the candidate did.
        The direction is derived from the decision now."""
        result = degraded_result()
        del result["direction"]
        suite = reports_from_behavioral(result)[0]
        assert suite.direction == "degraded"
        assert suite.passed is False
        assert suite.gate == "behavioral"

    def test_exports_render_in_every_format(self):
        reports = reports_from_behavioral(degraded_result())
        items = all_items(reports)
        assert json.loads(render_sarif(items))["version"] == "2.1.0"
        assert isinstance(json.loads(render_code_quality(items)), list)
        assert ET.fromstring(render_junit(reports)).tag == "testsuite"


class TestTriggeringReports:
    def _payload(self):
        from aiharness.triggering import (
            TriggerCase,
            analyze_catalog,
            discover_catalog,
            load_selections,
            score_selections,
            trigger_gate,
        )

        cards = discover_catalog(str(TRIGGER / "before"))
        findings = analyze_catalog(cards)
        suite = json.loads((TRIGGER / "cases.json").read_text(encoding="utf-8"))
        cases = [
            TriggerCase.from_dict(case, index)
            for index, case in enumerate(suite["cases"])
        ]
        selections = load_selections(
            json.loads(
                (TRIGGER / "selections-before.json").read_text(encoding="utf-8")
            ),
            cases,
            cards,
        )
        score, details = score_selections(cases, selections)
        decision = trigger_gate(findings, score, min_exact_match=0.8)
        return {
            "findings": [finding.as_dict() for finding in findings],
            "score": score.as_dict(),
            "cases": details,
            "gate": decision.as_dict(),
        }

    def test_catalog_findings_attach_to_the_offending_file(self):
        """A code-scanning view has to point at the text to edit."""
        reports = reports_from_triggering(self._payload())
        row = next(r for r in reports if r.path.endswith("SKILL.md"))
        assert any(
            item.rule_id == "trigger.description.collision" for item in row.items
        )

    def test_a_suite_row_reports_the_score(self):
        reports = reports_from_triggering(self._payload())
        suite = next(r for r in reports if r.path == "triggering/suite")
        assert suite.score is not None
        assert any("precision" in message for message in suite.messages)

    def test_failing_queries_become_failing_rows(self):
        reports = reports_from_triggering(self._payload())
        failed = [
            r for r in reports if r.path.startswith("query/") and not r.passed
        ]
        assert len(failed) == 5

    def test_missing_and_spurious_are_separate_findings(self):
        """One query can both fail to fire the right skill and fire a
        wrong one; those are different defects with different fixes."""
        payload = {
            "findings": [],
            "cases": [
                {
                    "id": "c1",
                    "query": "q",
                    "expected": ["a"],
                    "selected": ["b"],
                    "correct": False,
                    "missed": ["a"],
                    "spurious": ["b"],
                }
            ],
        }
        row = reports_from_triggering(payload)[0]
        assert sorted(item.rule_id for item in row.items) == [
            "trigger.selection.missed",
            "trigger.selection.spurious",
        ]

    def test_a_clean_payload_produces_no_failures(self):
        payload = {"findings": [], "cases": []}
        assert reports_from_triggering(payload) == []

    def test_a_catalog_error_fails_its_row(self):
        payload = {
            "findings": [
                {
                    "rule_id": "trigger.description.empty",
                    "severity": "error",
                    "message": "no description",
                    "analysis_type": "repository",
                    "path": "skills/x/SKILL.md",
                }
            ]
        }
        row = reports_from_triggering(payload)[0]
        assert row.passed is False
        assert row.gate == "trigger.catalog"

    def test_findings_without_a_path_land_on_a_catalog_row(self):
        payload = {
            "findings": [
                {
                    "rule_id": "trigger.description.collision",
                    "severity": "warning",
                    "message": "overlap",
                    "analysis_type": "repository",
                    "path": None,
                }
            ]
        }
        assert reports_from_triggering(payload)[0].path == "catalog"


class TestCLIExports:
    def test_behavioral_writes_all_three_formats(self, tmp_path):
        code = main(
            [
                "behavioral",
                "--baseline", str(AGENT / "baseline.md"),
                "--candidate", str(AGENT / "candidate.md"),
                "--tasks", str(AGENT / "tasks.json"),
                "--transcript", str(AGENT / "transcript.json"),
                "--junit", str(tmp_path / "j.xml"),
                "--sarif", str(tmp_path / "s.sarif"),
                "--code-quality", str(tmp_path / "cq.json"),
            ]
        )
        assert code == 0
        suite = ET.parse(tmp_path / "j.xml").getroot()
        # One row per task plus the suite row.
        assert suite.get("tests") == "11"
        assert json.loads((tmp_path / "s.sarif").read_text())["version"] == "2.1.0"

    def _trigger(self, tmp_path, extra=()):
        return main(
            [
                "trigger",
                "--repo", str(TRIGGER / "before"),
                "--exclude", "none",
                "--cases", str(TRIGGER / "cases.json"),
                "--selections", str(TRIGGER / "selections-before.json"),
                "--junit", str(tmp_path / "j.xml"),
                "--sarif", str(tmp_path / "s.sarif"),
                *extra,
            ]
        )

    def test_query_rows_are_advisory_when_the_suite_met_its_gate(self, tmp_path):
        """No floors were asked for, so nothing can fall below one. A
        failing JUnit case beside a zero exit code is the disagreement
        the shared decision exists to prevent."""
        code = self._trigger(tmp_path)
        suite = ET.parse(tmp_path / "j.xml").getroot()
        assert code == 0
        assert suite.get("failures") == "0"
        names = {case.get("name") for case in suite.findall("testcase")}
        assert "query/stage-1" in names
        results = json.loads((tmp_path / "s.sarif").read_text())["runs"][0]["results"]
        assert results

    def test_query_rows_fail_when_the_suite_misses_its_floor(self, tmp_path):
        """Once the run has failed, the wrong queries are exactly what a
        reviewer needs pointed at."""
        code = self._trigger(tmp_path, ["--min-exact-match", "0.8"])
        suite = ET.parse(tmp_path / "j.xml").getroot()
        assert code == 1
        assert int(suite.get("failures")) >= 5

    def test_reports_are_written_even_without_a_scored_suite(self, tmp_path):
        code = main(
            [
                "trigger",
                "--repo", str(TRIGGER / "before"),
                "--junit", str(tmp_path / "j.xml"),
            ]
        )
        assert code == 0
        suite = ET.parse(tmp_path / "j.xml").getroot()
        assert suite.get("tests") == "1"

    def test_exports_are_byte_stable_across_runs(self, tmp_path):
        """Artifacts have to stay diffable between runs."""
        for name in ("first", "second"):
            main(
                [
                    "behavioral",
                    "--baseline", str(AGENT / "baseline.md"),
                    "--candidate", str(AGENT / "candidate.md"),
                    "--tasks", str(AGENT / "tasks.json"),
                    "--transcript", str(AGENT / "transcript.json"),
                    "--junit", str(tmp_path / f"{name}.xml"),
                ]
            )
        assert (tmp_path / "first.xml").read_text() == (
            tmp_path / "second.xml"
        ).read_text()
