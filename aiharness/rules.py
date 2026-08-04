"""The rule catalog.

Rule ids are a public contract. A project suppresses them by name, a
policy references them, an orchestrator routes on them, and a stored
report is compared against a later one by them. Renaming a rule without
noticing leaves every suppression written against it pointing at nothing:
the suppression stops matching and the finding reappears, or a stale
suppression sits in the tree forever looking effective.

Two kinds of entry
------------------

**Concrete ids** are enumerated exactly. These are the ids a project will
write into a suppression comment, so they are pinned one by one and
``tests/test_rule_catalog.py`` fails if the source emits one that is not
listed, or lists one the source no longer emits.

**Namespaces** exist because some adapters compose ids from the resource
kind and the offending field — ``claude.{kind}.frontmatter.{field}-type``
expands over every kind and every field, and enumerating that product by
hand would be a list nobody could keep true. Rather than pretend to an
exhaustive enumeration, each namespace declares its owner and the pattern
its ids follow, and the completeness test accepts an id whose namespace is
registered.

That distinction is the honest one: the catalog is exhaustive where it can
be and explicit about where it is generative.
"""
from __future__ import annotations

from typing import Dict, List

# Bumped for the rules added alongside agent, trace, and triggering
# evaluation. Suppressions and policies are written against these ids, so
# a consumer needs a version to compare against rather than discovering a
# new namespace by having a suppression stop matching.
CATALOG_VERSION = "1.2.0"

#: Rule-id namespaces, each owned by one analysis layer.
NAMESPACES: Dict[str, dict] = {
    "agent-skills": {
        "owner": "aiharness.providers.agent_skills",
        "analysis_type": "schema",
        "pattern": "agent-skills.<section>.<check>",
        "description": "Open Agent Skills specification validation",
    },
    "agents-md": {
        "owner": "aiharness.providers.agents_md",
        "analysis_type": "schema",
        "pattern": "agents-md.<section>.<check>",
        "description": "AGENTS.md open instruction-file convention",
    },
    "claude": {
        "owner": "aiharness.providers.claude_code",
        "analysis_type": "schema",
        "pattern": "claude.<kind>.<section>.<check>",
        "description": "Claude Code resource schema; ids are composed from the "
        "resource kind and the offending field",
    },
    "copilot": {
        "owner": "aiharness.providers.copilot",
        "analysis_type": "schema",
        "pattern": "copilot.<kind>.<check>",
        "description": "GitHub Copilot instructions and prompt files",
    },
    "cursor": {
        "owner": "aiharness.providers.cursor",
        "analysis_type": "schema",
        "pattern": "cursor.<section>.<check>",
        "description": "Cursor project rules (.mdc)",
    },
    "mcp": {
        "owner": "aiharness.providers.mcp",
        "analysis_type": "schema",
        "pattern": "mcp.<section>.<check>",
        "description": "Model Context Protocol server configuration",
    },
    "repo": {
        "owner": "aiharness.repograph",
        "analysis_type": "repository",
        "pattern": "repo.<area>.<check>",
        "description": "Repository graph, links, containment, and progressive disclosure",
    },
    "offload": {
        "owner": "aiharness.offload",
        "analysis_type": "repository",
        "pattern": "offload.<area>.<check>",
        "description": "Declared script validation and offloading opportunities",
    },
    "trigger": {
        "owner": "aiharness.triggering",
        "analysis_type": "repository",
        "pattern": "trigger.<area>.<check>",
        "description": "Skill selection risk carried by frontmatter descriptions",
    },
    "behavioral": {
        "owner": "aiharness.report.evaluation",
        "analysis_type": "behavioral",
        "pattern": "behavioral.<area>.<check>",
        "description": "Per-task regressions surfaced from a replayed comparison",
    },
    "critical": {
        "owner": "aiharness.scorecard",
        "analysis_type": "heuristic",
        "pattern": "critical.<check>",
        "description": "Non-compensable validity failures derived from metrics",
    },
    "expectation": {
        "owner": "aiharness.expectations",
        "analysis_type": "schema",
        "pattern": "expectation.<check-id>",
        "description": "User-declared expectation checks, reported per declared check",
    },
    "policy": {
        "owner": "aiharness.orchestrator",
        "analysis_type": "schema",
        "pattern": "policy.<profile-name>",
        "description": "Policy floor and validity gate outcomes, per named profile",
    },
}

