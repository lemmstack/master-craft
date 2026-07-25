"""Claude Code provider adapter.

The schema snapshot follows the public Claude Code documentation as of
2026-07-25.  Claude-specific validation is intentionally path-scoped to
``.claude`` resources so provider-neutral Agent Skills are not mislabeled.
"""
from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from typing import List, Optional

from aiharness.findings import Finding, sort_findings
from aiharness.frontmatter import (
    frontmatter_key_lines,
    parse_frontmatter,
    split_frontmatter,
)
from aiharness.jsonutil import DuplicateKeyError, loads_strict

STANDARD = "claude-code@2026-07-25"

_SKILL_FIELDS = frozenset(
    {
        "name",
        "description",
        "when_to_use",
        "argument-hint",
        "arguments",
        "disable-model-invocation",
        "user-invocable",
        "allowed-tools",
        "disallowed-tools",
        "model",
        "effort",
        "context",
        "agent",
        "background",
        "hooks",
        "paths",
        "shell",
        # Open Agent Skills compatibility fields accepted by Claude clients.
        "license",
        "compatibility",
        "metadata",
    }
)
_AGENT_FIELDS = frozenset(
    {
        "name",
        "description",
        "tools",
        "disallowedTools",
        "model",
        "permissionMode",
        "maxTurns",
        "skills",
        "mcpServers",
        "hooks",
        "memory",
        "background",
        "effort",
        "isolation",
        "color",
        "initialPrompt",
    }
)
_RULE_FIELDS = frozenset({"paths"})
_KNOWN_TOOLS = frozenset(
    {
        "Read",
        "Write",
        "Edit",
        "MultiEdit",
        "NotebookEdit",
        "Glob",
        "Grep",
        "Bash",
        "PowerShell",
        "WebFetch",
        "WebSearch",
        "Agent",
        "AskUserQuestion",
        "Skill",
        "LSP",
        "*",
    }
)
_AGENT_NAME_RE = re.compile(r"^[a-z]+(?:-[a-z]+)*$")
_DISPLAY_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_EFFORTS = frozenset({"low", "medium", "high", "xhigh", "max"})
_PERMISSION_MODES = frozenset(
    {
        "default",
        "manual",
        "acceptEdits",
        "auto",
        "dontAsk",
        "bypassPermissions",
        "plan",
    }
)
_AGENT_COLORS = frozenset(
    {"red", "blue", "green", "yellow", "purple", "orange", "pink", "cyan"}
)
_HOOK_EVENTS = frozenset(
    {
        "SessionStart",
        "Setup",
        "UserPromptSubmit",
        "UserPromptExpansion",
        "PreToolUse",
        "PermissionRequest",
        "PermissionDenied",
        "PostToolUse",
        "PostToolUseFailure",
        "PostToolBatch",
        "Notification",
        "MessageDisplay",
        "SubagentStart",
        "SubagentStop",
        "TaskCreated",
        "TaskCompleted",
        "Stop",
        "StopFailure",
        "TeammateIdle",
        "InstructionsLoaded",
        "ConfigChange",
        "CwdChanged",
        "FileChanged",
        "WorktreeCreate",
        "WorktreeRemove",
        "PreCompact",
        "PostCompact",
        "Elicitation",
        "ElicitationResult",
        "SessionEnd",
    }
)
_HOOK_TYPES = frozenset({"command", "http", "mcp_tool", "prompt", "agent"})


def _parts(path: str) -> List[str]:
    return list(PurePosixPath(path.replace("\\", "/")).parts)


def _under_claude(parts: List[str], directory: str) -> bool:
    lowered = [part.lower() for part in parts]
    try:
        claude_index = len(lowered) - 1 - lowered[::-1].index(".claude")
    except ValueError:
        return False
    return directory in lowered[claude_index + 1 : -1]


