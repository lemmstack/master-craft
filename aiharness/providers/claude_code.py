"""Claude Code provider adapter.

Validates Claude Code resource formats against the documented schema as
of the pinned standard version below: skills (``SKILL.md``), subagents
(``agents/*.md``), slash commands (``commands/*.md``), and the ``hooks``
section of ``.claude/settings.json``.

All findings carry the standard identifier, a stable rule id, and a
source line where one can be determined. Field sets and value ranges
here are versioned — when Claude Code's schema evolves, bump STANDARD
and adjust in one place.
"""
from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from typing import List, Optional

from aiharness.findings import Finding, sort_findings
from aiharness.frontmatter import frontmatter_key_lines, split_frontmatter

STANDARD = "claude-code@2026-07"

_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_MAX_NAME = 64
_MAX_DESCRIPTION = 1024

_SKILL_FIELDS = frozenset(
    {
        "name",
        "description",
        "license",
        "allowed-tools",
        "metadata",
        "version",
        "disable-model-invocation",
        "user-invocable",
        "argument-hint",
        "context",
        "agent",
        "model",
    }
)
_AGENT_FIELDS = frozenset({"name", "description", "tools", "model", "color"})
_COMMAND_FIELDS = frozenset(
    {"description", "argument-hint", "allowed-tools", "model", "disable-model-invocation"}
)

_KNOWN_TOOLS = frozenset(
    {
        "Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "Glob", "Grep",
        "Bash", "BashOutput", "KillShell", "WebFetch", "WebSearch", "Task",
        "Agent", "TodoWrite", "AskUserQuestion", "SlashCommand", "Skill",
        "ExitPlanMode", "*",
    }
)
_MODEL_ALIASES = frozenset({"sonnet", "opus", "haiku", "fable", "inherit"})
_AGENT_COLORS = frozenset(
    {"red", "blue", "green", "yellow", "purple", "orange", "pink", "cyan"}
)
_HOOK_EVENTS = frozenset(
    {
        "PreToolUse", "PostToolUse", "UserPromptSubmit", "Notification",
        "Stop", "SubagentStop", "SessionStart", "SessionEnd", "PreCompact",
    }
)


def _parts(path: str) -> List[str]:
    return list(PurePosixPath(path.replace("\\", "/")).parts)


