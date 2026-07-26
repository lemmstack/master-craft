"""Resource loading and deterministic type detection."""
from __future__ import annotations

import enum
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Optional

from aiharness.frontmatter import parse_frontmatter, split_frontmatter

_HEADING_RE = re.compile(r"^#{1,6}\s+\S", re.MULTILINE)
_REFERENCE_DIRS = {"references", "reference", "docs", "doc"}


class ResourceType(str, enum.Enum):
    AGENT = "agent"
    SKILL = "skill"
    PROMPT = "prompt"
    REFERENCE = "reference"
    CONFIG = "config"


@dataclass
class Resource:
    path: str
    raw: str
    type: ResourceType
    frontmatter: dict = field(default_factory=dict)
    body: str = ""
    frontmatter_error: Optional[str] = None
    base_dir: Optional[str] = None


def _path_parts(path: str) -> list[str]:
    return [p.lower() for p in PurePosixPath(path.replace("\\", "/")).parts]


# Plain-Markdown instruction files, whichever tool reads them. Scored as
# prompts because that is what they are: standing instructions, not
# reference material to be looked up.
_INSTRUCTION_FILES = {
    "agents.md",
    "agents.override.md",
    "claude.md",
    "gemini.md",
    "conventions.md",
    "copilot-instructions.md",
    ".cursorrules",
    ".windsurfrules",
}
# Machine-readable configuration, scored by schema validation only.
_CONFIG_FILES = {"mcp.json", ".mcp.json"}
# Rule directories across vendors: a rule is an instruction, not a doc.
_RULE_ROOTS = {".claude", ".cursor", ".windsurf", ".github", ".gemini", ".agents"}


def detect_type(path: str, text: str) -> ResourceType:
    """Detect type with the nearest semantic directory taking precedence."""
    parts = _path_parts(path)
    name = parts[-1] if parts else ""
    dirs = parts[:-1]
    fm_text, body = split_frontmatter(text)

    if name in ("settings.json", "settings.local.json") and ".claude" in dirs:
        return ResourceType.CONFIG
    if name in _CONFIG_FILES:
        return ResourceType.CONFIG
    if name in _INSTRUCTION_FILES:
        return ResourceType.PROMPT
    # Cursor project rules carry their own extension.
    if name.endswith(".mdc"):
        return ResourceType.PROMPT
    # Copilot path-scoped instructions and reusable prompts.
    if name.endswith((".instructions.md", ".prompt.md")):
        return ResourceType.PROMPT
    if "rules" in dirs and name.endswith(".md") and _RULE_ROOTS & set(dirs):
        return ResourceType.PROMPT
    if name in ("skill.md", "skill.yaml"):
        return ResourceType.SKILL
    for directory in reversed(dirs):
        if directory in _REFERENCE_DIRS:
            return ResourceType.REFERENCE
        if directory in ("agents", "agent", "subagents"):
            return ResourceType.AGENT
        if directory in ("prompts", "prompt", "commands"):
            return ResourceType.PROMPT
        if directory in ("skills", "skill"):
            return ResourceType.SKILL
    if fm_text is not None:
        return ResourceType.AGENT
    if _HEADING_RE.search(body):
        return ResourceType.REFERENCE
    return ResourceType.PROMPT


def resource_from_text(
    path: str,
    text: str,
    type_override: Optional[str] = None,
    base_dir: Optional[str] = None,
) -> Resource:
    """Build a resource from text.

    ``base_dir`` supplies the repository context used by the on-disk
    checks (relative links, declared scripts). It stays ``None`` for a
    pure in-memory analysis; a caller comparing two revisions of the
    same file passes the same ``base_dir`` for both so that a
    pre-existing defect cannot be attributed to the change.
    """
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
        base_dir=base_dir,
    )


def load_resource(
    path: str,
    type_override: Optional[str] = None,
    logical_path: Optional[str] = None,
) -> Resource:
    """Load a resource from disk.

    ``logical_path`` overrides the path used for type detection and
    provider matching while the file is still read from ``path``. A
    comparison passes the repository-relative name so that the same
    text is classified identically no matter where the checkout lives.
    """
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    resource = resource_from_text(
        logical_path or path,
        text,
        type_override=type_override,
        base_dir=str(p.resolve().parent),
    )
    return resource
