"""Provider adapters: authoritative, versioned format validation.

Adapters own field sets. Unknown fields are forward-compatibility
warnings, not non-suppressible schema failures: a provider may add a
field before this package releases a new pinned schema. Required fields,
malformed values, and invalid known-field types remain authoritative
errors.

Registry
--------

The built-in adapters cover the formats this package pins. They are not
the boundary of what the harness can validate: a project or a vendor can
register its own adapter, either programmatically via
:func:`register_adapter` or by publishing a package that advertises an
``aiharness.providers`` entry point::

    [project.entry-points."aiharness.providers"]
    acme = "acme_harness.adapter:AcmeAdapter"

Discovery happens once, on first use. An adapter that fails to load is
skipped with a warning rather than taking the whole run down — a broken
third-party plugin must not be able to block a merge gate.

An adapter is any object with:

- ``provider``: short stable identifier;
- ``standard``: versioned identity of the schema it pins;
- ``detect(path, text) -> Optional[str]``: the resource kind, or None;
- ``validate(path, text, kind) -> List[Finding]``.

Ordering
--------

Adapters are consulted most-specific first, so a vendor-scoped location
(``.claude/skills/**/SKILL.md``) is claimed by its vendor adapter while
the same filename elsewhere falls to the open specification. Registered
adapters are tried before built-ins, so a project can override a pinned
schema for its own tree, and ties are broken deterministically by
provider name so the result never depends on import order.
"""
from __future__ import annotations

import warnings
from typing import Any, List, Optional, Protocol, Tuple

from aiharness.providers.agent_skills import AgentSkillsAdapter
from aiharness.providers.agents_md import AgentsMdAdapter
from aiharness.providers.claude_code import ClaudeCodeAdapter
from aiharness.providers.copilot import CopilotAdapter
from aiharness.providers.cursor import CursorAdapter
from aiharness.providers.mcp import McpAdapter

ENTRY_POINT_GROUP = "aiharness.providers"


class ProviderAdapter(Protocol):
    """What a provider adapter must offer.

    Adapters arrive from three places — the built-in list, a runtime
    registration, and an entry-point plugin — and were typed as
    ``object``, which meant a type checker could not see that
    ``detect``, ``validate``, ``provider``, or ``standard`` exist. This
    package ships ``py.typed``, so a third party writing an adapter is
    entitled to a checkable contract rather than a duck-typing
    convention discovered by reading the built-ins.
    """

    provider: str
    standard: str

    def detect(self, path: str, text: str) -> Optional[str]:  # pragma: no cover
        ...

    def validate(self, path: str, text: str, kind: str) -> Any:  # pragma: no cover
        ...


class _ForwardCompatibleAdapter:
    """Demote unknown-field errors to forward-compatibility warnings.

    Provider schemas move faster than a pinned snapshot. Failing a merge
    because a field is newer than this package would make the harness a
    liability on exactly the repositories that keep up with their tools.
    """

    def __init__(self, adapter):
        self._adapter = adapter
        self.provider = adapter.provider
        self.standard = adapter.standard

    def detect(self, path: str, text: str):
        return self._adapter.detect(path, text)

    def validate(self, path: str, text: str, kind: str):
        findings = self._adapter.validate(path, text, kind)
        for finding in findings:
            if finding.rule_id.endswith(".frontmatter.unknown-field") or (
                finding.rule_id.endswith(".unknown-field")
            ):
                finding.severity = "warning"
                finding.confidence = min(finding.confidence, 0.8)
                finding.suppressible = True
                finding.message += " (schema may be newer than the pinned adapter)"
                finding.remediation = (
                    "Verify the field against the current provider documentation; "
                    "suppress with a rationale if it is valid, or remove it"
                )
        return findings


# Vendor-scoped adapters first, then open cross-vendor specifications,
# then the plain-instructions fallback. A file is claimed by the most
# specific adapter that recognizes it.
_BUILTIN_ADAPTERS = [
    ClaudeCodeAdapter(),
    CursorAdapter(),
    CopilotAdapter(),
    McpAdapter(),
    AgentSkillsAdapter(),
    AgentsMdAdapter(),
]

_REGISTERED: List[object] = []
_entry_points_loaded = False


def register_adapter(adapter) -> None:
    """Register an adapter for the current process.

    Registered adapters are consulted before the built-ins, so a project
    can pin a stricter or newer schema for its own tree without forking
    this package.
    """
    for attribute in ("provider", "standard", "detect", "validate"):
        if not hasattr(adapter, attribute):
            raise TypeError(
                f"provider adapter must define {attribute!r}; "
                f"{type(adapter).__name__} does not"
            )
    _REGISTERED.append(adapter)


def reset_adapters() -> None:
    """Drop programmatically registered adapters (used by tests)."""
    _REGISTERED.clear()


def _load_entry_point_adapters() -> List[ProviderAdapter]:
    global _entry_points_loaded
    if _entry_points_loaded:
        return []
    _entry_points_loaded = True
    from importlib.metadata import entry_points

    discovered: List[ProviderAdapter] = []
    try:
        selected = entry_points(group=ENTRY_POINT_GROUP)
    except Exception:  # pragma: no cover - importlib backport differences
        return discovered
    for entry_point in sorted(selected, key=lambda ep: ep.name):
        try:
            factory = entry_point.load()
            adapter = factory() if callable(factory) else factory
            register_adapter(adapter)
            discovered.append(adapter)
        except Exception as exc:  # pragma: no cover - depends on third parties
            # A broken plugin must not be able to fail an unrelated gate.
            warnings.warn(
                f"aiharness provider plugin {entry_point.name!r} failed to load: {exc}",
                RuntimeWarning,
                stacklevel=2,
            )
    return discovered


def active_adapters() -> List[ProviderAdapter]:
    """Every adapter that will be consulted, in precedence order."""
    _load_entry_point_adapters()
    return [
        _ForwardCompatibleAdapter(adapter)
        for adapter in [
            *sorted(_REGISTERED, key=lambda a: str(getattr(a, "provider", ""))),
            *_BUILTIN_ADAPTERS,
        ]
    ]


def get_adapter(path: str, text: str) -> Optional[Tuple[ProviderAdapter, str]]:
    for adapter in active_adapters():
        kind = adapter.detect(path, text)
        if kind is not None:
            return adapter, kind
    return None


def supported_standards() -> List[dict]:
    """The pinned standards this installation validates against.

    Published so an orchestrator can tell whether a repository's formats
    are actually covered, instead of inferring it from whether findings
    appeared.
    """
    return sorted(
        (
            {"provider": adapter.provider, "standard": adapter.standard}
            for adapter in active_adapters()
        ),
        key=lambda entry: entry["provider"],
    )
