"""Interchange formats: the contract other systems consume.

These exist because a downstream consumer — GitHub code scanning, a
GitLab merge request widget, an orchestrator reading an artifact — will
break silently if the shape drifts, and nothing in the analysis path
would notice.
"""
from __future__ import annotations

import json
from xml.etree import ElementTree as ET

import pytest

from aiharness.cli import main
from aiharness.report.codeclimate import build_code_quality, render_code_quality
from aiharness.report.junit import render_junit
from aiharness.report.model import ReportItem, ResourceReport, items_from_result
from aiharness.report.sarif import SARIF_VERSION, build_sarif, render_sarif
from aiharness.rules import catalog, known_rule_ids
from aiharness.schema import SCHEMA_VERSION, check_compatible, envelope

ITEMS = [
    ReportItem(
        path="agents/reviewer.md",
        rule_id="claude-code.frontmatter.name-required",
        severity="error",
        message="'name' is required",
        analysis_type="schema",
        line=2,
        remediation="Add a name field",
        standard="claude-code@2026-07-25",
    ),
    ReportItem(
        path="agents/reviewer.md",
        rule_id="clarity.hedging",
        severity="warning",
        message="hedge word 'might' appears 2 time(s)",
        analysis_type="heuristic",
        confidence=0.6,
    ),
    ReportItem(
        path="prompts/summarize.md",
        rule_id="offload.opportunity.deterministic-operation",
        severity="info",
        message="instruction describes deterministic operations",
        analysis_type="heuristic",
    ),
]


class TestSarif:
    def test_document_shape(self):
        doc = build_sarif(ITEMS)
        assert doc["version"] == SARIF_VERSION
        assert len(doc["runs"]) == 1
        driver = doc["runs"][0]["tool"]["driver"]
        assert driver["name"] == "aiharness"
        assert {rule["id"] for rule in driver["rules"]} == {
            item.rule_id for item in ITEMS
        }

    def test_severities_map_to_the_sarif_vocabulary(self):
        levels = {
            result["ruleId"]: result["level"]
            for result in build_sarif(ITEMS)["runs"][0]["results"]
        }
        assert levels["claude-code.frontmatter.name-required"] == "error"
        assert levels["clarity.hedging"] == "warning"
        # SARIF has no "info" level; the spec's term is "note".
        assert levels["offload.opportunity.deterministic-operation"] == "note"

    def test_locations_carry_path_and_line(self):
        result = build_sarif(ITEMS)["runs"][0]["results"][0]
        location = result["locations"][0]["physicalLocation"]
        assert location["artifactLocation"]["uri"] == "agents/reviewer.md"
        assert location["region"]["startLine"] == 2

    def test_output_is_byte_identical_across_runs(self):
        assert render_sarif(ITEMS) == render_sarif(list(reversed(ITEMS)))

    def test_is_valid_json(self):
        json.loads(render_sarif(ITEMS))


class TestCodeQuality:
    def test_gitlab_required_fields_present(self):
        for issue in build_code_quality(ITEMS):
            assert issue["description"]
            assert issue["fingerprint"]
            assert issue["severity"] in {"info", "minor", "major", "critical", "blocker"}
            assert issue["location"]["path"]
            assert issue["location"]["lines"]["begin"] >= 1

    def test_fingerprint_is_stable_and_unique(self):
        issues = build_code_quality(ITEMS)
        fingerprints = [issue["fingerprint"] for issue in issues]
        assert len(set(fingerprints)) == len(fingerprints)
        assert fingerprints == [
            issue["fingerprint"] for issue in build_code_quality(ITEMS)
        ]

    def test_fingerprint_survives_a_line_shift(self):
        """A finding that moved because lines were inserted above it is
        the same finding; GitLab would otherwise report it as resolved
        and newly introduced on every reformat."""
        moved = ReportItem(
            path=ITEMS[0].path,
            rule_id=ITEMS[0].rule_id,
            severity=ITEMS[0].severity,
            message=ITEMS[0].message,
            analysis_type=ITEMS[0].analysis_type,
            line=99,
        )
        assert (
            build_code_quality([moved])[0]["fingerprint"]
            == build_code_quality([ITEMS[0]])[0]["fingerprint"]
        )

    def test_is_a_json_array(self):
        assert isinstance(json.loads(render_code_quality(ITEMS)), list)


