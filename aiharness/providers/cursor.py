"""Cursor project rules adapter (``.cursor/rules/**/*.mdc``).

A Cursor rule activates in one of four ways, determined entirely by its
frontmatter:

- ``alwaysApply: true`` — always in context;
- ``globs`` — attached automatically when a matching file is in context;
- ``description`` — offered to the agent, which decides whether to fetch
  it;
- none of the above — manual, referenced by ``@name`` only.

That makes the highest-value check on this format a reachability one: a
rule with no ``alwaysApply``, no ``globs``, and no ``description`` can
never be selected automatically and is easy to write by accident when
editing frontmatter. It is inert, and nothing else in a repository will
tell you.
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

STANDARD = "cursor-rules@2026-07-25"

_RULE_FIELDS = frozenset({"description", "globs", "alwaysApply"})


def _under(parts: List[str], directory: str) -> bool:
    lowered = [part.lower() for part in parts]
    try:
        index = len(lowered) - 1 - lowered[::-1].index(".cursor")
    except ValueError:
        return False
    return directory in lowered[index + 1 : -1]


class CursorAdapter:
    provider = "cursor"
    standard = STANDARD

    def detect(self, path: str, text: str) -> Optional[str]:
        posix = PurePosixPath(path.replace("\\", "/"))
        parts = list(posix.parts)
        name = posix.name.lower()
        if name.endswith(".mdc") and _under(parts, "rules"):
            return "rule"
        # A .mdc file is a Cursor rule wherever it lives; the extension is
        # specific to this format.
        if name.endswith(".mdc"):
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
        if kind != "rule":
            raise ValueError(f"unsupported Cursor kind {kind!r}")
        fm_text, body = split_frontmatter(text)
        if fm_text is None:
            return [
                self._finding(
                    "cursor.frontmatter.missing",
                    "error",
                    "a .mdc rule must begin with a frontmatter block declaring "
                    "how it activates",
                    path,
                    line=1,
                    remediation="Add frontmatter with alwaysApply, globs, or description",
                )
            ]
        key_lines = frontmatter_key_lines(fm_text)
        try:
            data = parse_frontmatter(fm_text)
        except ValueError as exc:
            return [
                self._finding(
                    "cursor.frontmatter.unparseable",
                    "error",
                    f"frontmatter does not parse as YAML: {exc}",
                    path,
                    line=2,
                    remediation="Fix the YAML frontmatter",
                )
            ]

        out: List[Finding] = []
        for field in sorted(set(data) - _RULE_FIELDS):
            out.append(
                self._finding(
                    "cursor.frontmatter.unknown-field",
                    "warning",
                    f"field {field!r} is not defined for Cursor rules",
                    path,
                    line=key_lines.get(field),
                    remediation=f"Use one of {sorted(_RULE_FIELDS)}",
                    confidence=0.9,
                )
            )

        description = data.get("description")
        if description is not None and not isinstance(description, str):
            out.append(
                self._finding(
                    "cursor.frontmatter.description-type",
                    "error",
                    "'description' must be a string",
                    path,
                    line=key_lines.get("description"),
                )
            )

        globs = data.get("globs")
        globs_declared = False
        if globs is not None:
            if isinstance(globs, str):
                globs_declared = bool(globs.strip())
            elif isinstance(globs, list) and all(
                isinstance(item, str) for item in globs
            ):
                globs_declared = bool(globs)
            else:
                out.append(
                    self._finding(
                        "cursor.frontmatter.globs-type",
                        "error",
                        "'globs' must be a glob string or a list of glob strings",
                        path,
                        line=key_lines.get("globs"),
                    )
                )

        always = data.get("alwaysApply")
        if always is not None and not isinstance(always, bool):
            out.append(
                self._finding(
                    "cursor.frontmatter.always-apply-type",
                    "error",
                    "'alwaysApply' must be a boolean",
                    path,
                    line=key_lines.get("alwaysApply"),
                )
            )

        has_description = isinstance(description, str) and bool(description.strip())
        if not (always is True or globs_declared or has_description):
            out.append(
                self._finding(
                    "cursor.rule.never-activates",
                    "error",
                    "rule declares no activation path: alwaysApply is not true, "
                    "no globs attach it, and no description lets the agent "
                    "request it, so it can only ever be referenced by hand",
                    path,
                    line=1,
                    remediation=(
                        "Set alwaysApply: true, declare globs, or write a "
                        "description so the agent can select it"
                    ),
                )
            )
        elif globs_declared and not has_description and always is not True:
            out.append(
                self._finding(
                    "cursor.rule.description-recommended",
                    "warning",
                    "auto-attached rule has no description; the agent cannot "
                    "request it when no matching file is in context",
                    path,
                    line=1,
                    remediation="Add a one-line description of when the rule applies",
                    confidence=0.6,
                )
            )
        return sort_findings(out)
