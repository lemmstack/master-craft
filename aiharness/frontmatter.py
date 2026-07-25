"""Minimal, deterministic YAML-subset frontmatter parser.

Supports the subset of YAML actually used by agent/skill frontmatter:
``key: value`` scalars, single/double quoted strings, inline lists
(``[a, b]``), block lists (``- item``), booleans, and integers.
Anything outside that subset raises ``ValueError`` so callers can
surface a frontmatter finding instead of guessing.
"""
from __future__ import annotations

from typing import Optional, Tuple

FENCE = "---"


def split_frontmatter(text: str) -> Tuple[Optional[str], str]:
    """Split a document into (frontmatter, body).

    Returns (None, text) when no valid frontmatter fence pair opens the
    document. The frontmatter fence must be the very first line.
    """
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
    """Map each top-level frontmatter key to its 1-based line number in
    the *file* (accounting for the opening ``---`` fence on line 1)."""
    lines = {}
    for idx, line in enumerate(fm_text.splitlines(), start=2):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "- ")):
            continue
        if ":" in stripped:
            key = stripped.partition(":")[0].strip()
            if key and " " not in key and key not in lines:
                lines[key] = idx
    return lines


def parse_frontmatter(text: str) -> dict:
    """Parse a frontmatter block into a dict. Raises ValueError on lines
    outside the supported subset."""
    data: dict = {}
    pending_key: Optional[str] = None
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- "):
            if pending_key is None:
                raise ValueError(f"line {lineno}: list item without a key")
            if not isinstance(data[pending_key], list):
                data[pending_key] = []
            data[pending_key].append(_parse_scalar(stripped[2:]))
            continue
        if ":" not in stripped:
            raise ValueError(f"line {lineno}: expected 'key: value' mapping")
        key, _, value = stripped.partition(":")
        key = key.strip()
        value = value.strip()
        if not key or " " in key:
            raise ValueError(f"line {lineno}: invalid key {key!r}")
        if value == "":
            # Either an empty scalar or the opener of a block list.
            data[key] = ""
            pending_key = key
            continue
        pending_key = None
        if value.startswith("[") and value.endswith("]"):
            data[key] = _parse_inline_list(value)
        else:
            data[key] = _parse_scalar(value)
    return data