class ClaudeCodeAdapter:
    provider = "claude-code"
    standard = STANDARD

    def detect(self, path: str, text: str) -> Optional[str]:
        parts = _parts(path)
        lowered = [p.lower() for p in parts]
        name = lowered[-1] if lowered else ""
        if name == "skill.md":
            return "skill"
        if name in ("settings.json", "settings.local.json") and ".claude" in lowered:
            return "settings"
        if "agents" in lowered[:-1] and name.endswith(".md"):
            return "agent"
        if "commands" in lowered[:-1] and name.endswith(".md"):
            return "command"
        return None

    # -- markdown resource kinds ------------------------------------------

    def validate(self, path: str, text: str, kind: str) -> List[Finding]:
        if kind == "settings":
            return self.validate_settings(path, text)
        fm_text, _ = split_frontmatter(text)
        if fm_text is None:
            return [
                self._finding(
                    f"claude.{kind}.frontmatter.missing",
                    "error",
                    "frontmatter block is required but missing",
                    path,
                    line=1,
                    remediation="Open the file with a '---' frontmatter block "
                    "containing at least name and description",
                )
            ]
        from aiharness.frontmatter import parse_frontmatter

        key_lines = frontmatter_key_lines(fm_text)
        try:
            data = parse_frontmatter(fm_text)
        except ValueError as exc:
            return [
                self._finding(
                    f"claude.{kind}.frontmatter.unparseable",
                    "error",
                    f"frontmatter does not parse: {exc}",
                    path,
                    line=2,
                    remediation="Fix the frontmatter to simple 'key: value' "
                    "YAML (scalars and lists)",
                )
            ]
        dispatch = {
            "skill": self._validate_skill,
            "agent": self._validate_agent,
            "command": self._validate_command,
        }
        return sort_findings(dispatch[kind](path, data, key_lines))

    def _finding(self, rule_id, severity, message, path, line=None,
                 remediation=None, confidence=1.0) -> Finding:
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
            # Authoritative schema failures cannot be suppressed inline.
            suppressible=severity != "error",
        )

    def _check_common(self, kind, path, data, key_lines, allowed, required):
        out: List[Finding] = []
        for field in sorted(required):
            if not data.get(field):
                out.append(
                    self._finding(
                        f"claude.{kind}.frontmatter.{field}-required",
                        "error",
                        f"required frontmatter field '{field}' is missing or empty",
                        path,
                        line=key_lines.get(field, 2),
                        remediation=f"Add a non-empty '{field}' field",
                    )
                )
        for field in sorted(set(data) - allowed):
            out.append(
                self._finding(
                    f"claude.{kind}.frontmatter.unknown-field",
                    "error",
                    f"unknown frontmatter field '{field}' for a Claude Code {kind}",
                    path,
                    line=key_lines.get(field),
                    remediation=f"Remove '{field}' or use one of: {sorted(allowed)}",
                )
            )
        name = data.get("name")
        if isinstance(name, str) and name:
            if not _NAME_RE.match(name):
                out.append(
                    self._finding(
                        f"claude.{kind}.frontmatter.name-format",
                        "error",
                        f"name {name!r} must be lowercase letters, digits, and hyphens",
                        path,
                        line=key_lines.get("name"),
                        remediation="Rename to match ^[a-z0-9]+(-[a-z0-9]+)*$",
                    )
                )
            if len(name) > _MAX_NAME:
                out.append(
                    self._finding(
                        f"claude.{kind}.frontmatter.name-length",
                        "error",
                        f"name is {len(name)} characters (max {_MAX_NAME})",
                        path,
                        line=key_lines.get("name"),
                    )
                )
        description = data.get("description")
        if isinstance(description, str) and len(description) > _MAX_DESCRIPTION:
            out.append(
                self._finding(
                    f"claude.{kind}.frontmatter.description-length",
                    "error",
                    f"description is {len(description)} characters (max {_MAX_DESCRIPTION})",
                    path,
                    line=key_lines.get("description"),
                )
            )
        model = data.get("model")
        if isinstance(model, str) and model:
            if model not in _MODEL_ALIASES and not model.startswith("claude-"):
                out.append(
                    self._finding(
                        f"claude.{kind}.frontmatter.model-value",
                        "warning",
                        f"model {model!r} is not a known alias "
                        f"({sorted(_MODEL_ALIASES)}) or claude-* id",
                        path,
                        line=key_lines.get("model"),
                        confidence=0.8,
                    )
                )
        return out

    def _check_tools(self, kind, field, path, data, key_lines) -> List[Finding]:
        out: List[Finding] = []
        tools = data.get(field)
        if tools is None:
            return out
        if isinstance(tools, str):
            tool_list = [t.strip() for t in tools.split(",") if t.strip()]
        elif isinstance(tools, list):
            tool_list = [t for t in tools if isinstance(t, str)]
        else:
            return [
                self._finding(
                    f"claude.{kind}.frontmatter.{field}-type",
                    "error",
                    f"'{field}' must be a list or comma-separated string, "
                    f"got {type(tools).__name__}",
                    path,
                    line=key_lines.get(field),
                )
            ]
        for tool in tool_list:
            base = tool.split("(", 1)[0]
            if base.startswith("mcp__"):
                continue
            if base not in _KNOWN_TOOLS:
                out.append(
                    self._finding(
                        f"claude.{kind}.frontmatter.unknown-tool",
                        "warning",
                        f"tool {tool!r} is not a known Claude Code tool name",
                        path,
                        line=key_lines.get(field),
                        confidence=0.7,
                        remediation=f"Check spelling against: {sorted(_KNOWN_TOOLS)}",
                    )
                )
        return out

    def _validate_skill(self, path, data, key_lines) -> List[Finding]:
        out = self._check_common(
            "skill", path, data, key_lines, _SKILL_FIELDS, {"name", "description"}
        )
        out += self._check_tools("skill", "allowed-tools", path, data, key_lines)
        parts = _parts(path)
        name = data.get("name")
        if isinstance(name, str) and name and len(parts) >= 2:
            parent = parts[-2]
            if parent != name and parent.lower() not in ("skills", ".claude"):
                out.append(
                    self._finding(
                        "claude.skill.location.dir-name-mismatch",
                        "error",
                        f"skill directory {parent!r} does not match skill name {name!r}",
                        path,
                        line=key_lines.get("name"),
                        remediation=f"Rename the directory to {name!r} or fix 'name'",
                    )
                )
        return out

    def _validate_agent(self, path, data, key_lines) -> List[Finding]:
        out = self._check_common(
            "agent", path, data, key_lines, _AGENT_FIELDS, {"name", "description"}
        )
        out += self._check_tools("agent", "tools", path, data, key_lines)
        color = data.get("color")
        if isinstance(color, str) and color and color not in _AGENT_COLORS:
            out.append(
                self._finding(
                    "claude.agent.frontmatter.color-value",
                    "warning",
                    f"color {color!r} is not a known agent color "
                    f"({sorted(_AGENT_COLORS)})",
                    path,
                    line=key_lines.get("color"),
                    confidence=0.8,
                )
            )
        name = data.get("name")
        stem = _parts(path)[-1].rsplit(".", 1)[0]
        if isinstance(name, str) and name and stem != name:
            out.append(
                self._finding(
                    "claude.agent.location.file-name-mismatch",
                    "warning",
                    f"agent file {stem!r}.md does not match agent name {name!r}",
                    path,
                    line=key_lines.get("name"),
                    confidence=0.9,
                    remediation=f"Rename the file to {name}.md or fix 'name'",
                )
            )
        return out

    def _validate_command(self, path, data, key_lines) -> List[Finding]:
        out = self._check_common(
            "command", path, data, key_lines, _COMMAND_FIELDS, set()
        )
        out += self._check_tools("command", "allowed-tools", path, data, key_lines)
        if not data.get("description"):
            out.append(
                self._finding(
                    "claude.command.frontmatter.description-recommended",
                    "warning",
                    "commands should declare a 'description' for /help listings",
                    path,
                    line=2,
                    confidence=0.9,
                )
            )
        return out

    # -- settings.json hooks ----------------------------------------------

    def validate_settings(self, path: str, text: str) -> List[Finding]:
        out: List[Finding] = []
        try:
            data = json.loads(text)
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
        hooks = data.get("hooks")
        if hooks is None:
            return out
        if not isinstance(hooks, dict):
            return [
                self._finding(
                    "claude.settings.hooks.type",
                    "error",
                    f"'hooks' must be an object of event -> matcher list, "
                    f"got {type(hooks).__name__}",
                    path,
                )
            ]
        for event in sorted(hooks):
            if event not in _HOOK_EVENTS:
                out.append(
                    self._finding(
                        "claude.settings.hooks.unknown-event",
                        "error",
                        f"unknown hook event {event!r}",
                        path,
                        remediation=f"Use one of: {sorted(_HOOK_EVENTS)}",
                    )
                )
                continue
            matchers = hooks[event]
            if not isinstance(matchers, list):
                out.append(
                    self._finding(
                        "claude.settings.hooks.event-type",
                        "error",
                        f"hooks[{event!r}] must be a list of matcher objects",
                        path,
                    )
                )
                continue
            for i, matcher in enumerate(matchers):
                entries = (
                    matcher.get("hooks") if isinstance(matcher, dict) else None
                )
                if not isinstance(entries, list):
                    out.append(
                        self._finding(
                            "claude.settings.hooks.matcher-shape",
                            "error",
                            f"hooks[{event!r}][{i}] must contain a 'hooks' list",
                            path,
                        )
                    )
                    continue
                for j, entry in enumerate(entries):
                    where = f"hooks[{event!r}][{i}].hooks[{j}]"
                    if not isinstance(entry, dict) or entry.get("type") != "command":
                        out.append(
                            self._finding(
                                "claude.settings.hooks.entry-type",
                                "error",
                                f"{where} must be an object with type 'command'",
                                path,
                            )
                        )
                        continue
                    command = entry.get("command")
                    if not isinstance(command, str) or not command.strip():
                        out.append(
                            self._finding(
                                "claude.settings.hooks.command-required",
                                "error",
                                f"{where} is missing a non-empty 'command'",
                                path,
                            )
                        )
        return sort_findings(out)