class ClaudeCodeAdapter:
    provider = "claude-code"
    standard = STANDARD

    def detect(self, path: str, text: str) -> Optional[str]:
        parts = _parts(path)
        lowered = [part.lower() for part in parts]
        name = lowered[-1] if lowered else ""
        if (
            name in ("settings.json", "settings.local.json")
            and ".claude" in lowered[:-1]
        ):
            return "settings"
        if name == "skill.md" and _under_claude(parts, "skills"):
            return "skill"
        if name.endswith(".md") and _under_claude(parts, "agents"):
            return "agent"
        if name.endswith(".md") and _under_claude(parts, "commands"):
            return "command"
        if name.endswith(".md") and _under_claude(parts, "rules"):
            return "rule"
        return None

    def _finding(
        self,
        rule_id,
        severity,
        message,
        path,
        line=None,
        remediation=None,
        confidence=1.0,
    ) -> Finding:
        return Finding(
            rule_id=rule_id,
            severity=severity,
            message=message,
            analysis_type="schema",
            confidence=confidence,
            path=path,
            line=line,
            standard=self.standard,
            remediation=remediation,
            suppressible=severity != "error",
        )

    def validate(self, path: str, text: str, kind: str) -> List[Finding]:
        if kind == "settings":
            return self.validate_settings(path, text)
        if kind not in {"skill", "agent", "command", "rule"}:
            raise ValueError(f"unsupported Claude Code resource kind {kind!r}")

        fm_text, _ = split_frontmatter(text)
        if fm_text is None:
            if kind == "rule":
                return []
            if kind in {"skill", "command"}:
                return [
                    self._finding(
                        f"claude.{kind}.frontmatter.description-recommended",
                        "warning",
                        "frontmatter is optional, but a description is recommended for routing",
                        path,
                        line=1,
                        confidence=0.95,
                    )
                ]
            return [
                self._finding(
                    "claude.agent.frontmatter.missing",
                    "error",
                    "subagent frontmatter is required",
                    path,
                    line=1,
                    remediation="Add YAML frontmatter with name and description",
                )
            ]

        key_lines = frontmatter_key_lines(fm_text)
        try:
            data = parse_frontmatter(fm_text)
        except ValueError as exc:
            return [
                self._finding(
                    f"claude.{kind}.frontmatter.unparseable",
                    "error",
                    f"frontmatter does not parse as YAML: {exc}",
                    path,
                    line=2,
                    remediation="Fix the YAML frontmatter",
                )
            ]
        if kind == "agent":
            return sort_findings(self._validate_agent(path, data, key_lines))
        if kind == "rule":
            return sort_findings(self._validate_rule(path, data, key_lines))
        return sort_findings(
            self._validate_skill_like(kind, path, data, key_lines)
        )

    def _unknown_fields(self, kind, path, data, key_lines, allowed):
        return [
            self._finding(
                f"claude.{kind}.frontmatter.unknown-field",
                "error",
                f"unknown frontmatter field {field!r} for a Claude Code {kind}",
                path,
                line=key_lines.get(field),
                remediation=f"Use one of {sorted(allowed)} or update the pinned adapter",
            )
            for field in sorted(set(data) - allowed)
        ]

    def _require_strings(self, kind, path, data, key_lines, fields):
        out: List[Finding] = []
        for field in fields:
            value = data.get(field)
            if value is not None and not isinstance(value, str):
                out.append(
                    self._finding(
                        f"claude.{kind}.frontmatter.{field}-type",
                        "error",
                        f"'{field}' must be a string, got {type(value).__name__}",
                        path,
                        line=key_lines.get(field),
                    )
                )
        return out

    def _check_boolean_fields(self, kind, path, data, key_lines, fields):
        out: List[Finding] = []
        for field in fields:
            value = data.get(field)
            valid = (
                isinstance(value, bool)
                or (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and value in {0, 1}
                )
                or (
                    isinstance(value, str)
                    and value.lower() in {
                        "true",
                        "false",
                        "yes",
                        "no",
                        "on",
                        "off",
                        "1",
                        "0",
                    }
                )
            )
            if value is not None and not valid:
                out.append(
                    self._finding(
                        f"claude.{kind}.frontmatter.{field}-type",
                        "error",
                        f"'{field}' must be a boolean",
                        path,
                        line=key_lines.get(field),
                    )
                )
        return out

    def _check_string_or_list(self, kind, field, path, data, key_lines):
        value = data.get(field)
        if value is None:
            return []
        if isinstance(value, str):
            return []
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            return []
        return [
            self._finding(
                f"claude.{kind}.frontmatter.{field}-type",
                "error",
                f"'{field}' must be a string or a list of strings",
                path,
                line=key_lines.get(field),
            )
        ]

    def _tool_names(self, value) -> list[str]:
        if isinstance(value, str):
            return [
                item for item in re.split(r"[\s,]+", value.strip()) if item
            ]
        if isinstance(value, list):
            return [item for item in value if isinstance(item, str)]
        return []

    def _check_tools(self, kind, field, path, data, key_lines):
        out = self._check_string_or_list(kind, field, path, data, key_lines)
        if out:
            return out
        for tool in self._tool_names(data.get(field)):
            base = tool.split("(", 1)[0]
            if base.startswith("mcp__") or base in _KNOWN_TOOLS:
                continue
            out.append(
                self._finding(
                    f"claude.{kind}.frontmatter.unknown-tool",
                    "warning",
                    f"tool {tool!r} is not in the adapter's built-in tool snapshot",
                    path,
                    line=key_lines.get(field),
                    confidence=0.6,
                    remediation="Verify the name against the runtime's available tools",
                )
            )
        return out

    def _check_effort(self, kind, path, data, key_lines):
        effort = data.get("effort")
        if effort is None:
            return []
        if not isinstance(effort, str) or effort not in _EFFORTS:
            return [
                self._finding(
                    f"claude.{kind}.frontmatter.effort-value",
                    "error",
                    f"'effort' must be one of {sorted(_EFFORTS)}",
                    path,
                    line=key_lines.get("effort"),
                )
            ]
        return []

    def _validate_skill_like(self, kind, path, data, key_lines):
        out = self._unknown_fields(
            kind, path, data, key_lines, _SKILL_FIELDS
        )
        out += self._require_strings(
            kind,
            path,
            data,
            key_lines,
            {
                "name",
                "description",
                "when_to_use",
                "argument-hint",
                "model",
                "context",
                "agent",
                "shell",
                "license",
                "compatibility",
            },
        )
        out += self._check_boolean_fields(
            kind,
            path,
            data,
            key_lines,
            {"disable-model-invocation", "user-invocable", "background"},
        )
        for field in ("arguments", "paths"):
            out += self._check_string_or_list(kind, field, path, data, key_lines)
        for field in ("allowed-tools", "disallowed-tools"):
            out += self._check_tools(kind, field, path, data, key_lines)
        out += self._check_effort(kind, path, data, key_lines)

        name = data.get("name")
        if isinstance(name, str) and name and not _DISPLAY_NAME_RE.fullmatch(name):
            out.append(
                self._finding(
                    f"claude.{kind}.frontmatter.name-format",
                    "warning",
                    "name is not a portable lowercase letters/digits/hyphens identifier",
                    path,
                    line=key_lines.get("name"),
                    confidence=0.9,
                )
            )
        description = data.get("description")
        when_to_use = data.get("when_to_use")
        listing_length = sum(
            len(value)
            for value in (description, when_to_use)
            if isinstance(value, str)
        )
        if listing_length > 1536:
            out.append(
                self._finding(
                    f"claude.{kind}.frontmatter.routing-text-truncated",
                    "warning",
                    f"description plus when_to_use is {listing_length} characters; Claude truncates the listing at 1536",
                    path,
                    line=key_lines.get("description") or key_lines.get("when_to_use"),
                )
            )
        if not description:
            out.append(
                self._finding(
                    f"claude.{kind}.frontmatter.description-recommended",
                    "warning",
                    "description is recommended so Claude can route the resource reliably",
                    path,
                    line=key_lines.get("description", 2),
                    confidence=0.95,
                )
            )
        context = data.get("context")
        if context is not None and context != "fork":
            out.append(
                self._finding(
                    f"claude.{kind}.frontmatter.context-value",
                    "error",
                    "'context' currently supports only 'fork'",
                    path,
                    line=key_lines.get("context"),
                )
            )
        shell = data.get("shell")
        if shell is not None and shell not in {"bash", "powershell"}:
            out.append(
                self._finding(
                    f"claude.{kind}.frontmatter.shell-value",
                    "error",
                    "'shell' must be 'bash' or 'powershell'",
                    path,
                    line=key_lines.get("shell"),
                )
            )
        metadata = data.get("metadata")
        if metadata is not None and not isinstance(metadata, dict):
            out.append(
                self._finding(
                    f"claude.{kind}.frontmatter.metadata-type",
                    "error",
                    "'metadata' must be a mapping",
                    path,
                    line=key_lines.get("metadata"),
                )
            )
        hooks = data.get("hooks")
        if hooks is not None:
            if not isinstance(hooks, dict):
                out.append(
                    self._finding(
                        f"claude.{kind}.frontmatter.hooks-type",
                        "error",
                        "'hooks' must be an event mapping",
                        path,
                        line=key_lines.get("hooks"),
                    )
                )
            else:
                out += self._validate_hooks(path, hooks, f"{kind}.hooks")
        return out

    def _validate_rule(self, path, data, key_lines):
        out = self._unknown_fields(
            "rule", path, data, key_lines, _RULE_FIELDS
        )
        out += self._check_string_or_list(
            "rule", "paths", path, data, key_lines
        )
        return out

    def _validate_agent(self, path, data, key_lines):
        out = self._unknown_fields(
            "agent", path, data, key_lines, _AGENT_FIELDS
        )
        for field in ("name", "description"):
            value = data.get(field)
            if not isinstance(value, str) or not value.strip():
                out.append(
                    self._finding(
                        f"claude.agent.frontmatter.{field}-required",
                        "error",
                        f"'{field}' is required and must be a non-empty string",
                        path,
                        line=key_lines.get(field, 2),
                    )
                )
        out += self._require_strings(
            "agent",
            path,
            data,
            key_lines,
            {"model", "permissionMode", "memory", "effort", "isolation", "color", "initialPrompt"},
        )
        out += self._check_boolean_fields(
            "agent", path, data, key_lines, {"background"}
        )
        for field in ("tools", "disallowedTools"):
            out += self._check_tools("agent", field, path, data, key_lines)
        skills = data.get("skills")
        if skills is not None and (
            not isinstance(skills, list)
            or not all(isinstance(item, str) for item in skills)
        ):
            out.append(
                self._finding(
                    "claude.agent.frontmatter.skills-type",
                    "error",
                    "'skills' must be a list of skill names",
                    path,
                    line=key_lines.get("skills"),
                )
            )
        out += self._check_effort("agent", path, data, key_lines)

        name = data.get("name")
        if isinstance(name, str) and name and not _AGENT_NAME_RE.fullmatch(name):
            out.append(
                self._finding(
                    "claude.agent.frontmatter.name-format",
                    "error",
                    "name must contain lowercase letters and single hyphens only",
                    path,
                    line=key_lines.get("name"),
                )
            )
        permission_mode = data.get("permissionMode")
        if (
            permission_mode is not None
            and permission_mode not in _PERMISSION_MODES
        ):
            out.append(
                self._finding(
                    "claude.agent.frontmatter.permissionMode-value",
                    "error",
                    f"'permissionMode' must be one of {sorted(_PERMISSION_MODES)}",
                    path,
                    line=key_lines.get("permissionMode"),
                )
            )
        max_turns = data.get("maxTurns")
        if max_turns is not None and (
            isinstance(max_turns, bool)
            or not isinstance(max_turns, int)
            or max_turns < 1
        ):
            out.append(
                self._finding(
                    "claude.agent.frontmatter.maxTurns-value",
                    "error",
                    "'maxTurns' must be a positive integer",
                    path,
                    line=key_lines.get("maxTurns"),
                )
            )
        memory = data.get("memory")
        if memory is not None and memory not in {"user", "project", "local"}:
            out.append(
                self._finding(
                    "claude.agent.frontmatter.memory-value",
                    "error",
                    "'memory' must be 'user', 'project', or 'local'",
                    path,
                    line=key_lines.get("memory"),
                )
            )
        isolation = data.get("isolation")
        if isolation is not None and isolation != "worktree":
            out.append(
                self._finding(
                    "claude.agent.frontmatter.isolation-value",
                    "error",
                    "'isolation' currently supports only 'worktree'",
                    path,
                    line=key_lines.get("isolation"),
                )
            )
        color = data.get("color")
        if color is not None and color not in _AGENT_COLORS:
            out.append(
                self._finding(
                    "claude.agent.frontmatter.color-value",
                    "error",
                    f"'color' must be one of {sorted(_AGENT_COLORS)}",
                    path,
                    line=key_lines.get("color"),
                )
            )
        mcp_servers = data.get("mcpServers")
        if mcp_servers is not None:
            if not isinstance(mcp_servers, list):
                out.append(
                    self._finding(
                        "claude.agent.frontmatter.mcpServers-type",
                        "error",
                        "'mcpServers' must be a list of server names or inline definitions",
                        path,
                        line=key_lines.get("mcpServers"),
                    )
                )
            else:
                malformed = [
                    entry
                    for entry in mcp_servers
                    if not (
                        isinstance(entry, str)
                        or (
                            isinstance(entry, dict)
                            and len(entry) == 1
                            and all(
                                isinstance(key, str)
                                and isinstance(value, dict)
                                for key, value in entry.items()
                            )
                        )
                    )
                ]
                if malformed:
                    out.append(
                        self._finding(
                            "claude.agent.frontmatter.mcpServers-entry",
                            "error",
                            "each mcpServers entry must be a server name or a single-key inline definition",
                            path,
                            line=key_lines.get("mcpServers"),
                        )
                    )
        hooks = data.get("hooks")
        if hooks is not None:
            if not isinstance(hooks, dict):
                out.append(
                    self._finding(
                        "claude.agent.frontmatter.hooks-type",
                        "error",
                        "'hooks' must be an event mapping",
                        path,
                        line=key_lines.get("hooks"),
                    )
                )
            else:
                out += self._validate_hooks(path, hooks, "agent.hooks")
        return out

    def _validate_hooks(self, path: str, hooks: dict, prefix: str):
        out: List[Finding] = []
        for event in sorted(hooks, key=str):
            if event not in _HOOK_EVENTS:
                out.append(
                    self._finding(
                        "claude.hooks.unknown-event",
                        "error",
                        f"unknown hook event {event!r}",
                        path,
                        remediation=f"Use one of {sorted(_HOOK_EVENTS)}",
                    )
                )
                continue
            matchers = hooks[event]
            if not isinstance(matchers, list):
                out.append(
                    self._finding(
                        "claude.hooks.event-type",
                        "error",
                        f"{prefix}[{event!r}] must be a list of matcher objects",
                        path,
                    )
                )
                continue
            for index, matcher in enumerate(matchers):
                where = f"{prefix}[{event!r}][{index}]"
                entries = (
                    matcher.get("hooks") if isinstance(matcher, dict) else None
                )
                if not isinstance(entries, list):
                    out.append(
                        self._finding(
                            "claude.hooks.matcher-shape",
                            "error",
                            f"{where} must contain a 'hooks' list",
                            path,
                        )
                    )
                    continue
                for entry_index, entry in enumerate(entries):
                    entry_where = f"{where}.hooks[{entry_index}]"
                    if not isinstance(entry, dict):
                        out.append(
                            self._finding(
                                "claude.hooks.entry-shape",
                                "error",
                                f"{entry_where} must be an object",
                                path,
                            )
                        )
                        continue
                    hook_type = entry.get("type")
                    if hook_type not in _HOOK_TYPES:
                        out.append(
                            self._finding(
                                "claude.hooks.entry-type",
                                "error",
                                f"{entry_where}.type must be one of {sorted(_HOOK_TYPES)}",
                                path,
                            )
                        )
                        continue
                    required = {
                        "command": ("command",),
                        "http": ("url",),
                        "prompt": ("prompt",),
                        "agent": ("prompt",),
                        "mcp_tool": ("server", "tool"),
                    }[hook_type]
                    missing = [
                        field
                        for field in required
                        if not (
                            isinstance(entry.get(field), str)
                            and entry[field].strip()
                        )
                    ]
                    if missing:
                        joined = " and ".join(repr(field) for field in missing)
                        out.append(
                            self._finding(
                                f"claude.hooks.{hook_type}-required",
                                "error",
                                f"{entry_where} requires non-empty {joined} field(s)",
                                path,
                            )
                        )
        return out

    def validate_settings(self, path: str, text: str) -> List[Finding]:
        try:
            data = loads_strict(text)
        except DuplicateKeyError as exc:
            return [
                self._finding(
                    "claude.settings.json-invalid",
                    "error",
                    f"settings file is not valid JSON: {exc}",
                    path,
                    line=1,
                )
            ]
        except json.JSONDecodeError as exc:
            return [
                self._finding(
                    "claude.settings.json-invalid",
                    "error",
                    f"settings file is not valid JSON: {exc}",
                    path,
                    line=exc.lineno,
                )
            ]
        if not isinstance(data, dict):
            return [
                self._finding(
                    "claude.settings.root-type",
                    "error",
                    f"settings root must be an object, got {type(data).__name__}",
                    path,
                    line=1,
                )
            ]
        hooks = data.get("hooks")
        if hooks is None:
            return []
        if not isinstance(hooks, dict):
            return [
                self._finding(
                    "claude.settings.hooks.type",
                    "error",
                    f"'hooks' must be an event mapping, got {type(hooks).__name__}",
                    path,
                )
            ]
        return sort_findings(self._validate_hooks(path, hooks, "hooks"))