class TestJUnit:
    RESOURCES = [
        ResourceReport(
            path="agents/reviewer.md",
            status="changed",
            passed=False,
            direction="degraded",
            verdict="degraded",
            gate="repository_failure",
            items=[ITEMS[0]],
            messages=["agents/reviewer.md: DEGRADED"],
        ),
        ResourceReport(path="prompts/ok.md", status="changed", passed=True),
        ResourceReport(path="prompts/gone.md", status="deleted", passed=True),
    ]

    def test_counts_and_structure(self):
        suite = ET.fromstring(render_junit(self.RESOURCES))
        assert suite.tag == "testsuite"
        assert suite.attrib["tests"] == "3"
        assert suite.attrib["failures"] == "1"
        assert suite.attrib["skipped"] == "1"

    def test_failure_names_the_gate_and_the_findings(self):
        suite = ET.fromstring(render_junit(self.RESOURCES))
        failure = suite.find("./testcase[@name='agents/reviewer.md']/failure")
        assert failure is not None
        assert failure.attrib["message"] == "repository_failure"
        assert "claude-code.frontmatter.name-required" in failure.text

    def test_deleted_resources_are_skipped_not_failed(self):
        suite = ET.fromstring(render_junit(self.RESOURCES))
        assert suite.find("./testcase[@name='prompts/gone.md']/skipped") is not None

    def test_output_is_stable(self):
        assert render_junit(self.RESOURCES) == render_junit(self.RESOURCES)


class TestReportModel:
    def test_metric_findings_reach_machine_output_with_stable_ids(self):
        """Heuristic metric findings were strings inside a metric before;
        without this they are absent from every pipeline artifact."""
        result = {
            "findings": [],
            "scorecard": {
                "critical_failures": [],
                "metrics": [
                    {
                        "id": "clarity.hedging",
                        "weight": 1.5,
                        "findings": ["hedge word 'might' appears 2 time(s)"],
                    },
                    {"id": "clarity.ambiguity", "weight": 0.0, "findings": ["ignored"]},
                ],
            },
        }
        items = items_from_result("a.md", result)
        assert [item.rule_id for item in items] == ["clarity.hedging"]

    def test_policy_and_expectation_failures_are_reported(self):
        result = {
            "checks": [{"id": "must_contain[0]", "passed": False, "message": "missing"}],
            "policy": {"name": "strict", "failures": ["score 40.0 is below floor 85.0"]},
        }
        rule_ids = {item.rule_id for item in items_from_result("a.md", result)}
        assert rule_ids == {"expectation.must_contain[0]", "policy.strict"}


class TestSchemaEnvelope:
    def test_envelope_stamps_version_and_kind(self):
        document = envelope("analysis", {"passed": True})
        assert document["schema_version"] == SCHEMA_VERSION
        assert document["kind"] == "analysis"
        assert document["passed"] is True

    def test_unknown_kind_is_rejected(self):
        with pytest.raises(ValueError):
            envelope("not-a-kind", {})

    def test_compatibility_check(self):
        assert check_compatible(envelope("ci", {})) is True
        # A consumer pinned to the previous contract must reject this
        # one: fields were renamed and changed meaning across the bump.
        assert check_compatible(envelope("ci", {}), expected_major=1) is False
        assert check_compatible({"schema_version": "1.0.0"}) is False
        assert check_compatible({}) is False


class TestRuleCatalog:
    def test_catalog_is_sorted_and_unique(self):
        ids = [entry["id"] for entry in catalog()]
        assert ids == sorted(ids)
        assert len(ids) == len(set(ids))

    def test_authoritative_errors_are_never_suppressible(self):
        for entry in catalog():
            if entry["default_severity"] == "error":
                assert entry["suppressible"] is False, entry["id"]

    def test_every_metric_is_catalogued(self):
        from aiharness.metrics import ALL_ANALYZERS

        assert {a.metric_id for a in ALL_ANALYZERS} <= known_rule_ids()

    def test_cli_emits_the_catalog(self, capsys):
        assert main(["rules", "--json"]) == 0
        document = json.loads(capsys.readouterr().out)
        assert document["kind"] == "rules"
        assert len(document["rules"]) == len(catalog())


class TestCliArtifacts:
    def test_analyze_writes_every_interchange_format(self, tmp_path):
        resource = tmp_path / "prompt.md"
        resource.write_text(
            "# Task\n\nMaybe handle things as appropriate.\n", encoding="utf-8"
        )
        sarif = tmp_path / "out" / "results.sarif"
        quality = tmp_path / "out" / "gl-code-quality.json"
        junit = tmp_path / "out" / "junit.xml"
        main(
            [
                "analyze",
                str(resource),
                "--resource-name",
                "prompts/p.md",
                "--sarif",
                str(sarif),
                "--code-quality",
                str(quality),
                "--junit",
                str(junit),
            ]
        )
        assert json.loads(sarif.read_text())["version"] == SARIF_VERSION
        assert isinstance(json.loads(quality.read_text()), list)
        assert ET.fromstring(junit.read_text()).tag == "testsuite"
