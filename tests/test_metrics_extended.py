"""Tests for scoped provider-format validation and repository-aware
link checking (review findings 4, 5, 9 — see README support matrix)."""
from aiharness.detect import load_resource, resource_from_text
from aiharness.metrics import analyze_frontmatter, analyze_length_budget, analyze_links


class TestFrontmatterFieldValidation:
    def test_unknown_frontmatter_field_flagged(self):
        doc = (
            "---\nname: x\ndescription: A long enough description for routing.\n"
            "colour: blue\n---\nbody\n"
        )
        r = resource_from_text("agents/a.md", doc)
        result = analyze_frontmatter(r)
        assert result.score < 100.0
        assert any("colour" in f and "unknown" in f for f in result.findings)

    def test_known_claude_code_fields_accepted(self):
        doc = (
            "---\nname: x\ndescription: A long enough description for routing.\n"
            "tools: [Read, Grep]\nmodel: sonnet\nallowed-tools: [Bash]\n"
            "---\nbody\n"
        )
        r = resource_from_text("agents/a.md", doc)
        assert analyze_frontmatter(r).score == 100.0

    def test_non_list_non_string_tools_flagged(self):
        doc = (
            "---\nname: x\ndescription: A long enough description for routing.\n"
            "tools: 42\n---\nbody\n"
        )
        r = resource_from_text("agents/a.md", doc)
        result = analyze_frontmatter(r)
        assert any("tools" in f for f in result.findings)


class TestRelativeLinkExistence:
    def test_missing_relative_file_flagged_when_on_disk(self, tmp_path):
        doc = "# T\n\nSee [ref](./missing-file.md).\n"
        p = tmp_path / "docs" / "d.md"
        p.parent.mkdir()
        p.write_text(doc)
        result = analyze_links(load_resource(str(p)))
        assert result.score < 100.0
        assert any("missing-file.md" in f for f in result.findings)

    def test_existing_relative_file_passes(self, tmp_path):
        (tmp_path / "docs").mkdir()
        (tmp_path / "docs" / "other.md").write_text("# Other\n")
        p = tmp_path / "docs" / "d.md"
        p.write_text("# T\n\nSee [ref](other.md).\n")
        assert analyze_links(load_resource(str(p))).score == 100.0

    def test_relative_links_skipped_for_in_memory_text(self):
        # Deterministic for text-only input: no filesystem probing.
        r = resource_from_text("docs/d.md", "# T\n\nSee [ref](./missing.md).\n")
        assert analyze_links(r).score == 100.0

    def test_external_and_absolute_links_never_probed(self, tmp_path):
        p = tmp_path / "d.md"
        p.write_text(
            "# T\n\n[a](https://example.test) [b](mailto:x@y.z) [c](/etc/passwd)\n"
        )
        assert analyze_links(load_resource(str(p))).score == 100.0


class TestTokenEstimatorIdentity:
    def test_details_declare_the_estimator(self):
        r = resource_from_text("prompts/p.txt", "Summarize the document.")
        details = analyze_length_budget(r).details
        assert details["estimator"] == "chars_div_4_approximation"
