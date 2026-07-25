"""Resource loading and type detection.

A resource is one of four types: agent, skill, prompt, or reference.
Detection uses the file path and content only, so it is deterministic.
An explicit type override always wins.
"""
from __future__ import annotations

import enum
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Optional

from aiharness.frontmatter import parse_frontmatter, split_frontmatter

_HEADING_RE = re.compile(r"^#{1,6}\s+\S", re.MULTILINE)


class ResourceType(str, enum.Enum):
    AGENT = "agent"
    SKILL = "skill"
    PROMPT = "prompt"
    REFERENCE = "reference"


@dataclass
class Resource:
    path: str
    raw: str
    type: ResourceType
    frontmatter: dict = field(default_factory=dict)
    body: str = ""
    frontmatter_error: Optional[str] = None
    # Directory containing the resource when loaded from disk; enables
    # relative-link existence checks. None for in-memory text (analysis
    # then stays a pure function of the text).
    base_dir: Optional[str] = None


def _path_parts(path: str) -> list[str]:
    return [p.lower() for p in PurePosixPath(path.replace("\\", "/")).parts]


def detect_type(path: str, text: str) -> ResourceType:
    """Detect the resource type from path hints and content shape."""
    parts = _path_parts(path)
    name = parts[-1] if parts else ""
    dirs = parts[:-1]
    fm_text, body = split_frontmatter(text)

    if name in ("skill.md", "skill.yaml") or any(d in ("skills", "skill") for d in dirs):
        return ResourceType.SKILL
    if any(d in ("agents", "agent", "subagents") for d in dirs):
        return ResourceType.AGENT
    if any(d in ("prompts", "prompt") for d in dirs):
        return ResourceType.PROMPT
    if any(d in ("references", "reference", "docs", "doc") for d in dirs):
        return ResourceType.REFERENCE
    if fm_text is not None:
        return ResourceType.AGENT
    if _HEADING_RE.search(body):
        return ResourceType.REFERENCE
    return ResourceType.PROMPT


def resource_from_text(
    path: str, text: str, type_override: Optional[str] = None
) -> Resource:
    """Build a Resource from in-memory text (no filesystem access)."""
    if type_override is not None:
        try:
            rtype = ResourceType(type_override.lower())
        except ValueError:
            valid = ", ".join(t.value for t in ResourceType)
            raise ValueError(
                f"invalid resource type {type_override!r}; expected one of: {valid}"
            ) from None
    else:
        rtype = detect_type(path, text)

    fm_text, body = split_frontmatter(text)
    frontmatter: dict = {}
    fm_error: Optional[str] = None
    if fm_text is not None:
        try:
            frontmatter = parse_frontmatter(fm_text)
        except ValueError as exc:
            fm_error = str(exc)
    return Resource(
        path=path,
        raw=text,
        type=rtype,
        frontmatter=frontmatter,
        body=body,
        frontmatter_error=fm_error,
    )


def load_resource(path: str, type_override: Optional[str] = None) -> Resource:
    """Read a resource file from disk and detect its type."""
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    resource = resource_from_text(path, text, type_override=type_override)
    resource.base_dir = str(p.resolve().parent)
    return resource
