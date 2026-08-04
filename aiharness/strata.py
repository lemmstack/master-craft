"""What this harness declares support for, and what it refuses to judge.

G-03 ends with a requirement that nothing implemented: *unsupported
resource/provider/model strata must be reported as unsupported or
inconclusive, never silently generalized from another stratum.* A-11 is
the acceptance scenario for it.

Before this module there was no way to say the word. A resource
declaring ``runtime: wasm-edge-v9`` and ``model: gpt-9-turbo-preview``
fell through to the generic rules and came back with six passing
dimensions — a confident report about a stratum nothing had been
validated against, which is exactly the silent generalization the goal
forbids.

**Support is declared, not inferred.** The lists below are a claim the
project makes and can be held to, rather than a side effect of which
parsers happen to exist. That distinction matters because inference
always says yes: any file can be read as Markdown, so an inferring
implementation supports everything and guarantees nothing.

**Models are deliberately empty.** No model is supported for behavioural
claims because no behavioural evidence is collected by default. A
resource naming a model is naming something this harness has never run,
and the honest report is that its stratum is undeclared — not that the
model is bad, and not that the resource is fine.

Narrowing these lists is owner decision #1 (initial supported scope).
The defaults here are permissive on purpose: they cover what the
provider adapters actually parse today, so declaring support is a
deliberate narrowing rather than a silent widening.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

#: Resource types with parsers, rules, and tests behind them.
SUPPORTED_TYPES: Tuple[str, ...] = (
    "agent", "skill", "prompt", "reference", "config",
)

#: Provider standards with a dedicated adapter. ``generic`` is on the
#: list and is not a fallback for the unknown: it is the declared stratum
#: for plain Markdown instructions that name no provider, which the
#: structural and lexical rules genuinely do cover.
SUPPORTED_PROVIDERS: Tuple[str, ...] = (
    "generic", "agent-skills", "agents-md", "claude-code", "copilot",
    "cursor", "mcp",
)

#: Empty, and the emptiness is the point. See the module docstring.
SUPPORTED_MODELS: Tuple[str, ...] = ()

#: Frontmatter fields that name an execution stratum. A resource that
#: sets one is asserting where it runs, and this harness has run it
#: nowhere.
STRATUM_FIELDS: Tuple[str, ...] = ("model", "runtime", "engine", "provider")


@dataclass(frozen=True)
class Stratum:
    """The (type, provider, model) a decision would apply to."""

    resource_type: str
    provider: str
    model: str = ""
    runtime: str = ""

    def as_dict(self) -> dict:
        return {
            "resource_type": self.resource_type,
            "provider": self.provider,
            "model": self.model,
            "runtime": self.runtime,
        }


def stratum_of(resource, provider_info: Optional[dict] = None) -> Stratum:
    """Read the stratum a resource declares for itself."""
    meta = resource.frontmatter if isinstance(resource.frontmatter, dict) else {}
    provider = (provider_info or {}).get("name") or "generic"
    return Stratum(
        resource_type=str(getattr(resource.type, "value", resource.type)),
        provider=str(provider),
        model=str(meta.get("model", "") or "").strip(),
        runtime=str(meta.get("runtime", meta.get("engine", "")) or "").strip(),
    )


def support_report(stratum: Stratum) -> Dict[str, object]:
    """Whether this harness has declared support for the stratum.

    Returns the reasons rather than a bare boolean, because "unsupported"
    with no explanation is the same dead end as a bare `inconclusive`:
    the reader cannot tell whether to add an adapter, collect evidence,
    or ignore the result.
    """
    reasons = []
    if stratum.resource_type not in SUPPORTED_TYPES:
        reasons.append(
            f"resource type {stratum.resource_type!r} is not in the declared "
            f"supported set {list(SUPPORTED_TYPES)}"
        )
    if stratum.provider not in SUPPORTED_PROVIDERS:
        reasons.append(
            f"provider {stratum.provider!r} has no adapter; its schema rules "
            "were never applied"
        )
    # A declared runtime is a claim about an execution environment this
    # harness does not enter. Unlike an unknown provider it cannot be
    # partially covered by the generic rules, because the generic rules
    # say nothing about runtimes at all.
    if stratum.runtime:
        reasons.append(
            f"runtime {stratum.runtime!r} is not a declared stratum; nothing "
            "here executes or validates against it"
        )
    if stratum.model and stratum.model not in SUPPORTED_MODELS:
        reasons.append(
            f"model {stratum.model!r} is not a declared stratum; no "
            "behavioral evidence is collected against any model"
        )
    return {
        "stratum": stratum.as_dict(),
        "supported": not reasons,
        "reasons": reasons,
    }
