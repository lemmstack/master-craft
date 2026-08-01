"""Per-layer decisions, aggregated once.

The old model had two fields, ``direction`` and ``verdict``, and made
them carry four different questions between them: which way the prose
score moved, whether an authoritative fact broke, whether policy accepts
the candidate, and — after this branch added it — whether anything was
assessed at all. They could not carry that. Every value ``direction``
can take is a value a gate passes on, so "we could not assess this"
had to be spelled as ``neutral``, which reads as "nothing happened".

Here each layer reaches its own decision and keeps it. Nothing
overwrites another layer's answer, and the aggregation happens once, at
the end, under rules that are non-compensable in both directions:

- a failed required layer makes the whole thing ``bad``, and no amount of
  lexical improvement compensates;
- an unassessed required layer makes it ``inconclusive``, which is a
  third state and not a quiet pass;
- ``good`` needs every required layer assessed *and* passing.

``inconclusive`` is the state the previous design lacked, and almost
everything in the audit's findings ledger traces back to its absence.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, List, Optional, Sequence, Tuple

if TYPE_CHECKING:  # pragma: no cover - import cycle broken for runtime only
    from aiharness.gaps import Gap

#: A layer's own verdict on the thing it is qualified to judge.
STATUS_PASS = "pass"
STATUS_FAIL = "fail"
STATUS_INCONCLUSIVE = "inconclusive"
STATUS_NOT_REQUIRED = "not_required"

#: How a layer saw the candidate move relative to the baseline.
DIR_IMPROVED = "improved"
DIR_DEGRADED = "degraded"
DIR_MIXED = "mixed"
DIR_UNCHANGED = "unchanged"
DIR_INCONCLUSIVE = "inconclusive"
DIR_NOT_ASSESSED = "not_assessed"

#: The snapshot answer.
QUALITY_GOOD = "good"
QUALITY_BAD = "bad"
QUALITY_INCONCLUSIVE = "inconclusive"

#: G-01 requires workmanship and goal attainment to be reported
#: *separately*, because they fail independently and a single field
#: cannot express "well-built and pointed at the wrong thing". A-10 is
#: the scenario that makes the distinction load-bearing: workmanship
#: improves while goal attainment degrades, and the honest answer is
#: mixed rather than net improved.
WORKMANSHIP_LAYERS = ("schema", "repository", "lint")
GOAL_LAYERS = ("semantic", "behavioral")

GOAL_MEETS = "meets"
GOAL_DOES_NOT_MEET = "does_not_meet"
GOAL_INCONCLUSIVE = "inconclusive"

#: The only field a gate reads.
DECISION_PASS = "pass"
DECISION_FAIL = "fail"
DECISION_INCONCLUSIVE = "inconclusive"

#: What a policy may do when a required layer could not decide.
ON_INCONCLUSIVE_FAIL = "fail"
ON_INCONCLUSIVE_REPORT = "report"
ON_INCONCLUSIVE_VALUES = (ON_INCONCLUSIVE_FAIL, ON_INCONCLUSIVE_REPORT)


@dataclass(frozen=True)
class LayerDecision:
    """One layer's answer, and whether policy needs it.

    ``required`` is the policy's business, not the layer's: the lint layer
    is never required because a lexical score cannot establish quality on
    its own, and the semantic layer's requiredness is exactly what
    separates ``strict`` from ``advisory``.
    """

    layer: str
    status: str
    direction: str
    required: bool = True
    detail: str = ""
    evidence: str = ""

    def as_dict(self) -> dict:
        return {
            "layer": self.layer,
            "status": self.status,
            "direction": self.direction,
            "required": self.required,
            "detail": self.detail,
            "evidence": self.evidence,
        }


def _required(layers: Sequence[LayerDecision]) -> List[LayerDecision]:
    return [layer for layer in layers if layer.required]


def snapshot_decision(layers: Sequence[LayerDecision]) -> str:
    """``good`` / ``bad`` / ``inconclusive`` for a single resource."""
    required = _required(layers)
    if any(layer.status == STATUS_FAIL for layer in required):
        return QUALITY_BAD
    if any(layer.status == STATUS_INCONCLUSIVE for layer in required):
        return QUALITY_INCONCLUSIVE
    return QUALITY_GOOD


def _subset(layers: Sequence[LayerDecision], names: Sequence[str]) -> List[LayerDecision]:
    return [layer for layer in layers if layer.layer in names and layer.required]


def workmanship_decision(layers: Sequence[LayerDecision]) -> str:
    """Is the resource well-made? Schema, repository, and lint only.

    Deliberately says nothing about whether the instructions are correct.
    A destructive rewrite with valid frontmatter and clean prose is
    ``good`` workmanship, and PR #6 measured exactly that: the inverted
    restore skill scored 94.8 with no findings. Reporting it here — beside
    a goal-attainment field that reads ``inconclusive`` — is what stops
    the number being mistaken for a quality verdict.
    """
    required = _subset(layers, WORKMANSHIP_LAYERS)
    if not required:
        return QUALITY_INCONCLUSIVE
    if any(layer.status == STATUS_FAIL for layer in required):
        return QUALITY_BAD
    if any(layer.status == STATUS_INCONCLUSIVE for layer in required):
        return QUALITY_INCONCLUSIVE
    return QUALITY_GOOD


def goal_attainment_decision(layers: Sequence[LayerDecision]) -> str:
    """Does it accomplish what it is for? Semantic and behavioral only.

    Returns :data:`GOAL_INCONCLUSIVE` whenever no layer looked, which is
    the current state for every resource: there is no PurposeContract and
    behavioral evidence is optional. That is the honest answer and it is
    why no summary can report an overall pass yet.
    """
    required = _subset(layers, GOAL_LAYERS)
    if not required:
        return GOAL_INCONCLUSIVE
    if any(layer.status == STATUS_FAIL for layer in required):
        return GOAL_DOES_NOT_MEET
    if any(layer.status == STATUS_INCONCLUSIVE for layer in required):
        return GOAL_INCONCLUSIVE
    return GOAL_MEETS


def claim_scope(layers: Sequence[LayerDecision]) -> dict:
    """Exactly what the decision covers, and what it does not.

    G-01 requires this beside the decisions. Without it a caller cannot
    tell a ``good`` that means "every dimension checked out" from one that
    means "the two dimensions anybody implemented checked out".
    """
    assessed = sorted(
        layer.layer
        for layer in layers
        if layer.required and layer.status in (STATUS_PASS, STATUS_FAIL)
    )
    unassessed = sorted(
        layer.layer
        for layer in layers
        if layer.status in (STATUS_INCONCLUSIVE, STATUS_NOT_REQUIRED)
        or not layer.required
    )
    return {
        "assessed": assessed,
        "not_assessed": unassessed,
        "covers_every_layer": not unassessed,
    }


def quality_direction(layers: Sequence[LayerDecision]) -> str:
    """Which way the candidate moved, across every required layer.

    Precedence, and the reason for each step:

    1. a failure outranks everything — a change that broke an
       authoritative fact is degraded whatever else improved;
    2. an unassessed layer outranks agreement — nine layers saying
       "unchanged" do not license a claim about the one that could not
       look;
    3. improvement and degradation together are ``mixed``, never
       averaged, because averaging is how a safety regression gets paid
       for with a clarity gain.
    """
    required = _required(layers)
    if not required:
        return DIR_UNCHANGED
    if any(layer.status == STATUS_FAIL for layer in required):
        return DIR_DEGRADED
    if any(
        layer.status == STATUS_INCONCLUSIVE
        or layer.direction == DIR_INCONCLUSIVE
        for layer in required
    ):
        return DIR_INCONCLUSIVE
    directions = {layer.direction for layer in required}
    if DIR_MIXED in directions:
        return DIR_MIXED
    improved = DIR_IMPROVED in directions
    degraded = DIR_DEGRADED in directions
    if improved and degraded:
        return DIR_MIXED
    if degraded:
        return DIR_DEGRADED
    if improved:
        return DIR_IMPROVED
    return DIR_UNCHANGED


def policy_decision(
    layers: Sequence[LayerDecision],
    on_inconclusive: str = ON_INCONCLUSIVE_REPORT,
) -> Tuple[str, List[str]]:
    """The gate's answer, and the reasons behind it.

    Returns ``(decision, reasons)``. ``report`` yields
    :data:`DECISION_INCONCLUSIVE`, which is deliberately *not*
    :data:`DECISION_FAIL`: the CLI exits 0 on it, and the reasons are what
    the gap ledger records so the backlog is countable.
    """
    if on_inconclusive not in ON_INCONCLUSIVE_VALUES:
        raise ValueError(
            f"on_inconclusive must be one of {list(ON_INCONCLUSIVE_VALUES)}, "
            f"got {on_inconclusive!r}"
        )
    required = _required(layers)
    failures = [layer for layer in required if layer.status == STATUS_FAIL]
    if failures:
        return DECISION_FAIL, [
            f"{layer.layer}: {layer.detail or 'failed'}" for layer in failures
        ]
    unassessed = [
        layer for layer in required if layer.status == STATUS_INCONCLUSIVE
    ]
    if unassessed:
        reasons = [
            f"{layer.layer}: {layer.detail or 'not assessed'}"
            for layer in unassessed
        ]
        if on_inconclusive == ON_INCONCLUSIVE_FAIL:
            return DECISION_FAIL, reasons
        return DECISION_INCONCLUSIVE, reasons
    return DECISION_PASS, []


@dataclass
class QualityAssessment:
    """Everything the decision layers concluded, and the one answer."""

    layers: List[LayerDecision] = field(default_factory=list)
    on_inconclusive: str = ON_INCONCLUSIVE_REPORT

    @property
    def direction(self) -> str:
        return quality_direction(self.layers)

    @property
    def snapshot(self) -> str:
        return snapshot_decision(self.layers)

    @property
    def decision(self) -> str:
        return policy_decision(self.layers, self.on_inconclusive)[0]

    @property
    def reasons(self) -> List[str]:
        return policy_decision(self.layers, self.on_inconclusive)[1]

    @property
    def advisory(self) -> bool:
        """Whether an unassessed layer is being reported rather than failed."""
        return (
            self.decision == DECISION_INCONCLUSIVE
            and self.on_inconclusive == ON_INCONCLUSIVE_REPORT
        )

    def layer(self, name: str) -> Optional[LayerDecision]:
        for layer in self.layers:
            if layer.layer == name:
                return layer
        return None

    @property
    def workmanship(self) -> str:
        return workmanship_decision(self.layers)

    @property
    def goal_attainment(self) -> str:
        return goal_attainment_decision(self.layers)

    def as_dict(self) -> dict:
        return {
            "quality_direction": self.direction,
            # Retained: consumers written against PR #6 read this, and it
            # is the conjunction of the two fields below.
            "quality_decision": self.snapshot,
            "workmanship_decision": self.workmanship,
            "goal_attainment_decision": self.goal_attainment,
            "claim_scope": claim_scope(self.layers),
            # G-01 spells this third value ``report_only``; the shipped
            # spelling is ``inconclusive`` and renaming it is a breaking
            # schema change, so it is deferred rather than done quietly
            # here. The meaning is identical: the policy reported an
            # unassessed layer instead of failing on it.
            "policy_decision": self.decision,
            "advisory": self.advisory,
            "reasons": self.reasons,
            "layers": [layer.as_dict() for layer in self.layers],
        }


def _blocking_policies(on_inconclusive_fails: bool = True) -> Tuple[str, ...]:
    """Built-in policies that would fail on an unassessed layer.

    Read from the policy table rather than hardcoded, so a gap record
    cannot drift out of step with what the profiles actually do.
    """
    from aiharness.expectations import BUILTIN_POLICIES

    return tuple(
        sorted(
            name
            for name, policy in BUILTIN_POLICIES.items()
            if (policy.get("on_inconclusive") == ON_INCONCLUSIVE_FAIL)
            is on_inconclusive_fails
        )
    )


_LEXICAL_DIRECTIONS = {
    "improved": DIR_IMPROVED,
    "degraded": DIR_DEGRADED,
    "mixed": DIR_MIXED,
    "neutral": DIR_UNCHANGED,
}


def assess_layers(
    impact,
    lexical_direction: str,
    schema_regressions: Sequence[str] = (),
    repository_regressions: Sequence[str] = (),
    resolved_validation_errors: Sequence[str] = (),
    critical_regressions: Sequence[str] = (),
    resolved_criticals: Sequence[str] = (),
    path: str = "",
    require_bound_evidence: bool = False,
    behavioral_evidence: Optional[dict] = None,
) -> Tuple[List[LayerDecision], List["Gap"]]:
    """Build one decision per layer, and the gaps they leave behind.

    The semantic layer is the one that matters here, and it has no
    evaluator yet. That is not a reason to leave it out: a layer nobody
    implemented still has an answer, and the answer is "I did not look".
    Modelling it explicitly is what turns a material unassessed change
    into ``inconclusive`` instead of into ``neutral``.
    """
    from aiharness.gaps import (
        KIND_MISSING_BEHAVIORAL,
        KIND_NOT_COMPARABLE,
        KIND_UNASSESSED_ADDITION,
        KIND_UNASSESSED_CHANGE,
        KIND_UNASSESSED_METADATA,
        RESOLVES_BEHAVIORAL,
        RESOLVES_HUMAN,
        RESOLVES_PURPOSE,
        Gap,
    )

    layers: List[LayerDecision] = []
    gaps: List[Gap] = []
    blocking = _blocking_policies()

    schema_status = STATUS_FAIL if schema_regressions else STATUS_PASS
    schema_dir = DIR_UNCHANGED
    if schema_regressions:
        schema_dir = DIR_DEGRADED
    elif resolved_validation_errors:
        schema_dir = DIR_IMPROVED
    layers.append(
        LayerDecision(
            layer="schema",
            status=schema_status,
            direction=schema_dir,
            detail=(
                f"introduced {sorted(schema_regressions)}"
                if schema_regressions
                else "no provider schema regression"
            ),
        )
    )

    repo_failed = bool(repository_regressions or critical_regressions)
    repo_dir = DIR_UNCHANGED
    if repo_failed:
        repo_dir = DIR_DEGRADED
    elif resolved_criticals or resolved_validation_errors:
        repo_dir = DIR_IMPROVED
    layers.append(
        LayerDecision(
            layer="repository",
            status=STATUS_FAIL if repo_failed else STATUS_PASS,
            direction=repo_dir,
            detail=(
                f"introduced {sorted(set(repository_regressions) | set(critical_regressions))}"
                if repo_failed
                else "no repository or critical regression"
            ),
        )
    )

    # Never required. A lexical score cannot establish that a resource is
    # good, so letting it into the required set would let prose movement
    # produce a quality verdict — the exact confusion this model exists to
    # remove.
    layers.append(
        LayerDecision(
            layer="lint",
            status=STATUS_PASS,
            direction=_LEXICAL_DIRECTIONS.get(lexical_direction, DIR_UNCHANGED),
            required=False,
            detail=f"prose signal moved {lexical_direction}",
            evidence="deterministic lexical metrics",
        )
    )

    if not impact.comparable:
        layers.append(
            LayerDecision(
                layer="semantic",
                status=STATUS_INCONCLUSIVE,
                direction=DIR_INCONCLUSIVE,
                detail="the two revisions are different resource types",
            )
        )
        gaps.append(
            Gap(
                kind=KIND_NOT_COMPARABLE,
                path=path,
                subject="resource-type",
                summary=(
                    "the baseline and candidate were classified as different "
                    "resource types, so they were scored against different "
                    "metrics and budgets"
                ),
                resolves_with=(RESOLVES_HUMAN,),
                would_block_under=blocking,
            )
        )
    elif impact.material:
        if impact.addition_only:
            kind, subject = KIND_UNASSESSED_ADDITION, "added-instructions"
            summary = (
                f"{impact.added} instruction(s) were added and nothing "
                "existing was touched; no layer here can say whether they "
                "are correct"
            )
        elif impact.purpose_sensitive and not impact.changed:
            kind, subject = KIND_UNASSESSED_METADATA, "metadata"
            summary = (
                "metadata that decides what this resource is for, or when "
                "it fires, changed and no layer here assessed it"
            )
        else:
            kind, subject = KIND_UNASSESSED_CHANGE, "instructions"
            summary = (
                f"{impact.changed} instruction(s) changed and no semantic "
                "layer assessed whether the change is an improvement"
            )
        layers.append(
            LayerDecision(
                layer="semantic",
                status=STATUS_INCONCLUSIVE,
                direction=DIR_INCONCLUSIVE,
                detail=summary,
            )
        )
        gaps.append(
            Gap(
                kind=kind,
                path=path,
                subject=subject,
                summary=summary,
                resolves_with=(RESOLVES_PURPOSE, RESOLVES_BEHAVIORAL, RESOLVES_HUMAN),
                would_block_under=blocking,
                safety_sensitive=impact.safety_sensitive,
                detail={
                    "changed": impact.changed,
                    "added": impact.added,
                    "removed": impact.removed,
                    "modified": impact.modified,
                    "metadata_fields": [
                        change.field_name for change in impact.fields
                    ],
                    "safety_sensitive": impact.safety_sensitive,
                    "purpose_sensitive": impact.purpose_sensitive,
                },
            )
        )
    else:
        layers.append(
            LayerDecision(
                layer="semantic",
                status=STATUS_PASS,
                direction=DIR_UNCHANGED,
                detail="nothing the model reads changed",
            )
        )

    if require_bound_evidence and not behavioral_evidence:
        layers.append(
            LayerDecision(
                layer="behavioral",
                status=STATUS_INCONCLUSIVE,
                direction=DIR_INCONCLUSIVE,
                detail="the policy requires bound behavioral evidence and none was supplied",
            )
        )
        gaps.append(
            Gap(
                kind=KIND_MISSING_BEHAVIORAL,
                path=path,
                subject="behavioral-evidence",
                summary=(
                    "this policy requires recorded behavioral evidence for "
                    "the change and none was supplied"
                ),
                resolves_with=(RESOLVES_BEHAVIORAL,),
                would_block_under=blocking,
            )
        )
    else:
        layers.append(
            LayerDecision(
                layer="behavioral",
                status=STATUS_PASS if behavioral_evidence else STATUS_NOT_REQUIRED,
                direction=(
                    _LEXICAL_DIRECTIONS.get(
                        (behavioral_evidence or {}).get("decision", ""), DIR_UNCHANGED
                    )
                    if behavioral_evidence
                    else DIR_NOT_ASSESSED
                ),
                required=bool(behavioral_evidence),
                detail=(
                    "recorded behavioral comparison"
                    if behavioral_evidence
                    else "no behavioral evidence required by this policy"
                ),
            )
        )
    return layers, gaps
