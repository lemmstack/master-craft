"""Provider adapters: authoritative, versioned format validation.

Each adapter owns one host platform's resource formats. An adapter
declares the standard it validates against (e.g. ``claude-code@2026-07``),
detects which of its resource kinds a path/content pair is, and returns
structured findings with source spans.

Resources no adapter claims fall back to the generic heuristic analysis
and are labeled ``provider: generic`` — explicitly, never silently.
"""
from __future__ import annotations

from typing import Optional, Tuple

from aiharness.providers.claude_code import ClaudeCodeAdapter

_ADAPTERS = [ClaudeCodeAdapter()]


def get_adapter(path: str, text: str) -> Optional[Tuple[object, str]]:
    """Return (adapter, kind) for the first adapter claiming this
    resource, or None for generic handling."""
    for adapter in _ADAPTERS:
        kind = adapter.detect(path, text)
        if kind is not None:
            return adapter, kind
    return None
