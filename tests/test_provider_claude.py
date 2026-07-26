"""Current Claude Code provider schema fixtures."""
import pytest

from aiharness.providers import get_adapter
from aiharness.providers.agent_skills import STANDARD as AGENT_SKILLS_STANDARD
from aiharness.providers.claude_code import STANDARD, ClaudeCodeAdapter

ADAPTER = ClaudeCodeAdapter()

VALID_SKILL = """---
name: deploy
description: Deploy the application to staging and verify health checks pass.
when_to_use: Use when a staging deployment must be validated.
argument-hint: "[environment]"
arguments: [environment]
allowed-tools: Read, Bash
disallowed-tools: Write
effort: high
context: fork
agent: general-purpose
background: false
paths: [deploy/**]
shell: bash
metadata:
  owner: release-team
hooks:
  PreToolUse:
    - matcher: Bash
      hooks:
        - type: prompt
          prompt: Confirm this is a validation command.
---
# Deploy

Run the deploy validation and report the exact result with supporting evidence.
"""

VALID_AGENT = """---
name: code-reviewer
description: Review pull request diffs and report defects with line references.
tools: Read, Grep
disallowedTools: Write
model: inherit
permissionMode: plan
maxTurns: 8
skills: [release-audit]
mcpServers:
  - quality:
      type: http
      url: https://quality.example.test/mcp
memory: project
background: false
effort: high
isolation: worktree
color: blue
initialPrompt: Inspect the entire changed instruction.
hooks:
  PreToolUse:
    - matcher: Bash
      hooks:
        - type: agent
          prompt: Decide whether this read-only command is necessary.
---
# Code Reviewer

Review the diff and cite every actionable defect with its exact source location.
"""


class TestDetection:
    def test_skill_detection_is_claude_path_scoped(self):
        assert ADAPTER.detect(".claude/skills/deploy/SKILL.md", VALID_SKILL) == "skill"
        assert ADAPTER.detect("skills/deploy/SKILL.md", VALID_SKILL) is None

    def test_agent_detection_is_claude_path_scoped(self):
        assert ADAPTER.detect(".claude/agents/code-reviewer.md", VALID_AGENT) == "agent"
        assert ADAPTER.detect("agents/code-reviewer.md", VALID_AGENT) is None

    def test_command_and_settings_detected(self):
        assert ADAPTER.detect(".claude/commands/ship.md", "Run it\n") == "command"
        assert ADAPTER.detect(".claude/rules/python.md", "Use Ruff.\n") == "rule"
        assert ADAPTER.detect(".claude/settings.json", "{}") == "settings"
        assert ADAPTER.detect("nested/.claude/settings.local.json", "{}") == "settings"

    def test_generic_markdown_not_claimed(self):
        assert ADAPTER.detect("docs/readme.md", "# Hi\n") is None
        assert get_adapter("docs/readme.md", "# Hi\n") is None

    def test_generic_skill_uses_open_agent_skills_adapter(self):
        adapter, kind = get_adapter("skills/deploy/SKILL.md", VALID_SKILL)
        assert kind == "skill"
        assert adapter.standard == AGENT_SKILLS_STANDARD

    def test_claude_adapter_precedes_generic_skill_adapter(self):
        adapter, kind = get_adapter(".claude/skills/deploy/SKILL.md", VALID_SKILL)
        assert kind == "skill"
        assert adapter.standard == STANDARD


