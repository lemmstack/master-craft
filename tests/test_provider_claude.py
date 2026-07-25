"""Tests for the Claude Code provider adapter (schema validation with
source spans, versioned standard, official-shaped fixtures)."""
import pytest

from aiharness.providers import get_adapter
from aiharness.providers.claude_code import STANDARD, ClaudeCodeAdapter

ADAPTER = ClaudeCodeAdapter()

VALID_SKILL = """---
name: deploy
description: Deploy the application to staging and verify health checks pass.
allowed-tools: [Bash, Read]
---
# Deploy

Run the deploy pipeline.
"""

VALID_AGENT = """---
name: code-reviewer
description: Review pull request diffs and report defects with line references.
tools: [Read, Grep]
model: sonnet
color: blue
---
# Code Reviewer

Review the diff.
"""


class TestDetection:
    def test_skill_detected(self):
        assert ADAPTER.detect(".claude/skills/deploy/SKILL.md", VALID_SKILL) == "skill"
        assert ADAPTER.detect("skills/deploy/SKILL.md", VALID_SKILL) == "skill"

    def test_agent_detected(self):
        assert ADAPTER.detect(".claude/agents/code-reviewer.md", VALID_AGENT) == "agent"
        assert ADAPTER.detect("agents/code-reviewer.md", VALID_AGENT) == "agent"

    def test_command_detected(self):
        assert ADAPTER.detect(".claude/commands/ship.md", "Run it\n") == "command"

    def test_settings_detected(self):
        assert ADAPTER.detect(".claude/settings.json", "{}") == "settings"

    def test_generic_markdown_not_claimed(self):
        assert ADAPTER.detect("docs/readme.md", "# Hi\n") is None
        assert get_adapter("docs/readme.md", "# Hi\n") is None

    def test_get_adapter_returns_kind(self):
        adapter, kind = get_adapter("skills/deploy/SKILL.md", VALID_SKILL)
        assert kind == "skill"
        assert adapter.standard == STANDARD


class TestSkillValidation:
    def test_valid_skill_has_no_findings(self):
        assert ADAPTER.validate("skills/deploy/SKILL.md", VALID_SKILL, "skill") == []

    def test_missing_frontmatter_is_error_at_line_1(self):
        findings = ADAPTER.validate("skills/deploy/SKILL.md", "# Deploy\n", "skill")
        assert findings[0].severity == "error"
        assert findings[0].rule_id == "claude.skill.frontmatter.missing"
        assert findings[0].line == 1
        assert findings[0].standard == STANDARD

    def test_unknown_field_error_with_line_and_remediation(self):
        doc = VALID_SKILL.replace(
            "allowed-tools: [Bash, Read]", "allowed_tools: [Bash, Read]"
        )
        findings = ADAPTER.validate("skills/deploy/SKILL.md", doc, "skill")
        unknown = [f for f in findings if f.rule_id.endswith("unknown-field")]
        assert unknown and unknown[0].severity == "error"
        assert unknown[0].line == 4  # file line of the offending key
        assert "allowed_tools" in unknown[0].message
        assert unknown[0].remediation

    def test_bad_name_format_is_error(self):
        doc = VALID_SKILL.replace("name: deploy", "name: Deploy_Skill")
        findings = ADAPTER.validate("skills/deploy/SKILL.md", doc, "skill")
        assert any(f.rule_id == "claude.skill.frontmatter.name-format" for f in findings)

    def test_dir_name_mismatch_is_error(self):
        findings = ADAPTER.validate("skills/other-dir/SKILL.md", VALID_SKILL, "skill")
        assert any(
            f.rule_id == "claude.skill.location.dir-name-mismatch" for f in findings
        )

    def test_overlong_description_is_error(self):
        doc = VALID_SKILL.replace(
            "description: Deploy the application to staging and verify health checks pass.",
            "description: " + "x" * 1100,
        )
        findings = ADAPTER.validate("skills/deploy/SKILL.md", doc, "skill")
        assert any(
            f.rule_id == "claude.skill.frontmatter.description-length" for f in findings
        )

    def test_unparseable_frontmatter_is_error(self):
        doc = "---\n::: nope\n---\nbody\n"
        findings = ADAPTER.validate("skills/deploy/SKILL.md", doc, "skill")
        assert findings[0].rule_id == "claude.skill.frontmatter.unparseable"


