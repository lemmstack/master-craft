"""Minimal deterministic YAML-subset frontmatter parser.

Supported constructs cover the frontmatter used by first-party Claude Code
resources: top-level scalars, quoted strings, inline/block lists, booleans,
integers, and literal/folded block scalars (``|``/``>`` with chomping flags).
Nested mappings are rejected explicitly instead of being silently flattened
into bogus top-level fields.
"""
from __future__ import annotations

from typing import Optional, Tuple

FENCE = "---"


def split_frontmatter(text: str) -> Tuple[Optional[str], str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != FENCE:
        return None, text
    for idx in range(1, len(lines)):
        if lines[idx].rstrip("\r\n") == FENCE:
            fm = "".join(lines[1:idx]).rstrip("\n")
            body = "".join(lines[idx + 1 :])
            return fm, body
    return None, text


def _parse_scalar(raw: str):
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        return raw[1:-1]
    if raw == "true":
        return True
    if raw == "false":
        return False
    if raw.lstrip("-").isdigit() and raw not in ("", "-"):
        return int(raw)
    return raw


def _parse_inline_list(raw: str):
    inner = raw.strip()[1:-1].strip()
    if not inner:
        return []
    return [_parse_scalar(part) for part in inner.split(",")]


def frontmatter_key_lines(fm_text: str) -> dict:
    lines = {}
    for idx, line in enumerate(fm_text.splitlines(), start=2):
        if not line.strip() or line.lstrip().startswith(("#", "- ")):
            continue
        if line[:1].isspace():
            continue
        if ":" in line:
            key = line.partition(":")[0].strip()
            if key and " " not in key and key not in lines:
                lines[key] = idx
    return lines


def _collect_block_scalar(lines: list[str], start: int, parent_indent: int, style: str):
    block: list[str] = []
    idx = start
    content_indent: Optional[int] = None
    while idx < len(lines):
        raw = lines[idx]
        stripped = raw.strip()
        indent = len(raw) - len(raw.lstrip(" "))
        if stripped and indent <= parent_indent:
            break
        if stripped and content_indent is None:
            content_indent = indent
        if not stripped:
            block.append("")
        else:
            cut = content_indent if content_indent is not None else parent_indent + 1
            block.append(raw[cut:])
        idx += 1
    if style.startswith(">"):
        # Preserve paragraph breaks but fold ordinary line breaks to spaces.
        paragraphs: list[str] = []
        current: list[str] = []
        for item in block:
            if item == "":
                if current:
                    paragraphs.append(" ".join(current))
                    current = []
                paragraphs.append("")
            else:
                current.append(item)
        if current:
            paragraphs.append(" ".join(current))
        value = "\n".join(paragraphs)
    else:
        value = "\n".join(block)
    if style.endswith("-"):
        value = value.rstrip("\n")
    elif not style.endswith("+"):
        value = value.rstrip("\n") + "\n"
    return value, idx


def parse_frontmatter(text: str) -> dict:
    """Parse the supported YAML subset or raise with an exact line number."""
    data: dict = {}
    lines = text.splitlines()
    pending_key: Optional[str] = None
    pending_indent = 0
    lineno = 0
    while lineno < len(lines):
        raw = lines[lineno]
        display_line = lineno + 1
        stripped = raw.strip()
        indent = len(raw) - len(raw.lstrip(" "))
        if not stripped or stripped.startswith("#"):
            lineno += 1
            continue

        if indent > 0 and stripped.startswith("- "):
            if pending_key is None:
                raise ValueError(f"line {display_line}: list item without a key")
            if not isinstance(data[pending_key], list):
                data[pending_key] = []
            data[pending_key].append(_parse_scalar(stripped[2:]))
            lineno += 1
            continue

        if indent > 0:
            if pending_key is not None and ":" in stripped:
                raise ValueError(
                    f"line {display_line}: nested mappings are not supported under '{pending_key}'"
                )
            raise ValueError(f"line {display_line}: unexpected indentation")

        if ":" not in stripped:
            raise ValueError(f"line {display_line}: expected 'key: value' mapping")
        key, _, value = stripped.partition(":")
        key = key.strip()
        value = value.strip()
        if not key or " " in key:
            raise ValueError(f"line {display_line}: invalid key {key!r}")
        if key in data:
            raise ValueError(f"line {display_line}: duplicate key {key!r}")

        if value in {"|", "|-", "|+", ">", ">-", ">+"}:
            scalar, next_index = _collect_block_scalar(lines, lineno + 1, indent, value)
            data[key] = scalar
            pending_key = None
            lineno = next_index
            continue
        if value == "":
            data[key] = ""
            pending_key = key
            pending_indent = indent
            lineno += 1
            continue

        pending_key = None
        pending_indent = 0
        if value.startswith("[") and value.endswith("]"):
            data[key] = _parse_inline_list(value)
        else:
            data[key] = _parse_scalar(value)
        lineno += 1

    return data