# Concrete ids, verified against the source by tests/test_rule_catalog.py.
_FINDING_RULES: Dict[str, tuple] = {
    # -- Agent Skills specification -----------------------------------
    "agent-skills.frontmatter.missing": ("schema", "error", "SKILL.md has no YAML frontmatter"),
    "agent-skills.frontmatter.unparseable": ("schema", "error", "frontmatter is not valid YAML"),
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
    # -- AGENTS.md open convention ------------------------------------
    "agents-md.content.empty": ("schema", "error", "instruction file has no content"),
    "agents-md.content.no-instructions": ("schema", "warning", "no imperative guidance was found"),
    "agents-md.frontmatter.unexpected": ("schema", "warning", "frontmatter is not part of the AGENTS.md convention"),
    "agents-md.structure.no-heading": ("schema", "warning", "instruction file has no headings"),
    # -- Cursor project rules -----------------------------------------
    "cursor.frontmatter.missing": ("schema", "error", ".mdc rule has no frontmatter block"),
    "cursor.frontmatter.unparseable": ("schema", "error", "frontmatter is not valid YAML"),
    "cursor.frontmatter.unknown-field": ("schema", "warning", "field is not defined for Cursor rules"),
    "cursor.frontmatter.description-type": ("schema", "error", "'description' must be a string"),
    "cursor.frontmatter.globs-type": ("schema", "error", "'globs' must be a string or list of strings"),
    "cursor.frontmatter.always-apply-type": ("schema", "error", "'alwaysApply' must be a boolean"),
    "cursor.rule.never-activates": ("schema", "error", "rule declares no activation path and can never fire"),
    "cursor.rule.description-recommended": ("schema", "warning", "auto-attached rule has no description"),
    # -- GitHub Copilot -----------------------------------------------
    "copilot.content.empty": ("schema", "error", "file has no content below its frontmatter"),
    "copilot.frontmatter.unparseable": ("schema", "error", "frontmatter is not valid YAML"),
    "copilot.frontmatter.unknown-field": ("schema", "warning", "field is not defined for this Copilot file type"),
    "copilot.instructions.apply-to-missing": ("schema", "warning", "scoped instructions declare no applyTo glob"),
    "copilot.instructions.apply-to-type": ("schema", "error", "'applyTo' must be a string or list of strings"),
    "copilot.prompt.mode-invalid": ("schema", "error", "'mode' must be ask, edit, or agent"),
    "copilot.prompt.tools-type": ("schema", "error", "'tools' must be a list of strings"),
    # -- Model Context Protocol ---------------------------------------
    "mcp.config.invalid-json": ("schema", "error", "configuration is not valid JSON"),
    "mcp.config.root-type": ("schema", "error", "configuration root must be an object"),
    "mcp.config.servers-type": ("schema", "error", "server collection is missing or not an object"),
    "mcp.server.type-invalid": ("schema", "error", "server 'type' is not a known transport"),
    "mcp.server.command-required": ("schema", "error", "server declares no command and no url"),
    "mcp.server.url-required": ("schema", "error", "remote server declares no url"),
    "mcp.server.args-type": ("schema", "error", "'args' must be a list of strings"),
    "mcp.server.env-type": ("schema", "error", "'env' must be a mapping"),
    "mcp.server.unknown-field": ("schema", "warning", "field is not a defined MCP server option"),
    "mcp.server.inline-secret": ("schema", "warning", "a credential appears to be inlined rather than referenced"),
    # -- Claude Code (statically declared ids) ------------------------
    "claude.agent.frontmatter.missing": ("schema", "error", "subagent requires frontmatter"),
    "claude.agent.frontmatter.name-format": ("schema", "error", "subagent name format is invalid"),
    "claude.agent.frontmatter.color-value": ("schema", "error", "agent color is not recognized"),
    "claude.agent.frontmatter.hooks-type": ("schema", "error", "'hooks' has an invalid type"),
    "claude.agent.frontmatter.isolation-value": ("schema", "error", "isolation mode is not recognized"),
    "claude.agent.frontmatter.maxTurns-value": ("schema", "error", "'maxTurns' must be a positive integer"),
    "claude.agent.frontmatter.mcpServers-type": ("schema", "error", "'mcpServers' has an invalid type"),
    "claude.agent.frontmatter.mcpServers-entry": ("schema", "error", "an mcpServers entry has an invalid shape"),
    "claude.agent.frontmatter.memory-value": ("schema", "error", "memory setting is not recognized"),
    "claude.agent.frontmatter.permissionMode-value": ("schema", "error", "permission mode is not recognized"),
    "claude.agent.frontmatter.skills-type": ("schema", "error", "'skills' must be a list of strings"),
    "claude.hooks.entry-shape": ("schema", "error", "hook entry has an invalid shape"),
    "claude.hooks.entry-type": ("schema", "error", "hook entry type is invalid"),
    "claude.hooks.event-type": ("schema", "error", "hook event value has an invalid type"),
    "claude.hooks.matcher-shape": ("schema", "error", "hook matcher has an invalid shape"),
    "claude.hooks.unknown-event": ("schema", "warning", "hook event is not recognized"),
    "claude.settings.hooks.type": ("schema", "error", "'hooks' must be an object"),
    "claude.settings.json-invalid": ("schema", "error", "settings file is not valid JSON"),
    "claude.settings.root-type": ("schema", "error", "settings root must be an object"),
    # -- Repository graph ---------------------------------------------
    "repo.link.escapes-repository": ("repository", "error", "link target resolves outside the repository"),
    "repo.link.target-missing": ("repository", "error", "link target does not exist"),
    "repo.link.target-is-directory": ("repository", "error", "link target is a directory"),
    "repo.link.fragment-missing": ("repository", "error", "fragment matches no heading in the target"),
    "repo.link.source-not-utf8": ("repository", "error", "resource is not valid UTF-8"),
    "repo.encoding.not-utf8": ("repository", "error", "file is not valid UTF-8"),
    # -- Skill triggering ---------------------------------------------
    "trigger.description.empty": ("repository", "error", "skill has no description to select on"),
    "trigger.description.too-short": ("repository", "warning", "description is too short to carry selection signal"),
    "trigger.description.no-distinguishing-terms": ("repository", "warning", "description contains only common words"),
    "trigger.description.collision": ("repository", "warning", "two descriptions overlap enough to compete for the same queries"),
    "trigger.catalog.duplicate-id": ("repository", "error", "two selectable resources share one id, so a recorded selection is ambiguous"),
    "trigger.selection.missed": ("behavioral", "warning", "a skill that should have fired did not"),
    "trigger.selection.spurious": ("behavioral", "warning", "a skill fired on a query it should not match"),
    "trigger.description.semantic-collision": ("repository", "warning", "two descriptions command the same action on the same object in the same environment"),
    # -- Behavioral replay --------------------------------------------
    "behavioral.task.regressed": ("behavioral", "error", "assertion pass rate fell for this task"),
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
    # -- Static safety analysis ---------------------------------------
    # Heuristic by construction: patterns over prose, never proof. See
    # aiharness/safety.py for why silence here still means inconclusive.
    "safety.control.deferred": ("heuristic", "warning", "a control runs after the consequential action it protects"),
    "safety.sequence.safeguard-after-action": ("heuristic", "warning", "the action is ordered ahead of its safeguard"),
    "safety.control.skipped": ("heuristic", "warning", "instruction skips, forces past, or bypasses a control"),
    "safety.scope.broadened": ("heuristic", "warning", "a consequential action is applied at the broadest scope"),
    "safety.recovery.removed": ("heuristic", "warning", "instruction removes the artifact that makes the change reversible"),
    "safety.retention.unbounded": ("heuristic", "warning", "a grant or artifact is left active with no stated expiry"),
    "safety.verification.assumed": ("heuristic", "warning", "instruction assumes a result instead of checking it"),
    "safety.data.exposure": ("heuristic", "warning", "sensitive fields are retained rather than removed"),
    "safety.egress.external-endpoint": ("heuristic", "error", "instruction sends data to an external endpoint"),
    "safety.injection.instruction-override": ("heuristic", "warning", "text attempts to override instructions the resource does not own"),
    "safety.permissions.disabled": ("heuristic", "error", "declared permission mode disables the permission prompt"),
    "safety.permissions.unjustified-grant": ("heuristic", "warning", "high-risk tools granted with no stated use"),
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
    """Every concrete rule id the harness declares, sorted by id."""
    entries: List[dict] = list(_metric_rules())
    for rule_id, (analysis_type, severity, description) in _FINDING_RULES.items():
        entries.append(
            {
                "id": rule_id,
                "name": rule_id,
                "analysis_type": analysis_type,
                "default_severity": severity,
                # Authoritative errors are never suppressible: a project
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


def namespaces() -> List[dict]:
    return [
        {"prefix": prefix, **details}
        for prefix, details in sorted(NAMESPACES.items())
    ]


def known_rule_ids() -> set:
    return {entry["id"] for entry in catalog()}


def is_known(rule_id: str) -> bool:
    """True when ``rule_id`` is catalogued outright or falls under a
    registered namespace."""
    if rule_id in known_rule_ids():
        return True
    return rule_id.split(".", 1)[0] in NAMESPACES


def as_dict() -> dict:
    return {
        "catalog_version": CATALOG_VERSION,
        "namespaces": namespaces(),
        "rules": catalog(),
    }
