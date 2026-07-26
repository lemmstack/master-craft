"""Versioned machine-readable output contract.

Every JSON document the CLI emits is wrapped in an envelope carrying a
``schema_version``. Downstream consumers — a multi-agent orchestrator
reading ``aiharness ci --json``, a pipeline step parsing an artifact,
a dashboard ingesting stored runs — need to know whether the payload
they are holding matches the shape they were written against. Without a
version, a field rename is a silent breakage discovered in production.

Compatibility rule for this contract:

- **patch/minor** — fields may be *added*. Consumers must ignore unknown
  keys.
- **major** — a field may be removed, renamed, or change meaning.

Consumers should assert on the major component and warn on a newer minor.
"""
from __future__ import annotations

from typing import Any, Dict

SCHEMA_VERSION = "1.0.0"
SCHEMA_ID = "https://aiharness.dev/schema/v1"

#: Document kinds a consumer can dispatch on.
KINDS = (
    "analysis",
    "change",
    "ci",
    "graph",
    "behavioral",
    "triggering",
    "expectations",
    "determinism",
    "rules",
)


def envelope(kind: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Stamp a payload with the contract version and document kind.

    The payload's own keys are preserved at the top level so existing
    field access keeps working; the envelope only adds metadata.
    """
    if kind not in KINDS:
        raise ValueError(f"unknown document kind {kind!r}; expected one of {KINDS}")
    document = {
        "schema_version": SCHEMA_VERSION,
        "schema": SCHEMA_ID,
        "kind": kind,
    }
    document.update(payload)
    return document


def check_compatible(document: Dict[str, Any], expected_major: int = 1) -> bool:
    """True when ``document`` is readable by a consumer written against
    ``expected_major``. Provided so orchestrators do not hand-roll
    version parsing."""
    version = document.get("schema_version")
    if not isinstance(version, str):
        return False
    head = version.split(".", 1)[0]
    return head.isdigit() and int(head) == expected_major
