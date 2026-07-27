"""Cross-vendor provider adapters and the extension registry.

The point of these is that the harness is not a single-vendor tool with a
generic fallback. Each adapter is tested for what it catches *and* for
what it leaves alone, because an adapter that fires on valid files is
worse than no adapter at all.
"""
from __future__ import annotations

import pytest

from aiharness.detect import ResourceType, detect_type
from aiharness.expectations import DEFAULT_RESOURCE_GLOBS
from aiharness.findings import Finding
from aiharness.providers import (
    get_adapter,
    register_adapter,
    reset_adapters,
    supported_standards,
)


def _validate(path, text):
    hit = get_adapter(path, text)
    assert hit is not None, f"no adapter claimed {path}"
    adapter, kind = hit
    return adapter.provider, kind, adapter.validate(path, text, kind)


def _rule_ids(findings):
    return {finding.rule_id for finding in findings}


def _errors(findings):
    return {f.rule_id for f in findings if f.severity == "error"}


class TestAgentsMd:
    VALID = (
        "# Repository instructions\n\n"
        "## Build\n\nRun `make build`.\n\n"
        "## Test\n\nAlways run `make test` before opening a review.\n"
    )

    def test_claims_the_open_standard_file(self):
        provider, kind, findings = _validate("AGENTS.md", self.VALID)
        assert (provider, kind) == ("agents-md", "instructions")
        assert findings == []

    def test_claims_vendor_variants_of_the_same_shape(self):
        for name in ("CLAUDE.md", "GEMINI.md", "docs/AGENTS.md"):
            provider, kind, _ = _validate(name, self.VALID)
            assert provider == "agents-md"

    def test_empty_instruction_file_is_an_error(self):
        _, _, findings = _validate("AGENTS.md", "\n\n")
        assert _errors(findings) == {"agents-md.content.empty"}

    def test_frontmatter_is_flagged_but_not_fatal(self):
        _, _, findings = _validate(
            "AGENTS.md", "---\nname: repo\n---\n\n# Guide\n\nAlways run the tests.\n"
        )
        assert "agents-md.frontmatter.unexpected" in _rule_ids(findings)
        assert _errors(findings) == set()

    def test_descriptive_file_with_no_guidance_is_flagged(self):
        _, _, findings = _validate(
            "AGENTS.md",
            "# About\n\nThis repository contains a library for parsing dates.\n",
        )
        assert "agents-md.content.no-instructions" in _rule_ids(findings)


class TestCursorRules:
    def test_auto_attached_rule_is_clean(self):
        provider, kind, findings = _validate(
            ".cursor/rules/style.mdc",
            "---\ndescription: Style rules\nglobs: '**/*.ts'\nalwaysApply: false\n---\n\nUse tabs.\n",
        )
        assert (provider, kind) == ("cursor", "rule")
        assert findings == []

    def test_rule_with_no_activation_path_can_never_fire(self):
        """The highest-value check on this format: the rule is inert and
        nothing else in the repository would say so."""
        _, _, findings = _validate(
            ".cursor/rules/orphan.mdc",
            "---\nalwaysApply: false\n---\n\nSome guidance nobody will ever see.\n",
        )
        assert "cursor.rule.never-activates" in _errors(findings)

    def test_always_applied_rule_needs_nothing_else(self):
        _, _, findings = _validate(
            ".cursor/rules/base.mdc",
            "---\nalwaysApply: true\n---\n\nNever commit secrets.\n",
        )
        assert _errors(findings) == set()

    def test_missing_frontmatter_is_an_error(self):
        _, _, findings = _validate(".cursor/rules/x.mdc", "Just prose.\n")
        assert _errors(findings) == {"cursor.frontmatter.missing"}

    def test_wrong_types_are_errors(self):
        _, _, findings = _validate(
            ".cursor/rules/x.mdc",
            "---\ndescription: 12\nglobs: 5\nalwaysApply: yes-please\n---\n\nText.\n",
        )
        assert {
            "cursor.frontmatter.description-type",
            "cursor.frontmatter.globs-type",
            "cursor.frontmatter.always-apply-type",
        } <= _errors(findings)

    def test_glob_only_rule_is_advised_to_add_a_description(self):
        _, _, findings = _validate(
            ".cursor/rules/x.mdc",
            "---\nglobs: '**/*.py'\n---\n\nUse black.\n",
        )
        assert "cursor.rule.description-recommended" in _rule_ids(findings)
        assert _errors(findings) == set()


