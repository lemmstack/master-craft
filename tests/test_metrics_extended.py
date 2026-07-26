"""Tests for provider-scoped validation and repository-aware links."""
from aiharness.detect import load_resource, resource_from_text
from aiharness.metrics import (
    analyze_frontmatter,
    analyze_length_budget,
    analyze_links,
    run_analyzers,
)
from aiharness.providers import get_adapter


class TestFrontmatterFieldValidation:
    def test_unknown_frontmatter_field_is_adapter_warning(self):
        document = (
            "---\nname: x\ndescription: A long enough description for routing.\n"
            "colour: blue\n---\nbody content with enough words for analysis.\n"
        )
        resource = resource_from_text(".claude/agents/a.md", document)
        assert analyze_frontmatter(resource).score == 100.0
        adapter, kind = get_adapter(".claude/agents/a.md", document)
        findings = adapter.validate(".claude/agents/a.md", document, kind)
        unknown = [finding for finding in findings if finding.rule_id.endswith("unknown-field")]
        assert unknown
        assert all(finding.severity == "warning" for finding in unknown)

    def test_known_claude_code_fields_accepted(self):
        document = (
            "---\nname: x\ndescription: A long enough description for routing.\n"
            "tools: [Read, Grep]\nmodel: sonnet\nallowed-tools: [Bash]\n"
            "---\nbody\n"
        )
        resource = resource_from_text("agents/a.md", document)
        assert analyze_frontmatter(resource).score == 100.0

    def test_non_list_non_string_tools_flagged(self):
        document = (
            "---\nname: x\ndescription: A long enough description for routing.\n"
            "tools: 42\n---\nbody\n"
        )
        resource = resource_from_text("agents/a.md", document)
        result = analyze_frontmatter(resource)
        assert any("tools" in finding for finding in result.findings)


class TestRelativeLinkExistence:
    def test_missing_relative_file_flagged_when_on_disk(self, tmp_path):
        document = "# T\n\nSee [ref](./missing-file.md).\n"
        path = tmp_path / "docs" / "d.md"
        path.parent.mkdir()
        path.write_text(document)
        result = analyze_links(load_resource(str(path)))
        assert result.score < 100.0
        assert any("missing-file.md" in finding for finding in result.findings)

    def test_existing_relative_file_passes(self, tmp_path):
        (tmp_path / "docs").mkdir()
        (tmp_path / "docs" / "other.md").write_text("# Other\n")
        path = tmp_path / "docs" / "d.md"
        path.write_text("# T\n\nSee [ref](other.md).\n")
        assert analyze_links(load_resource(str(path))).score == 100.0

    def test_relative_links_skipped_for_in_memory_text(self):
        resource = resource_from_text("docs/d.md", "# T\n\nSee [ref](./missing.md).\n")
        assert analyze_links(resource).score == 100.0

    def test_external_and_absolute_links_never_probed(self, tmp_path):
        path = tmp_path / "d.md"
        path.write_text(
            "# T\n\n[a](https://example.test) [b](mailto:x@y.z) [c](/etc/passwd)\n"
        )
        assert analyze_links(load_resource(str(path))).score == 100.0


class TestTokenEstimatorIdentity:
    def test_details_declare_the_estimator(self):
        resource = resource_from_text("prompts/p.txt", "Summarize the document.")
        details = analyze_length_budget(resource).details
        assert details["estimator"] == "chars_div_4_approximation"


class TestInapplicableMetrics:
    """A metric with no weight for a resource type is not being judged,
    so it must not publish a sub-score or findings for that type."""

    def test_zero_weighted_metrics_do_not_run(self):
        resource = resource_from_text(
            "references/api.md",
            "# API\n\nThe endpoint returns JSON. Rate limits apply per key.\n",
        )
        inapplicable = {m.id: m for m in run_analyzers(resource) if m.weight == 0.0}
        # References are not scored on imperatives or testable assertions.
        assert {"actionability.imperatives", "actionability.assertions"} <= set(
            inapplicable
        )
        for metric in inapplicable.values():
            assert metric.score == 100.0
            assert metric.findings == []
            assert metric.details == {"applicable": False}

    def test_applicable_metrics_still_report(self):
        resource = resource_from_text(
            "prompts/p.md", "Maybe consider summarizing something somehow.\n"
        )
        applicable = [m for m in run_analyzers(resource) if m.weight > 0]
        assert any(m.findings for m in applicable)
