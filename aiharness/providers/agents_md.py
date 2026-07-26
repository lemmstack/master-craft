"""AGENTS.md adapter — the open, cross-vendor instruction file.

AGENTS.md is a deliberately minimal convention: a Markdown file at the
repository root (and optionally in subdirectories, where the nearest file
wins) that tells a coding agent how to work in this project. It is read
by a wide range of tools rather than owned by one vendor, which is
exactly why it deserves a first-class adapter here instead of falling
through to generic prose lint.

The specification's minimalism is a constraint on this adapter, not a
gap in it. There is no required frontmatter, no required section, and no
field vocabulary — so inventing one would manufacture false positives on
files that are perfectly correct. What this adapter validates is what the
format actually asserts: the file has content, is readable as
instructions, and does not carry structure the format does not define.

``CLAUDE.md``, ``GEMINI.md``, and their siblings are the same shape: a
plain-Markdown instruction file for a specific tool. They are validated
against the same conventions and reported under their own kind so a
report says which convention was applied.
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import List, Optional

from aiharness.findings import Finding, sort_findings
from aiharness.frontmatter import split_frontmatter

STANDARD = "agents.md@2026-07-25"

# Recognized plain-Markdown instruction files, mapped to the kind that is
# reported. Vendor-specific names are included because the format is the
# same; only the consumer differs.
_INSTRUCTION_FILES = {
    "agents.md": "instructions",
    "agents.override.md": "instructions",
    "claude.md": "instructions",
    "gemini.md": "instructions",
    "conventions.md": "instructions",
    ".windsurfrules": "instructions",
    ".cursorrules": "instructions",
}

_HEADING_RE = re.compile(r"(?m)^#{1,6}\s+\S")
_IMPERATIVE_RE = re.compile(
    r"(?im)^\s*(?:[-*+]\s+|\d+[.)]\s+)?"
    r"(?:always|never|use|run|do not|don't|prefer|avoid|ensure|must|should|"
    r"write|keep|add|check|follow|treat|call|build|test|format|lint)\b"
)


class AgentsMdAdapter:
    provider = "agents-md"
    standard = STANDARD

    def detect(self, path: str, text: str) -> Optional[str]:
        name = PurePosixPath(path.replace("\\", "/")).name.lower()
        return _INSTRUCTION_FILES.get(name)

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
        if kind != "instructions":
            raise ValueError(f"unsupported AGENTS.md kind {kind!r}")
        out: List[Finding] = []
        fm_text, body = split_frontmatter(text)

        if not body.strip():
            return [
                self._finding(
                    "agents-md.content.empty",
                    "error",
                    "instruction file has no content; an agent reading it "
                    "receives nothing",
                    path,
                    line=1,
                    remediation="Describe how to build, test, and contribute to this project",
                )
            ]

        if fm_text is not None:
            out.append(
                self._finding(
                    "agents-md.frontmatter.unexpected",
                    "warning",
                    "AGENTS.md is plain Markdown; YAML frontmatter is not part "
                    "of the convention and may be rendered as content",
                    path,
                    line=1,
                    remediation="Move the metadata into the document body, or into a format that defines it",
                    confidence=0.8,
                )
            )

        if not _HEADING_RE.search(body):
            out.append(
                self._finding(
                    "agents-md.structure.no-heading",
                    "warning",
                    "instruction file has no headings; agents and humans both "
                    "navigate these files by section",
                    path,
                    line=1,
                    remediation="Add sections such as Setup, Build, Test, and Conventions",
                    confidence=0.7,
                )
            )

        if not _IMPERATIVE_RE.search(body):
            out.append(
                self._finding(
                    "agents-md.content.no-instructions",
                    "warning",
                    "no imperative guidance was found; the file reads as "
                    "description rather than instruction",
                    path,
                    line=1,
                    remediation="State what an agent should do: commands to run, conventions to follow",
                    confidence=0.6,
                )
            )
        return sort_findings(out)