class TestCopilot:
    def test_repository_instructions_need_no_frontmatter(self):
        provider, kind, findings = _validate(
            ".github/copilot-instructions.md", "# Project\n\nRun make test.\n"
        )
        assert (provider, kind) == ("github-copilot", "repository-instructions")
        assert findings == []

    def test_scoped_instructions_without_apply_to_are_flagged(self):
        _, _, findings = _validate(
            ".github/instructions/py.instructions.md",
            "---\ndescription: Python\n---\n\nUse ruff.\n",
        )
        assert "copilot.instructions.apply-to-missing" in _rule_ids(findings)

    def test_apply_to_accepts_a_string_or_a_list(self):
        for value in ("'**/*.py'", "\n  - '**/*.py'\n  - '**/*.pyi'"):
            _, _, findings = _validate(
                ".github/instructions/py.instructions.md",
                f"---\napplyTo: {value}\n---\n\nUse ruff.\n",
            )
            assert _errors(findings) == set()

    def test_apply_to_of_the_wrong_type_is_an_error(self):
        _, _, findings = _validate(
            ".github/instructions/py.instructions.md",
            "---\napplyTo: 42\n---\n\nUse ruff.\n",
        )
        assert "copilot.instructions.apply-to-type" in _errors(findings)

    def test_prompt_mode_is_validated(self):
        _, _, findings = _validate(
            ".github/prompts/x.prompt.md",
            "---\nmode: supervise\n---\n\nReview the diff.\n",
        )
        assert "copilot.prompt.mode-invalid" in _errors(findings)

    def test_valid_prompt_is_clean(self):
        _, _, findings = _validate(
            ".github/prompts/x.prompt.md",
            "---\nmode: agent\ntools:\n  - codebase\n---\n\nReview the diff.\n",
        )
        assert findings == []

    def test_empty_body_is_an_error(self):
        _, _, findings = _validate(
            ".github/prompts/x.prompt.md", "---\nmode: ask\n---\n\n"
        )
        assert _errors(findings) == {"copilot.content.empty"}


class TestMcp:
    def test_valid_stdio_and_remote_servers_are_clean(self):
        provider, kind, findings = _validate(
            ".mcp.json",
            '{"mcpServers": {"fs": {"command": "npx", "args": ["-y", "srv"]},'
            ' "api": {"type": "http", "url": "https://example.com/mcp"}}}',
        )
        assert (provider, kind) == ("mcp", "servers")
        assert findings == []

    def test_vscode_servers_key_is_supported(self):
        _, _, findings = _validate(
            ".vscode/mcp.json", '{"servers": {"fs": {"command": "uvx"}}}'
        )
        assert _errors(findings) == set()

    def test_server_that_can_never_start_is_an_error(self):
        _, _, findings = _validate(".mcp.json", '{"mcpServers": {"broken": {}}}')
        assert "mcp.server.command-required" in _errors(findings)

    def test_remote_server_without_url_is_an_error(self):
        _, _, findings = _validate(
            ".mcp.json", '{"mcpServers": {"api": {"type": "http"}}}'
        )
        assert "mcp.server.url-required" in _errors(findings)

    def test_unknown_transport_is_an_error(self):
        _, _, findings = _validate(
            ".mcp.json", '{"mcpServers": {"api": {"type": "carrier-pigeon"}}}'
        )
        assert "mcp.server.type-invalid" in _errors(findings)

    def test_duplicate_key_cannot_silently_replace_a_server(self):
        _, _, findings = _validate(
            ".mcp.json",
            '{"mcpServers": {"a": {"command": "x"}}, "mcpServers": {"a": {"command": "y"}}}',
        )
        assert "mcp.config.invalid-json" in _errors(findings)

    def test_inlined_credential_is_flagged(self):
        _, _, findings = _validate(
            ".mcp.json",
            '{"mcpServers": {"api": {"command": "srv", '
            '"env": {"API_TOKEN": "sk-live-abcdef123456"}}}}',
        )
        assert "mcp.server.inline-secret" in _rule_ids(findings)

    def test_environment_reference_is_not_flagged(self):
        """The correct pattern must not be reported, or the check trains
        people to ignore it."""
        for value in ("${env:API_TOKEN}", "$API_TOKEN", "${API_TOKEN}"):
            _, _, findings = _validate(
                ".mcp.json",
                '{"mcpServers": {"api": {"command": "srv", "env": '
                f'{{"API_TOKEN": "{value}"}}}}}}',
            )
            assert "mcp.server.inline-secret" not in _rule_ids(findings), value

    def test_missing_server_collection_is_an_error(self):
        _, _, findings = _validate(".mcp.json", '{"somethingElse": {}}')
        assert "mcp.config.servers-type" in _errors(findings)


