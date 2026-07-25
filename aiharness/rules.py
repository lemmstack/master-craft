"""The rule catalog.

Rule ids are a public contract. A project suppresses them by name, a
policy references them, an orchestrator routes on them, and a stored
report is compared against a later one by them. Renaming a rule without
noticing silently disables every suppression written against it — the
suppression stops matching and the finding reappears, or worse, a
suppression written for a since-renamed rule sits in the tree forever
looking effective.

This module is the single enumeration of every id the harness can emit.
``tests/test_rule_catalog.py`` scans the source for rule-id literals and
fails when one is absent here, so a new or renamed rule cannot ship
undocumented.
"""
from __future__ import annotations

from typing import Dict, List

CATALOG_VERSION = "1.0.0"

# Authoritative and advisory findings, keyed by rule id.
_FINDING_RULES: Dict[str, dict] = {
    # -- Agent Skills specification -----------------------------------
    "agent-skills.frontmatter.missing": ("schema", "error", "SKILL.md has no YAML frontmatter"),
    "agent-skills.frontmatter.unparseable": ("schema", "error", "frontmatter is not valid YAML"),
    "agent-skills.frontmatter.name-required": ("schema", "error", "'name' is missing or empty"),
    "agent-skills.frontmatter.description-required": ("schema", "error", "'description' is missing or empty"),
    "agent-skills.frontmatter.unknown-field": ("schema", "warning", "field is not in the pinned specification"),
    "agent-skills.frontmatter.name-length": ("schema", "error", "name exceeds the specified maximum"),
    "agent-skills.frontmatter.name-format": ("schema", "error", "name is not lowercase-hyphenated"),
    "agent-skills.frontmatter.description-length": ("schema", "error", "description exceeds the specified maximum"),
    "agent-skills.frontmatter.compatibility-type": ("schema", "error", "'compatibility' must be a string"),
    "agent-skills.frontmatter.compatibility-length": ("schema", "error", "compatibility length is out of range"),
    "agent-skills.frontmatter.license-type": ("schema", "error", "'license' must be a string"),
    "agent-skills.frontmatter.metadata-type": ("schema", "error", "'metadata' must be a mapping"),
    "agent-skills.frontmatter.metadata-values": ("schema", "error", "metadata keys and values must be strings"),
    "agent-skills.frontmatter.allowed-tools-type": ("schema", "error", "'allowed-tools' must be a string"),
    "agent-skills.location.dir-name-mismatch": ("schema", "error", "skill directory name does not match 'name'"),
    # -- AGENTS.md open standard --------------------------------------
    "agents-md.content.empty": ("schema", "error", "instruction file has no content"),
    "agents-md.frontmatter.unexpected": ("schema", "warning", "AGENTS.md is plain Markdown; frontmatter is not part of the standard"),
    "agents-md.structure.no-heading": ("schema", "warning", "instruction file has no headings to orient a reader"),
    "agents-md.content.no-instructions": ("schema", "warning", "no imperative guidance was found"),
    # -- Cursor project rules -----------------------------------------
    "cursor.frontmatter.missing": ("schema", "error", ".mdc rule has no frontmatter block"),
    "cursor.frontmatter.unparseable": ("schema", "error", "frontmatter is not valid YAML"),
    "cursor.frontmatter.unknown-field": ("schema", "warning", "field is not defined for Cursor rules"),
    "cursor.frontmatter.description-type": ("schema", "error", "'description' must be a string"),
    "cursor.frontmatter.globs-type": ("schema", "error", "'globs' must be a string or list of strings"),
    "cursor.frontmatter.always-apply-type": ("schema", "error", "'alwaysApply' must be a boolean"),
    "cursor.rule.never-activates": ("schema", "error", "rule can never activate: not always-applied, no globs, no description"),
    "cursor.rule.description-recommended": ("schema", "warning", "an agent-requestable rule needs a description to be selected"),
    # -- GitHub Copilot instructions and prompts ----------------------
    "copilot.frontmatter.unparseable": ("schema", "error", "frontmatter is not valid YAML"),
    "copilot.frontmatter.unknown-field": ("schema", "warning", "field is not defined for this Copilot file type"),
    "copilot.instructions.apply-to-type": ("schema", "error", "'applyTo' must be a string or list of strings"),
    "copilot.instructions.apply-to-missing": ("schema", "warning", "a scoped instructions file should declare applyTo"),
    "copilot.prompt.mode-invalid": ("schema", "error", "'mode' must be ask, edit, or agent"),
    "copilot.prompt.tools-type": ("schema", "error", "'tools' must be a list of strings"),
    "copilot.content.empty": ("schema", "error", "file has no content"),
    # -- MCP server configuration -------------------------------------
    "mcp.config.invalid-json": ("schema", "error", "file is not valid JSON"),
    "mcp.config.root-type": ("schema", "error", "configuration root must be an object"),
    "mcp.config.servers-type": ("schema", "error", "server collection must be an object"),
    "mcp.server.type-invalid": ("schema", "error", "server 'type' is not a known transport"),
    "mcp.server.command-required": ("schema", "error", "a stdio server must declare a command"),
    "mcp.server.url-required": ("schema", "error", "a remote server must declare a url"),
    "mcp.server.args-type": ("schema", "error", "'args' must be a list of strings"),
    "mcp.server.env-type": ("schema", "error", "'env' must be a mapping of strings"),
    "mcp.server.unknown-field": ("schema", "warning", "field is not defined for an MCP server entry"),
    "mcp.server.inline-secret": ("schema", "warning", "a credential appears to be inlined; reference an environment variable instead"),
    # -- Claude Code --------------------------------------------------
    "claude-code.frontmatter.missing": ("schema", "error", "resource requires frontmatter"),
    "claude-code.frontmatter.unparseable": ("schema", "error", "frontmatter is not valid YAML"),
    "claude-code.frontmatter.unknown-field": ("schema", "warning", "field is not in the pinned Claude Code schema"),
    "claude-code.frontmatter.name-required": ("schema", "error", "'name' is required"),
    "claude-code.frontmatter.name-format": ("schema", "error", "name format is invalid"),
    "claude-code.frontmatter.description-required": ("schema", "error", "'description' is required"),
    "claude-code.frontmatter.description-length": ("schema", "error", "description exceeds the maximum"),
    "claude-code.frontmatter.tools-type": ("schema", "error", "'tools' has an invalid type"),
    "claude-code.frontmatter.unknown-tool": ("schema", "warning", "tool name is not recognized"),
    "claude-code.frontmatter.model-invalid": ("schema", "error", "model alias is not recognized"),
    "claude-code.frontmatter.effort-invalid": ("schema", "error", "effort level is not recognized"),
    "claude-code.frontmatter.permission-mode-invalid": ("schema", "error", "permission mode is not recognized"),
    "claude-code.frontmatter.color-invalid": ("schema", "error", "agent color is not recognized"),
    "claude-code.frontmatter.max-turns-type": ("schema", "error", "'maxTurns' must be a positive integer"),
    "claude-code.frontmatter.paths-type": ("schema", "error", "'paths' must be a list of strings"),
    "claude-code.location.dir-name-mismatch": ("schema", "error", "skill directory does not match 'name'"),
    "claude-code.location.file-name-mismatch": ("schema", "error", "agent file name does not match 'name'"),
    "claude-code.settings.invalid-json": ("schema", "error", "settings file is not valid JSON"),
    "claude-code.settings.root-type": ("schema", "error", "settings root must be an object"),
    "claude-code.settings.hooks-type": ("schema", "error", "'hooks' must be an object"),
    "claude-code.settings.hook-event-unknown": ("schema", "warning", "hook event is not recognized"),
    "claude-code.settings.hook-matcher-type": ("schema", "error", "hook matcher entry has an invalid shape"),
    "claude-code.settings.hook-entry-type": ("schema", "error", "hook entry has an invalid shape"),
    "claude-code.settings.hook-type-unknown": ("schema", "error", "hook type is not recognized"),
    "claude-code.settings.hook-command-required": ("schema", "error", "a command hook must declare a command"),
    # -- Repository graph ---------------------------------------------
    "repo.link.escapes-repository": ("repository", "error", "link target resolves outside the repository"),
    "repo.link.target-missing": ("repository", "error", "link target does not exist"),
    "repo.link.target-is-directory": ("repository", "error", "link target is a directory"),
    "repo.link.fragment-missing": ("repository", "error", "fragment matches no heading in the target"),
    "repo.link.source-not-utf8": ("repository", "error", "resource is not valid UTF-8"),
    "repo.encoding.not-utf8": ("repository", "error", "file is not valid UTF-8"),
    "repo.graph.cycle": ("repository", "warning", "references form a cycle"),
    "repo.graph.chain-too-deep": ("repository", "warning", "reference chain exceeds the configured depth"),
    "repo.graph.orphan-reference": ("repository", "warning", "reference file is not linked from any resource"),
    "repo.content.duplicated-block": ("repository", "warning", "a long content block is duplicated across files"),
    "repo.progressive-disclosure.large-unpartitioned-entrypoint": ("repository", "warning", "large entrypoint with no references"),
    "repo.progressive-disclosure.high-eager-fraction": ("repository", "warning", "most reachable content is loaded eagerly"),
    "repo.progressive-disclosure.high-fanout": ("repository", "warning", "entrypoint reaches many files"),
    "repo.progressive-disclosure.oversized-reference": ("repository", "warning", "a referenced document is very large"),
    # -- Script offloading --------------------------------------------
    "offload.script.missing": ("repository", "error", "referenced script does not exist"),
    "offload.script.is-directory": ("repository", "error", "referenced script is a directory"),
    "offload.script.not-utf8": ("repository", "error", "referenced script is not valid UTF-8"),
    "offload.script.no-shebang": ("repository", "warning", "shell script has no shebang"),
    "offload.script.not-executable": ("repository", "warning", "shell script is not executable"),
    "offload.script.shell-syntax": ("repository", "error", "shell script fails a syntax check"),
    "offload.script.python-syntax": ("repository", "error", "Python script has a syntax error"),
    "offload.script.escapes-resource": ("repository", "error", "script resolves outside the resource directory"),
    "offload.hook-script.escapes-project": ("repository", "error", "hook script resolves outside the project"),
    "offload.opportunity.deterministic-operation": ("heuristic", "info", "prose describes a deterministic operation"),
    "offload.opportunity.no-script-declared": ("heuristic", "warning", "deterministic operations with no script referenced"),
}