class TestAgentValidation:
    def test_valid_agent_has_no_findings(self):
        assert (
            ADAPTER.validate("agents/code-reviewer.md", VALID_AGENT, "agent") == []
        )

    def test_unknown_tool_is_warning_not_error(self):
        doc = VALID_AGENT.replace("[Read, Grep]", "[Read, Grepp]")
        findings = ADAPTER.validate("agents/code-reviewer.md", doc, "agent")
        tool = [f for f in findings if f.rule_id.endswith("unknown-tool")]
        assert tool and tool[0].severity == "warning"
        assert tool[0].confidence < 1.0

    def test_mcp_tools_accepted(self):
        doc = VALID_AGENT.replace("[Read, Grep]", "[Read, mcp__github__get_me]")
        assert ADAPTER.validate("agents/code-reviewer.md", doc, "agent") == []

    def test_comma_string_tools_accepted(self):
        doc = VALID_AGENT.replace("tools: [Read, Grep]", "tools: Read, Grep")
        assert ADAPTER.validate("agents/code-reviewer.md", doc, "agent") == []

    def test_bad_model_and_color_are_warnings(self):
        doc = VALID_AGENT.replace("model: sonnet", "model: gpt-4").replace(
            "color: blue", "color: mauve"
        )
        findings = ADAPTER.validate("agents/code-reviewer.md", doc, "agent")
        ids = {f.rule_id for f in findings}
        assert "claude.agent.frontmatter.model-value" in ids
        assert "claude.agent.frontmatter.color-value" in ids
        assert all(f.severity == "warning" for f in findings)

    def test_file_name_mismatch_is_warning(self):
        findings = ADAPTER.validate("agents/reviewer.md", VALID_AGENT, "agent")
        assert any(
            f.rule_id == "claude.agent.location.file-name-mismatch" for f in findings
        )

    def test_tools_wrong_type_is_error(self):
        doc = VALID_AGENT.replace("tools: [Read, Grep]", "tools: 42")
        findings = ADAPTER.validate("agents/code-reviewer.md", doc, "agent")
        assert any(f.rule_id == "claude.agent.frontmatter.tools-type" for f in findings)


class TestCommandValidation:
    def test_command_without_description_warns(self):
        doc = "---\nmodel: haiku\n---\nDo the thing.\n"
        findings = ADAPTER.validate(".claude/commands/ship.md", doc, "command")
        assert any(
            f.rule_id == "claude.command.frontmatter.description-recommended"
            for f in findings
        )

    def test_valid_command_is_clean(self):
        doc = "---\ndescription: Ship the release\nargument-hint: [version]\n---\nShip it.\n"
        assert ADAPTER.validate(".claude/commands/ship.md", doc, "command") == []


class TestSettingsValidation:
    def test_valid_hooks_pass(self):
        text = (
            '{"hooks": {"PreToolUse": [{"matcher": "Bash", '
            '"hooks": [{"type": "command", "command": "echo hi"}]}]}}'
        )
        assert ADAPTER.validate_settings(".claude/settings.json", text) == []

    def test_unknown_event_is_error(self):
        text = '{"hooks": {"BeforeToolUse": []}}'
        findings = ADAPTER.validate_settings(".claude/settings.json", text)
        assert findings[0].rule_id == "claude.settings.hooks.unknown-event"

    def test_missing_command_is_error(self):
        text = (
            '{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": ""}]}]}}'
        )
        findings = ADAPTER.validate_settings(".claude/settings.json", text)
        assert any(
            f.rule_id == "claude.settings.hooks.command-required" for f in findings
        )

    def test_invalid_json_is_error_with_line(self):
        findings = ADAPTER.validate_settings(".claude/settings.json", "{broken")
        assert findings[0].rule_id == "claude.settings.json-invalid"
        assert findings[0].line == 1

    def test_bad_shapes_are_errors(self):
        text = '{"hooks": {"Stop": [{"nope": 1}], "PreToolUse": "x"}}'
        findings = ADAPTER.validate_settings(".claude/settings.json", text)
        ids = {f.rule_id for f in findings}
        assert "claude.settings.hooks.matcher-shape" in ids
        assert "claude.settings.hooks.event-type" in ids

    def test_settings_without_hooks_is_clean(self):
        assert ADAPTER.validate_settings(".claude/settings.json", "{}") == []


class TestFindingModel:
    def test_finding_dict_shape(self):
        findings = ADAPTER.validate("skills/deploy/SKILL.md", "# X\n", "skill")
        d = findings[0].as_dict()
        assert d["rule_id"] and d["severity"] and d["standard"]
        assert d["analysis_type"] == "schema"

    def test_invalid_severity_rejected(self):
        from aiharness.findings import Finding

        with pytest.raises(ValueError):
            Finding("x", "fatal", "m", "schema")