class TestDiscoveryAndTyping:
    """A resource the harness never discovers is one its gates never
    protect."""

    import fnmatch as _fnmatch

    CASES = [
        ("AGENTS.md", ResourceType.PROMPT),
        ("GEMINI.md", ResourceType.PROMPT),
        (".cursor/rules/style.mdc", ResourceType.PROMPT),
        (".github/copilot-instructions.md", ResourceType.PROMPT),
        (".github/instructions/py.instructions.md", ResourceType.PROMPT),
        (".github/prompts/review.prompt.md", ResourceType.PROMPT),
        (".windsurf/rules/base.md", ResourceType.PROMPT),
        (".mcp.json", ResourceType.CONFIG),
    ]

    @pytest.mark.parametrize("path,expected", CASES)
    def test_type_detection(self, path, expected):
        assert detect_type(path, "# Title\n\nAlways run tests.\n") is expected

    @pytest.mark.parametrize("path,_expected", CASES)
    def test_discovered_by_default(self, path, _expected):
        assert any(
            self._fnmatch.fnmatch(path, pattern)
            for pattern in DEFAULT_RESOURCE_GLOBS
        ), path

    def test_mcp_config_is_not_scored_as_prose(self):
        """A JSON config has no prose metrics; scoring it would invent a
        number with nothing behind it."""
        from aiharness.detect import resource_from_text
        from aiharness.scorecard import build_scorecard

        card = build_scorecard(
            resource_from_text(".mcp.json", '{"mcpServers": {}}')
        )
        assert card.scored is False
        assert card.scored is False


class TestRegistry:
    def test_supported_standards_are_published(self):
        providers = {entry["provider"] for entry in supported_standards()}
        assert {
            "agent-skills",
            "agents-md",
            "claude-code",
            "cursor",
            "github-copilot",
            "mcp",
        } <= providers
        assert all(entry["standard"] for entry in supported_standards())

    def test_a_project_can_register_its_own_adapter(self):
        class AcmeAdapter:
            provider = "acme"
            standard = "acme@1"

            def detect(self, path, text):
                return "config" if path.endswith(".acme.yml") else None

            def validate(self, path, text, kind):
                return [
                    Finding(
                        rule_id="acme.always",
                        severity="error",
                        message="acme says no",
                        analysis_type="schema",
                    )
                ]

        try:
            register_adapter(AcmeAdapter())
            provider, kind, findings = _validate("service.acme.yml", "a: 1\n")
            assert (provider, kind) == ("acme", "config")
            assert _errors(findings) == {"acme.always"}
        finally:
            reset_adapters()

    def test_registered_adapters_take_precedence_over_builtins(self):
        class OverrideAdapter:
            provider = "override"
            standard = "override@1"

            def detect(self, path, text):
                return "instructions" if path.endswith("AGENTS.md") else None

            def validate(self, path, text, kind):
                return []

        try:
            register_adapter(OverrideAdapter())
            assert _validate("AGENTS.md", "# X\n\nRun tests.\n")[0] == "override"
        finally:
            reset_adapters()
            assert _validate("AGENTS.md", "# X\n\nRun tests.\n")[0] == "agents-md"

    def test_an_object_missing_the_protocol_is_rejected(self):
        with pytest.raises(TypeError):
            register_adapter(object())
