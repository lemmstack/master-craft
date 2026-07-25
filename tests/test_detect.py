"""Tests for resource type detection."""
import pytest

from aiharness.detect import ResourceType, detect_type, load_resource


AGENT_DOC = """---
name: code-reviewer
description: Reviews pull requests for defects
tools: [Read, Grep]
---
# Code Reviewer

Review the diff and report defects.
"""

SKILL_DOC = """---
name: deploy
description: Deploy the application to staging
---
# Deploy

Run the deploy script.
"""

PROMPT_DOC = "Summarize the following document in three bullet points.\n"

REFERENCE_DOC = """# API Reference

## Endpoints

### GET /users

Returns users.
"""


class TestDetectType:
    def test_agent_detected_by_tools_field(self):
        assert detect_type("agents/code-reviewer.md", AGENT_DOC) == ResourceType.AGENT

    def test_skill_detected_by_skill_filename(self):
        assert detect_type("skills/deploy/SKILL.md", SKILL_DOC) == ResourceType.SKILL

    def test_frontmatter_without_tools_outside_skill_dir_is_agent(self):
        assert detect_type("resources/thing.md", SKILL_DOC) == ResourceType.AGENT

    def test_prompt_detected_for_plain_text(self):
        assert detect_type("prompts/summarize.txt", PROMPT_DOC) == ResourceType.PROMPT

    def test_reference_detected_for_headed_markdown(self):
        assert detect_type("docs/api.md", REFERENCE_DOC) == ResourceType.REFERENCE

    def test_markdown_without_headings_is_prompt(self):
        assert detect_type("misc/x.md", "Do the thing carefully.\n") == ResourceType.PROMPT

    def test_agents_directory_hint(self):
        assert detect_type("agents/foo.md", "Just text\n") == ResourceType.AGENT

    def test_prompts_directory_hint(self):
        assert detect_type("prompts/foo.md", REFERENCE_DOC) == ResourceType.PROMPT

    def test_claude_rule_with_frontmatter_is_an_instruction(self):
        rule = "---\npaths: [src/**/*.py]\n---\nUse Ruff for Python files.\n"
        assert (
            detect_type(".claude/rules/python/style.md", rule)
            == ResourceType.PROMPT
        )


class TestLoadResource:
    def test_load_resource_reads_and_detects(self, tmp_path):
        p = tmp_path / "agents" / "rev.md"
        p.parent.mkdir()
        p.write_text(AGENT_DOC)
        res = load_resource(str(p))
        assert res.type == ResourceType.AGENT
        assert res.frontmatter == {
            "name": "code-reviewer",
            "description": "Reviews pull requests for defects",
            "tools": ["Read", "Grep"],
        }
        assert res.body.startswith("# Code Reviewer")
        assert res.path.endswith("rev.md")

    def test_load_resource_type_override(self, tmp_path):
        p = tmp_path / "x.md"
        p.write_text(PROMPT_DOC)
        res = load_resource(str(p), type_override="reference")
        assert res.type == ResourceType.REFERENCE

    def test_load_resource_invalid_override_raises(self, tmp_path):
        p = tmp_path / "x.md"
        p.write_text(PROMPT_DOC)
        with pytest.raises(ValueError):
            load_resource(str(p), type_override="nonsense")

    def test_load_resource_missing_file_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_resource(str(tmp_path / "missing.md"))

    def test_load_resource_broken_frontmatter_kept_as_empty(self, tmp_path):
        p = tmp_path / "broken.md"
        p.write_text("---\nname: [not closed\n---\n# Body\n")
        res = load_resource(str(p))
        assert res.frontmatter == {}
        assert res.frontmatter_error is not None

    def test_resource_from_text(self):
        from aiharness.detect import resource_from_text

        res = resource_from_text("inline.md", AGENT_DOC)
        assert res.type == ResourceType.AGENT
        assert res.raw == AGENT_DOC