class TestSkillValidation:
    def test_current_skill_fields_are_clean(self):
        assert ADAPTER.validate(
            ".claude/skills/deploy/SKILL.md", VALID_SKILL, "skill"
        ) == []

    def test_frontmatter_is_optional_but_description_is_recommended(self):
        findings = ADAPTER.validate(
            ".claude/skills/deploy/SKILL.md",
            "# Deploy\n\nRun the deployment validation and report exact failures.\n",
            "skill",
        )
        assert findings[0].severity == "warning"
        assert findings[0].rule_id.endswith("description-recommended")
        assert findings[0].line == 1

    def test_missing_description_warns(self):
        doc = "---\nname: deploy\n---\n# Deploy\n\nRun the exact validation steps.\n"
        ids = {
            finding.rule_id
            for finding in ADAPTER.validate(
                ".claude/skills/deploy/SKILL.md", doc, "skill"
            )
        }
        assert "claude.skill.frontmatter.description-recommended" in ids

    def test_unknown_field_has_source_line_and_wrapper_downgrades_it(self):
        doc = VALID_SKILL.replace("allowed-tools:", "allowed_tools:")
        direct = ADAPTER.validate(".claude/skills/deploy/SKILL.md", doc, "skill")
        unknown = [f for f in direct if f.rule_id.endswith("unknown-field")]
        assert unknown and unknown[0].severity == "error"
        assert unknown[0].line == 7
        wrapped, kind = get_adapter(".claude/skills/deploy/SKILL.md", doc)
        wrapped_unknown = [
            f for f in wrapped.validate(".claude/skills/deploy/SKILL.md", doc, kind)
            if f.rule_id.endswith("unknown-field")
        ]
        assert wrapped_unknown[0].severity == "warning"
        assert wrapped_unknown[0].suppressible

    def test_invalid_known_fields_are_errors(self):
        doc = """---
name: Bad_Name
description: 42
arguments: {bad: shape}
disable-model-invocation: no
user-invocable: yes
allowed-tools: 9
effort: extreme
context: inline
background: later
paths: 7
shell: fish
metadata: []
hooks: []
---
Body with enough words to make this malformed skill independently assessable.
"""
        findings = ADAPTER.validate(".claude/skills/bad/SKILL.md", doc, "skill")
        ids = {f.rule_id for f in findings}
        assert {
            "claude.skill.frontmatter.name-format",
            "claude.skill.frontmatter.description-type",
            "claude.skill.frontmatter.arguments-type",
            "claude.skill.frontmatter.allowed-tools-type",
            "claude.skill.frontmatter.effort-value",
            "claude.skill.frontmatter.context-value",
            "claude.skill.frontmatter.paths-type",
            "claude.skill.frontmatter.shell-value",
            "claude.skill.frontmatter.metadata-type",
            "claude.skill.frontmatter.hooks-type",
        } <= ids
        assert sum(f.rule_id.endswith("-type") for f in findings) >= 7

    def test_routing_text_truncation_warns(self):
        doc = VALID_SKILL.replace(
            "description: Deploy the application to staging and verify health checks pass.",
            "description: " + "x" * 1530,
        )
        assert any(
            f.rule_id.endswith("routing-text-truncated")
            for f in ADAPTER.validate(
                ".claude/skills/deploy/SKILL.md", doc, "skill"
            )
        )

    def test_unparseable_frontmatter_is_error(self):
        doc = "---\nname: [unclosed\n---\nbody\n"
        findings = ADAPTER.validate(
            ".claude/skills/deploy/SKILL.md", doc, "skill"
        )
        assert findings[0].rule_id == "claude.skill.frontmatter.unparseable"


