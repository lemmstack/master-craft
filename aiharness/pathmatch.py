"""Path comparison for assertions that name a file.

A trace records whatever path the runner happened to produce — absolute,
``./``-prefixed, or backslash-separated — while an assertion names the
repository-relative path a reviewer would write. Substring matching
bridges that gap and is what most harnesses reach for, but it also makes
``report.md`` match ``report.md.bak``, ``old-report.md``, and
``report.md.orig``: the assertion passes on files the change never wrote.

Comparing normalized path *components* bridges the same gap without the
false positives. ``docs/report.md`` matches ``/tmp/run/docs/report.md``
because the trailing components line up, and does not match
``docs/report.md.bak`` because ``report.md.bak`` is a different component.
"""
from __future__ import annotations

from typing import List, Sequence


def normalize_path(path: str) -> List[str]:
    """Split a recorded path into comparable components.

    Backslashes become separators so a Windows-recorded trace compares
    against a POSIX-written assertion; ``.`` segments and empty segments
    are dropped; ``..`` is kept because removing it would let
    ``a/../b.md`` match an assertion about ``a``.
    """
    if not isinstance(path, str):
        raise TypeError(f"path must be a string, got {type(path).__name__}")
    parts: List[str] = []
    for part in path.replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        parts.append(part)
    return parts


def path_matches(actual: str, expected: str) -> bool:
    """Whether ``actual`` denotes the file ``expected`` names.

    True when the two normalize identically, or when ``expected`` is a
    trailing sub-path of ``actual`` — the case where a runner recorded an
    absolute path for a file the suite names relative to the repository.
    """
    actual_parts = normalize_path(actual)
    expected_parts = normalize_path(expected)
    if not expected_parts or len(expected_parts) > len(actual_parts):
        return False
    return actual_parts[-len(expected_parts):] == expected_parts


def first_match(actual_paths: Sequence[str], expected: str) -> str:
    """The first recorded path denoting ``expected``, or an empty string."""
    for candidate in actual_paths:
        if path_matches(candidate, expected):
            return candidate
    return ""
