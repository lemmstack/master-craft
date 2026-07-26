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
_EXAMPLE_LABEL_RE = re.compile(
    r"^\s*(?:example|example only|sample|template)\s*:?\s*$",
    re.IGNORECASE,
)
_FENCE_LINE_RE = re.compile(r"^\s*(```|~~~)")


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


def declaration_text(text: str) -> str:
    """Return regions that can declare executable resources.

    Unlike semantic prose analysis, declaration analysis retains fenced
    workflow commands because skills commonly invoke scripts from fenced bash
    blocks.  Explicit example/template sections and example-labelled fenced
    blocks remain excluded.
    """
    text = _strip_example_sections(text)
    text = _COMMENT_RE.sub(
        lambda match: "\n" * match.group(0).count("\n"), text
    )
    out: list[str] = []
    fence_marker: str | None = None
    skip_fence = False
    previous_content = ""
    for line in text.splitlines(keepends=True):
        fence = _FENCE_LINE_RE.match(line)
        if fence:
            marker = fence.group(1)
            if fence_marker is None:
                fence_marker = marker
                skip_fence = bool(_EXAMPLE_LABEL_RE.fullmatch(previous_content))
            elif marker == fence_marker:
                fence_marker = None
                skip_fence = False
            out.append("\n" if line.endswith(("\n", "\r")) else "")
            continue
        if fence_marker is not None:
            out.append(
                ("\n" if line.endswith(("\n", "\r")) else "")
                if skip_fence
                else line
            )
            continue
        if line.lstrip().startswith(">"):
            out.append("\n" if line.endswith(("\n", "\r")) else "")
            continue
        out.append(line)
        if line.strip():
            previous_content = line.strip()
    return "".join(out)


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