class TestAgentValidation:
    def test_current_agent_fields_are_clean(self):
        assert ADAPTER.validate(
            ".claude/agents/code-reviewer.md", VALID_AGENT, "agent"
        ) == []

    def test_missing_frontmatter_is_error(self):
        findings = ADAPTER.validate(
            ".claude/agents/code-reviewer.md", "# Reviewer\n", "agent"
        )
        assert findings[0].rule_id == "claude.agent.frontmatter.missing"

    def test_name_and_description_are_required(self):
        findings = ADAPTER.validate(
            ".claude/agents/reviewer.md", "---\nname: ''\n---\nReview carefully.\n", "agent"
        )
        ids = {f.rule_id for f in findings}
        assert "claude.agent.frontmatter.name-required" in ids
        assert "claude.agent.frontmatter.description-required" in ids

    def test_unknown_tool_warns_and_mcp_tools_pass(self):
        bad = VALID_AGENT.replace("Read, Grep", "Read, Grepp")
        findings = ADAPTER.validate(
            ".claude/agents/code-reviewer.md", bad, "agent"
        )
        tool = [f for f in findings if f.rule_id.endswith("unknown-tool")]
        assert tool and tool[0].severity == "warning"
        good = VALID_AGENT.replace("Read, Grep", "Read, mcp__github__get_me")
        assert ADAPTER.validate(
            ".claude/agents/code-reviewer.md", good, "agent"
        ) == []

    def test_invalid_agent_values_and_types_are_rejected(self):
        doc = """---
name: reviewer-2
description: Review instructions and report every precise actionable defect.
tools: 42
disallowedTools: {bad: value}
model: 7
permissionMode: unlimited
maxTurns: 0
skills: {bad: value}
mcpServers: 9
hooks: []
memory: forever
background: later
effort: extreme
isolation: container
color: mauve
initialPrompt: []
---
Review every instruction carefully and report exact evidence for each defect.
"""
        ids = {
            f.rule_id
            for f in ADAPTER.validate(
                ".claude/agents/reviewer-2.md", doc, "agent"
            )
        }
        assert {
            "claude.agent.frontmatter.name-format",
            "claude.agent.frontmatter.tools-type",
            "claude.agent.frontmatter.disallowedTools-type",
            "claude.agent.frontmatter.model-type",
            "claude.agent.frontmatter.permissionMode-value",
            "claude.agent.frontmatter.maxTurns-value",
            "claude.agent.frontmatter.skills-type",
            "claude.agent.frontmatter.mcpServers-type",
            "claude.agent.frontmatter.hooks-type",
            "claude.agent.frontmatter.memory-value",
            "claude.agent.frontmatter.background-type",
            "claude.agent.frontmatter.effort-value",
            "claude.agent.frontmatter.isolation-value",
            "claude.agent.frontmatter.color-value",
            "claude.agent.frontmatter.initialPrompt-type",
        } <= ids

    def test_malformed_inline_mcp_server_entry_is_rejected(self):
        doc = VALID_AGENT.replace(
            "  - quality:\n      type: http\n      url: https://quality.example.test/mcp",
            "  - quality: not-a-server-config",
        )
        ids = {
            f.rule_id
            for f in ADAPTER.validate(
                ".claude/agents/code-reviewer.md", doc, "agent"
            )
        }
        assert "claude.agent.frontmatter.mcpServers-entry" in ids

    def test_documented_boolean_spellings_are_accepted(self):
        doc = VALID_AGENT.replace("background: false", 'background: "1"')
        assert ADAPTER.validate(
            ".claude/agents/code-reviewer.md", doc, "agent"
        ) == []


class TestCommandValidation:
    def test_command_without_frontmatter_warns(self):
        findings = ADAPTER.validate(
            ".claude/commands/ship.md", "Ship the validated release safely.\n", "command"
        )
        assert findings[0].rule_id.endswith("description-recommended")

    def test_valid_command_is_clean(self):
        doc = (
            "---\ndescription: Ship the release\n"
            'argument-hint: "[version]"\n---\n'
            "Validate the version, then ship the release and report its identifier.\n"
        )
        assert ADAPTER.validate(".claude/commands/ship.md", doc, "command") == []


class TestRuleValidation:
    def test_rule_without_frontmatter_is_valid(self):
        assert ADAPTER.validate(
            ".claude/rules/general.md",
            "Use repository conventions and run the documented tests.\n",
            "rule",
        ) == []

    def test_path_scoped_rule_accepts_string_or_list(self):
        for paths in ('"src/**/*.py"', "[src/**/*.py, tests/**/*.py]"):
            doc = (
                f"---\npaths: {paths}\n---\n"
                "Use Ruff and run the focused Python tests before reporting success.\n"
            )
            assert ADAPTER.validate(
                ".claude/rules/python.md", doc, "rule"
            ) == []

    def test_rule_rejects_malformed_paths_type(self):
        doc = (
            "---\npaths: 42\n---\n"
            "Use repository conventions and report failed checks.\n"
        )
        findings = ADAPTER.validate(
            ".claude/rules/general.md", doc, "rule"
        )
        assert findings[0].rule_id == "claude.rule.frontmatter.paths-type"