# Non-compensable validity rules computed from metric output.
_CRITICAL_RULES: Dict[str, str] = {
    "critical.insufficient_content": "body has too little content to assess",
    "critical.frontmatter_invalid": "required frontmatter is missing or unparseable",
    "critical.placeholders": "unresolved placeholders remain in operative prose",
    "critical.broken_links": "operative internal or relative links are broken",
}


def _metric_rules() -> List[dict]:
    from aiharness.metrics import ALL_ANALYZERS

    return [
        {
            "id": analyzer.metric_id,
            "name": analyzer.metric_name,
            "analysis_type": "heuristic",
            "default_severity": "warning",
            "suppressible": True,
            "description": f"deterministic lint metric: {analyzer.metric_name}",
        }
        for analyzer in sorted(ALL_ANALYZERS, key=lambda a: a.metric_id)
    ]


def catalog() -> List[dict]:
    """Every rule id the harness can emit, sorted by id."""
    entries: List[dict] = list(_metric_rules())
    for rule_id, (analysis_type, severity, description) in _FINDING_RULES.items():
        entries.append(
            {
                "id": rule_id,
                "name": rule_id,
                "analysis_type": analysis_type,
                "default_severity": severity,
                # Authoritative errors are never suppressible; a project
                # cannot annotate its way past a schema violation.
                "suppressible": severity != "error",
                "description": description,
            }
        )
    for rule_id, description in _CRITICAL_RULES.items():
        entries.append(
            {
                "id": rule_id,
                "name": rule_id,
                "analysis_type": "heuristic",
                "default_severity": "error",
                "suppressible": False,
                "description": description,
            }
        )
    return sorted(entries, key=lambda entry: entry["id"])


def known_rule_ids() -> set:
    return {entry["id"] for entry in catalog()}


def as_dict() -> dict:
    return {"catalog_version": CATALOG_VERSION, "rules": catalog()}
