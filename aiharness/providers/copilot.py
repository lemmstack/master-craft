"""GitHub Copilot custom instructions and prompt files.

Three distinct file types share the ``.github`` tree and are validated
separately because they have different contracts:

- ``.github/copilot-instructions.md`` — repository-wide instructions,
  plain Markdown with no frontmatter contract;
- ``.github/instructions/*.instructions.md`` — path-scoped instructions
  whose ``applyTo`` glob decides where they apply. An instructions file
  with no ``applyTo`` silently applies nowhere in some clients and
  everywhere in others, which is exactly the ambiguity a linter should
  surface;
- ``.github/prompts/*.prompt.md`` — reusable prompts with an execution
  ``mode`` and optional tool and model selection.
"""
from __future__ import annotations

from pathlib import PurePosixPath
from typing import List, Optional

from aiharness.findings import Finding, sort_findings
from aiharness.frontmatter import (
    frontmatter_key_lines,
    parse_frontmatter,
    split_frontmatter,
)

STANDARD = "github-copilot@2026-07-25"

_INSTRUCTION_FIELDS = frozenset({"applyTo", "description"})
_PROMPT_FIELDS = frozenset(
    {"mode", "model", "tools", "description", "agent", "argument-hint"}
)
_PROMPT_MODES = frozenset({"ask", "edit", "agent"})


class CopilotAdapter:
    provider = "github-copilot"
    standard = STANDARD

    def detect(self, path: str, text: str) -> Optional[str]:
        posix = PurePosixPath(path.replace("\\", "/"))
        parts = [part.lower() for part in posix.parts]
        name = posix.name.lower()
        if name == "copilot-instructions.md" and ".github" in parts[:-1]:
            return "repository-instructions"
        if name.endswith(".instructions.md"):
            return "instructions"
        if name.endswith(".prompt.md"):
            return "prompt"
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

    def _unknown_fields(self, data, allowed, key_lines, path) -> List[Finding]:
        return [
            self._finding(
                "copilot.frontmatter.unknown-field",
                "warning",
                f"field {field!r} is not defined for this Copilot file type",
                path,
                line=key_lines.get(field),
                remediation=f"Use one of {sorted(allowed)}",
                confidence=0.9,
            )
            for field in sorted(set(data) - allowed)
        ]

    def validate(self, path: str, text: str, kind: str) -> List[Finding]:
        if kind not in ("repository-instructions", "instructions", "prompt"):
            raise ValueError(f"unsupported Copilot kind {kind!r}")
        fm_text, body = split_frontmatter(text)

        if not body.strip():
            return [
                self._finding(
                    "copilot.content.empty",
                    "error",
                    "file has no content below its frontmatter",
                    path,
                    line=1,
                    remediation="Write the instruction or prompt body",
                )
            ]

        if fm_text is None:
            if kind == "repository-instructions":
                # Repository-wide instructions are plain Markdown.
                return []
            if kind == "instructions":
                return [
                    self._finding(
                        "copilot.instructions.apply-to-missing",
                        "warning",
                        "a path-scoped instructions file has no frontmatter, so "
                        "it declares no applyTo glob and its scope is client-defined",
                        path,
                        line=1,
                        remediation="Add frontmatter with applyTo, e.g. applyTo: '**/*.py'",
                        confidence=0.8,
                    )
                ]
            return []

        key_lines = frontmatter_key_lines(fm_text)
        try:
            data = parse_frontmatter(fm_text)
        except ValueError as exc:
            return [
                self._finding(
                    "copilot.frontmatter.unparseable",
                    "error",
                    f"frontmatter does not parse as YAML: {exc}",
                    path,
                    line=2,
                    remediation="Fix the YAML frontmatter",
                )
            ]

        out: List[Finding] = []
        if kind == "prompt":
            out.extend(
                self._unknown_fields(data, _PROMPT_FIELDS, key_lines, path)
            )
            mode = data.get("mode")
            if mode is not None and (
                not isinstance(mode, str) or mode not in _PROMPT_MODES
            ):
                out.append(
                    self._finding(
                        "copilot.prompt.mode-invalid",
                        "error",
                        f"mode {mode!r} is not one of {sorted(_PROMPT_MODES)}",
                        path,
                        line=key_lines.get("mode"),
                    )
                )
            tools = data.get("tools")
            if tools is not None and (
                not isinstance(tools, list)
                or not all(isinstance(item, str) for item in tools)
            ):
                out.append(
                    self._finding(
                        "copilot.prompt.tools-type",
                        "error",
                        "'tools' must be a list of tool-name strings",
                        path,
                        line=key_lines.get("tools"),
                    )
                )
            return sort_findings(out)

        if kind == "instructions":
            out.extend(
                self._unknown_fields(data, _INSTRUCTION_FIELDS, key_lines, path)
            )
            apply_to = data.get("applyTo")
            if apply_to is None:
                out.append(
                    self._finding(
                        "copilot.instructions.apply-to-missing",
                        "warning",
                        "no applyTo glob is declared, so the file's scope depends "
                        "on the client rather than on the repository",
                        path,
                        line=1,
                        remediation="Declare applyTo, e.g. applyTo: '**/*.py'",
                        confidence=0.8,
                    )
                )
            elif not (
                isinstance(apply_to, str)
                or (
                    isinstance(apply_to, list)
                    and all(isinstance(item, str) for item in apply_to)
                )
            ):
                out.append(
                    self._finding(
                        "copilot.instructions.apply-to-type",
                        "error",
                        "'applyTo' must be a glob string or a list of glob strings",
                        path,
                        line=key_lines.get("applyTo"),
                    )
                )
            return sort_findings(out)

        # Repository-wide instructions define no frontmatter vocabulary.
        return sort_findings(out)