class TestSettingsValidation:
    def test_current_events_and_all_hook_types_pass(self):
        text = """{
          "hooks": {
            "PermissionRequest": [{"matcher": "Bash", "hooks": [
              {"type": "command", "command": "echo ok"},
              {"type": "http", "url": "https://audit.example.test/hook"},
              {"type": "mcp_tool", "server": "quality", "tool": "record"},
              {"type": "prompt", "prompt": "Check the request."},
              {"type": "agent", "prompt": "Assess the request."}
            ]}],
            "ConfigChange": []
          }
        }"""
        assert ADAPTER.validate_settings(".claude/settings.json", text) == []

    def test_unknown_event_is_error(self):
        findings = ADAPTER.validate_settings(
            ".claude/settings.json", '{"hooks": {"BeforeToolUse": []}}'
        )
        assert findings[0].rule_id == "claude.hooks.unknown-event"

    @pytest.mark.parametrize(
        ("hook_type", "field"),
        [
            ("command", "command"),
            ("http", "url"),
            ("prompt", "prompt"),
            ("agent", "prompt"),
            ("mcp_tool", "tool"),
        ],
    )
    def test_missing_required_hook_payload_is_error(self, hook_type, field):
        text = (
            '{"hooks": {"Stop": [{"hooks": ['
            f'{{"type": "{hook_type}"}}'
            "]}]}}"
        )
        findings = ADAPTER.validate_settings(".claude/settings.json", text)
        assert any(
            f.rule_id == f"claude.hooks.{hook_type}-required"
            and field in f.message
            for f in findings
        )

    def test_mcp_hook_requires_both_server_and_tool(self):
        text = """{
          "hooks": {
            "ConfigChange": [{"hooks": [
              {"type": "mcp_tool", "server": "quality"},
              {"type": "mcp_tool", "tool": "record"}
            ]}]
          }
        }"""
        findings = ADAPTER.validate_settings(".claude/settings.json", text)
        assert [finding.rule_id for finding in findings] == [
            "claude.hooks.mcp_tool-required",
            "claude.hooks.mcp_tool-required",
        ]
        assert "'tool'" in findings[0].message
        assert "'server'" in findings[1].message

    def test_invalid_json_root_and_hooks_type_are_errors(self):
        invalid = ADAPTER.validate_settings(".claude/settings.json", "{broken")
        assert invalid[0].rule_id == "claude.settings.json-invalid"
        duplicate = ADAPTER.validate_settings(
            ".claude/settings.json", '{"hooks": {}, "hooks": {}}'
        )
        assert duplicate[0].rule_id == "claude.settings.json-invalid"
        assert "duplicate JSON key" in duplicate[0].message
        root = ADAPTER.validate_settings(".claude/settings.json", "[]")
        assert root[0].rule_id == "claude.settings.root-type"
        hooks = ADAPTER.validate_settings(
            ".claude/settings.json", '{"hooks": []}'
        )
        assert hooks[0].rule_id == "claude.settings.hooks.type"

    def test_bad_hook_shapes_are_errors(self):
        text = """{"hooks": {
          "Stop": [{"nope": 1}, {"hooks": [7, {"type": "unknown"}]}],
          "PreToolUse": "x"
        }}"""
        ids = {
            f.rule_id
            for f in ADAPTER.validate_settings(".claude/settings.json", text)
        }
        assert {
            "claude.hooks.matcher-shape",
            "claude.hooks.event-type",
            "claude.hooks.entry-shape",
            "claude.hooks.entry-type",
        } <= ids

    def test_settings_without_hooks_is_clean(self):
        assert ADAPTER.validate_settings(".claude/settings.json", "{}") == []


def test_validate_rejects_unsupported_kind():
    with pytest.raises(ValueError, match="unsupported"):
        ADAPTER.validate("x", "body", "tool")


def test_finding_model_rejects_invalid_severity():
    from aiharness.findings import Finding

    with pytest.raises(ValueError):
        Finding("x", "fatal", "m", "schema")
