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

#: Major bump: fields were renamed and changed meaning, which the
#: compatibility rule below says a minor may not do.
#:
#: - ``statistics.discordant_pairs`` became ``discordant_tasks`` when the
#:   unit of analysis was corrected from sample pairs to tasks;
#: - ``statistics`` gained ``primary_estimand`` and ``estimands``, and its
#:   top-level ``p_value``/``significant``/``direction`` now all describe
#:   the primary estimand rather than a mixture of two;
#: - check results carry ``status`` (pass/fail/skipped), and ``passed``
#:   is now false for a skipped required check that previously read true;
#: - ``usage`` fields are omitted when unmeasured instead of being
#:   serialized as ``0``.
#:
#: A v1 consumer reading a v2 payload would misread every one of these,
#: so the version says so rather than letting it find out.
#: Major bump again: the decision contract changed shape.
#:
#: - ``scorecard.grade`` is **removed**. Across 37 sampled resources 34
#:   scored A, so the letter separated almost nothing while implying a
#:   calibration that was never performed; ``scorecard.lint_score`` is the
#:   same number under a name that says what it is, and ``total`` remains
#:   as an alias for one release.
#: - a comparison gains ``lexical_direction``, ``quality_direction``,
#:   ``quality_decision``, ``policy_decision``, ``layers``, ``impact``, and
#:   ``gaps``. ``direction`` keeps its old meaning and is now one layer's
#:   answer rather than four questions sharing a field.
#: - ``quality_direction`` can be ``inconclusive``, which no previous
#:   value could express. A v2 consumer treating every non-degraded value
#:   as a pass would misread it, which is exactly what a major is for.
#:
#: 3.1.0 is additive — every 3.0.0 field keeps its meaning:
#:
#: - ``workmanship_decision`` and ``goal_attainment_decision`` split what
#:   ``quality_decision`` conflated (G-01). ``quality_decision`` remains
#:   and is their conjunction.
#: - ``claim_scope`` states which layers the decision actually covers.
#: - ``summary`` carries the per-dimension breakdown a TUI or GUI renders,
#:   including the dimensions nothing assessed.
#:
#: Not done here, and deliberately: G-01 spells ``policy_decision``'s third
#: value ``report_only`` where this schema says ``inconclusive``. The
#: meaning is identical and renaming it is breaking, so it waits for a
#: major rather than being slipped into a minor.
SCHEMA_VERSION = "3.1.0"
SCHEMA_ID = "https://aiharness.dev/schema/v3"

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
    "discrimination",
    "rules",
    "verification",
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


#: Major component of the version this build emits.
CURRENT_MAJOR = int(SCHEMA_VERSION.split(".", 1)[0])


def check_compatible(
    document: Dict[str, Any], expected_major: int = CURRENT_MAJOR
) -> bool:
    """True when ``document`` is readable by a consumer written against
    ``expected_major``. Provided so orchestrators do not hand-roll
    version parsing.

    The default tracks the version this build emits. A consumer pinned to
    an older contract passes its own major explicitly, which is the point
    of the parameter — the default exists for the common case of reading
    your own output back.
    """
    version = document.get("schema_version")
    if not isinstance(version, str):
        return False
    head = version.split(".", 1)[0]
    return head.isdigit() and int(head) == expected_major
