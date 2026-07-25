"""Open Agent Skills specification adapter.

This adapter validates provider-neutral ``SKILL.md`` files against the open
Agent Skills specification used by ChatGPT, Codex, and other compatible
clients.  Claude-specific extensions are handled by the Claude Code adapter
only when the path is inside a ``.claude`` skill location.
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import List, Optional

from aiharness.findings import Finding, sort_findings
from aiharness.frontmatter import (
    frontmatter_key_lines,
    parse_frontmatter,
    split_frontmatter,
)

STANDARD = "agentskills.io/specification@2026-07-25"
_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_FIELDS = frozenset(
    {
        "name",
        "description",
        "license",
        "compatibility",
        "metadata",
        "allowed-tools",
    }
)


class AgentSkillsAdapter:
    provider = "agent-skills"
    standard = STANDARD

    def detect(self, path: str, text: str) -> Optional[str]:
        parts = [
            part.lower()
            for part in PurePosixPath(path.replace("\\", "/")).parts
        ]
        if parts and parts[-1] == "skill.md":
            return "skill"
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
        if kind != "skill":
            raise ValueError(f"unsupported Agent Skills kind {kind!r}")
        fm_text, _ = split_frontmatter(text)
        if fm_text is None:
            return [
                self._finding(
                    "agent-skills.frontmatter.missing",
                    "error",
                    "SKILL.md must begin with YAML frontmatter",
                    path,
                    line=1,
                    remediation="Add a frontmatter block containing name and description",
                )
            ]
        key_lines = frontmatter_key_lines(fm_text)
        try:
            data = parse_frontmatter(fm_text)
        except ValueError as exc:
            return [
                self._finding(
                    "agent-skills.frontmatter.unparseable",
                    "error",
                    f"frontmatter does not parse as YAML: {exc}",
                    path,
                    line=2,
                    remediation="Fix the YAML frontmatter",
                )
            ]

        out: List[Finding] = []
        for field in ("name", "description"):
            value = data.get(field)
            if not isinstance(value, str) or not value.strip():
                out.append(
                    self._finding(
                        f"agent-skills.frontmatter.{field}-required",
                        "error",
                        f"'{field}' must be a non-empty string",
                        path,
                        line=key_lines.get(field, 2),
                    )
                )
        for field in sorted(set(data) - _FIELDS):
            out.append(
                self._finding(
                    "agent-skills.frontmatter.unknown-field",
                    "warning",
                    f"field {field!r} is not defined by the pinned Agent Skills specification",
                    path,
                    line=key_lines.get(field),
                    remediation=f"Use one of {sorted(_FIELDS)} or verify a newer specification",
                    confidence=0.9,
                )
            )

        name = data.get("name")
        if isinstance(name, str) and name:
            if len(name) > 64:
                out.append(
                    self._finding(
                        "agent-skills.frontmatter.name-length",
                        "error",
                        f"name is {len(name)} characters (maximum 64)",
                        path,
                        line=key_lines.get("name"),
                    )
                )
            if not _NAME_RE.fullmatch(name):
                out.append(
                    self._finding(
                        "agent-skills.frontmatter.name-format",
                        "error",
                        "name must contain lowercase letters, digits, and single hyphens only",
                        path,
                        line=key_lines.get("name"),
                    )
                )
            parent = PurePosixPath(path.replace("\\", "/")).parent.name
            if parent and parent != name:
                out.append(
                    self._finding(
                        "agent-skills.location.dir-name-mismatch",
                        "error",
                        f"skill directory {parent!r} does not match name {name!r}",
                        path,
                        line=key_lines.get("name"),
                        remediation=f"Rename the directory to {name!r} or update name",
                    )
                )

        description = data.get("description")
        if isinstance(description, str) and len(description) > 1024:
            out.append(
                self._finding(
                    "agent-skills.frontmatter.description-length",
                    "error",
                    f"description is {len(description)} characters (maximum 1024)",
                    path,
                    line=key_lines.get("description"),
                )
            )
        compatibility = data.get("compatibility")
        if compatibility is not None and not isinstance(compatibility, str):
            out.append(
                self._finding(
                    "agent-skills.frontmatter.compatibility-type",
                    "error",
                    "'compatibility' must be a string",
                    path,
                    line=key_lines.get("compatibility"),
                )
            )
        elif isinstance(compatibility, str) and not 1 <= len(compatibility) <= 500:
            out.append(
                self._finding(
                    "agent-skills.frontmatter.compatibility-length",
                    "error",
                    f"compatibility is {len(compatibility)} characters (expected 1-500)",
                    path,
                    line=key_lines.get("compatibility"),
                )
            )
        license_value = data.get("license")
        if license_value is not None and not isinstance(license_value, str):
            out.append(
                self._finding(
                    "agent-skills.frontmatter.license-type",
                    "error",
                    "'license' must be a string",
                    path,
                    line=key_lines.get("license"),
                )
            )
        metadata = data.get("metadata")
        if metadata is not None and not isinstance(metadata, dict):
            out.append(
                self._finding(
                    "agent-skills.frontmatter.metadata-type",
                    "error",
                    "'metadata' must be a key-value mapping",
                    path,
                    line=key_lines.get("metadata"),
                )
            )
        elif isinstance(metadata, dict) and not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in metadata.items()
        ):
            out.append(
                self._finding(
                    "agent-skills.frontmatter.metadata-values",
                    "error",
                    "'metadata' keys and values must be strings",
                    path,
                    line=key_lines.get("metadata"),
                )
            )
        allowed_tools = data.get("allowed-tools")
        if allowed_tools is not None and not isinstance(allowed_tools, str):
            out.append(
                self._finding(
                    "agent-skills.frontmatter.allowed-tools-type",
                    "error",
                    "'allowed-tools' must be a space-separated string",
                    path,
                    line=key_lines.get("allowed-tools"),
                )
            )
        return sort_findings(out)
