"""Shared Markdown region parsing for analyzers."""
from __future__ import annotations

import re
from dataclasses import dataclass

_FENCE_RE = re.compile(r"^(```|~~~).*?^\1[ \t]*$", re.MULTILINE | re.DOTALL)
_INLINE_RE = re.compile(r"`[^`\n]*`")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
_EXAMPLE_HEADING_RE = re.compile(
    r"^(#{1,6})\s+.*\b(example|examples|template|templates|sample|samples)\b.*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProseRegion:
    text: str
    start_line: int
    end_line: int


def _strip_example_sections(text: str) -> str:
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    ignored_level: int | None = None
    for line in lines:
        heading = _HEADING_RE.match(line.rstrip("\r\n"))
        if heading:
            level = len(heading.group(1))
            if ignored_level is not None and level <= ignored_level:
                ignored_level = None
            if _EXAMPLE_HEADING_RE.match(line.rstrip("\r\n")):
                ignored_level = level
                out.append("\n" if line.endswith("\n") else "")
                continue
        if ignored_level is not None:
            out.append("\n" if line.endswith("\n") else "")
        else:
            out.append(line)
    return "".join(out)


def operative_prose(
    text: str,
    *,
    strip_examples: bool = True,
    strip_quotes: bool = True,
    strip_inline_code: bool = True,
) -> str:
    """Return prose outside fenced/example regions.

    Most semantic analyzers strip inline code. Declaration analyzers may retain
    inline code because backticks are the conventional way to name a script.
    """
    prose = _FENCE_RE.sub(lambda match: "\n" * match.group(0).count("\n"), text)
    if strip_inline_code:
        prose = _INLINE_RE.sub("", prose)
    prose = _COMMENT_RE.sub(
        lambda match: "\n" * match.group(0).count("\n"), prose
    )
    if strip_examples:
        prose = _strip_example_sections(prose)
    if strip_quotes:
        prose = "\n".join(
            "" if line.lstrip().startswith(">") else line
            for line in prose.splitlines()
        )
    return prose


def instruction_lines(text: str) -> list[str]:
    lines: list[str] = []
    for line in operative_prose(text).splitlines():
        line = re.sub(r"^\s*(?:[-*+] |\d+[.)] )", "", line).strip()
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def contains_script_reference(text: str) -> bool:
    return bool(
        re.search(
            r"(?:^|[\s(])(?:\./|scripts/|hooks/|bin/)?[\w./-]+\.(?:sh|bash|py)(?:$|[\s)])",
            operative_prose(text, strip_inline_code=False),
            re.MULTILINE,
        )
    )
