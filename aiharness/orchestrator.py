"""Embedding API for multi-agent orchestrators.

These entry points take plain text (or file paths) and return plain
dicts, so any orchestrator — Python-based or shelling out to the CLI —
can call the harness without touching its internals:

- :func:`review_resource`   — analysis review for an initial creation
- :func:`evaluate_change`   — prose-signal movement for a change
- :func:`run_expectations`  — golden checks only

All three are pure functions of their inputs. Each result carries four
distinct layers, reported separately (never collapsed into one score):

- ``provider`` + ``findings`` — authoritative schema/repository
  validation (structured findings with rule ids, severity, spans);
- ``scorecard`` — heuristic lint metrics plus non-compensable validity;
- ``evidence`` — what a comparison's movement rests on, and what changed
  that this layer is not able to judge;
- ``checks`` — user-declared expectation gates.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from aiharness.comparison import compare_resources
from aiharness.impact import classify_change
from aiharness.quality import (
    ON_INCONCLUSIVE_REPORT,
    LayerDecision,
    QualityAssessment,
    assess_layers,
    claim_scope,
)
from aiharness.detect import Resource, load_resource, resource_from_text
from aiharness.expectations import checks_pass, run_expectation_checks
from aiharness.findings import Finding, errors_in, sort_findings
from aiharness.offload import analyze_offloading
from aiharness.safety import analyze_safety
from aiharness.strata import stratum_of, support_report
from aiharness.providers import get_adapter
from aiharness.review import render_comparison, render_review
from aiharness.scorecard import build_scorecard
from aiharness.suppressions import active_rule_ids, parse_suppressions


def _load(
    path: Optional[str],
    text: Optional[str],
    name: Optional[str],
    rtype: Optional[str],
    base_dir: Optional[str] = None,
):
    if text is not None:
        return resource_from_text(
            name or "resource.md", text, type_override=rtype, base_dir=base_dir
        )
    if path is not None:
        return load_resource(path, type_override=rtype, logical_path=name)
    raise ValueError("provide either 'text' (with optional 'name') or 'path'")


def _align_context(baseline: Resource, candidate: Resource) -> dict:
    """Put both revisions in the same analysis context.

    A comparison usually has an on-disk candidate and an in-memory
    baseline (``git show`` output). Without alignment the two sides are
    not analyzed alike: only the side loaded from disk resolves relative
    links and declared scripts, so every pre-existing broken link or
    missing script surfaces as a defect the change introduced. Sharing
    the base directory makes a pre-existing defect appear on both sides,
    where it is correctly reported as unchanged.
    """
    base_dir = candidate.base_dir or baseline.base_dir
    baseline.base_dir = base_dir
    candidate.base_dir = base_dir
    return {
        "base_dir": base_dir,
        "repository_checks": base_dir is not None,
        "logical_path": candidate.path,
        "baseline_type": baseline.type.value,
        "candidate_type": candidate.type.value,
    }


def _finding_identity(finding: Finding) -> Tuple[str, str]:
    """Identity used to diff findings between two revisions.

    The rule id alone is too coarse: a baseline that already references
    one missing script would mask a *second* missing script the change
    adds, because both carry the same rule id. Including the message
    distinguishes them. The cost is that swapping one broken reference
    for another reports both an introduction and a resolution, which is
    the safe direction to err in for a merge gate — and the report lists
    both so a reviewer can see exactly what happened.
    """
    return (finding.rule_id, finding.message)


def _introduced_findings(
    before: List[Finding], after: List[Finding]
) -> List[Finding]:
    """Findings present in ``after`` that ``before`` did not have."""
    known = {_finding_identity(finding) for finding in before}
    return [
        finding for finding in after if _finding_identity(finding) not in known
    ]


def _rule_ids(findings) -> List[str]:
    return sorted({finding.rule_id for finding in findings})


def structured_findings(resource: Resource) -> Tuple[dict, List[Finding]]:
    """Provider schema validation plus script/offloading analysis, with
    inline suppressions applied to suppressible findings."""
    provider_info = {"name": "generic", "standard": None, "kind": None}
    findings: List[Finding] = []
    hit = get_adapter(resource.path, resource.raw)
    if hit is not None:
        adapter, kind = hit
        provider_info = {
            "name": adapter.provider,
            "standard": adapter.standard,
            "kind": kind,
        }
        findings.extend(adapter.validate(resource.path, resource.raw, kind))
    findings.extend(analyze_offloading(resource))
    findings.extend(analyze_safety(resource))
    active = active_rule_ids(parse_suppressions(resource.raw))
    findings = [
        f for f in findings if not (f.suppressible and f.rule_id in active)
    ]
    return provider_info, sort_findings(findings)


def review_resource(
    path: Optional[str] = None,
    text: Optional[str] = None,
    name: Optional[str] = None,
    resource_type: Optional[str] = None,
    spec: Optional[dict] = None,
    min_score: float = 70.0,
    require_valid: bool = True,
    policy_name: str = "default",
    on_inconclusive: str = ON_INCONCLUSIVE_REPORT,
) -> dict:
    """Analyze a single resource (initial creation): provider schema
    findings, heuristic scorecard, expectation checks, markdown review."""
    resource = _load(path, text, name, resource_type)
    provider_info, findings = structured_findings(resource)
    card = build_scorecard(resource)
    checks = run_expectation_checks(resource, spec) if spec else []
    error_findings = errors_in(findings)
    schema_error_findings = [
        finding
        for finding in error_findings
        if finding.analysis_type == "schema"
    ]
    repository_error_findings = [
        finding
        for finding in error_findings
        if finding.analysis_type != "schema"
    ]
    policy_failures: List[str] = []
    if require_valid and error_findings:
        policy_failures.append(
            f"{len(error_findings)} authoritative validation error(s)"
        )
    if require_valid and not card.valid:
        policy_failures.append(
            f"{len(card.critical_failures)} critical validity failure(s)"
        )
    if card.scored and card.total < min_score:
        policy_failures.append(
            f"score {card.total:.1f} is below floor {min_score:.1f}"
        )
    policy = {
        "name": policy_name,
        "min_score": float(min_score),
        "min_lint_score": float(min_score),
        "require_valid": bool(require_valid),
        "on_inconclusive": on_inconclusive,
        "passed": not policy_failures,
        "failures": policy_failures,
    }
    # A snapshot has no diff to classify, so the semantic layer's answer
    # is about the resource itself: nothing here has read what it means.
    # ``good`` therefore requires a policy that does not demand semantic
    # assessment, which is the honest reading — this build cannot certify
    # a resource as good on its own.
    snapshot_layers = [
        LayerDecision(
            layer="schema",
            status="fail" if schema_error_findings else "pass",
            direction="unchanged",
            detail=f"{len(schema_error_findings)} schema error(s)",
        ),
        LayerDecision(
            layer="repository",
            status=(
                "fail"
                if repository_error_findings or not card.valid
                else "pass"
            ),
            direction="unchanged",
            detail=f"{len(repository_error_findings)} repository error(s)",
        ),
        LayerDecision(
            layer="lint",
            status="pass",
            direction="unchanged",
            required=False,
            detail=f"lint score {card.total:.1f}",
        ),
        LayerDecision(
            layer="semantic",
            status="inconclusive",
            direction="inconclusive",
            detail="no layer here assesses whether the instructions are correct",
        ),
    ]
    snapshot = QualityAssessment(
        layers=snapshot_layers, on_inconclusive=on_inconclusive
    )
    return {
        "provider": provider_info,
        # Declared, not inferred. Without this every resource was judged
        # by the generic rules and reported as though the answer applied
        # to whatever runtime or model it named.
        "support": support_report(stratum_of(resource, provider_info)),
        "quality_decision": snapshot.snapshot,
        "workmanship_decision": snapshot.workmanship,
        "goal_attainment_decision": snapshot.goal_attainment,
        # The review path computed a policy decision and then dropped it.
        # `gate_decision` reads `policy_decision`, found nothing, and fell
        # through to the lexical verdict — so `analyze --policy strict`
        # was strict in name only: the semantic layer reported
        # `inconclusive`, the policy said to fail on exactly that, and the
        # command exited 0. The comparison path has always exported this.
        "policy_decision": snapshot.decision,
        "reasons": snapshot.reasons,
        "advisory": snapshot.advisory,
        "claim_scope": claim_scope(snapshot_layers),
        "layers": [layer.as_dict() for layer in snapshot_layers],
        "findings": [f.as_dict() for f in findings],
        "validation_errors": [f.rule_id for f in error_findings],
        "schema_errors": [f.rule_id for f in schema_error_findings],
        "repository_errors": [f.rule_id for f in repository_error_findings],
        "scorecard": card.as_dict(),
        "checks": [c.as_dict() for c in checks],
        "checks_passed": checks_pass(checks),
        "policy": policy,
        "passed": checks_pass(checks) and not policy_failures,
        "report_markdown": render_review(
            card, checks=checks or None, findings=findings or None,
            provider=provider_info, policy=policy,
        ),
    }


def evaluate_change(
    baseline_text: Optional[str] = None,
    candidate_text: Optional[str] = None,
    baseline_path: Optional[str] = None,
    candidate_path: Optional[str] = None,
    name: Optional[str] = None,
    resource_type: Optional[str] = None,
    spec: Optional[dict] = None,
    neutral_band: float = 1.0,
    min_score: float = 70.0,
    require_valid: bool = True,
    policy_name: str = "default",
    on_inconclusive: str = ON_INCONCLUSIVE_REPORT,
    require_bound_evidence: bool = False,
    behavioral_evidence: Optional[dict] = None,
    baseline_type: Optional[str] = None,
    candidate_type: Optional[str] = None,
) -> dict:
    """Compare a baseline and candidate version of a resource.

    The result answers three different questions and keeps them apart:

    - ``direction`` — which way did the *prose signal* move? This is the
      improved/degraded/mixed/neutral movement of the weighted lexical
      score plus authoritative validation, and it is never overwritten by
      an absolute policy outcome. A change that repairs three of four
      defects reports ``improved`` even though the candidate still fails
      its gate.

      It is not a claim that the resource got better. The metrics are
      lexical and cannot read meaning: rewriting every instruction into
      its destructive opposite moves this field by nothing. Read it with
      ``evidence`` beside it, which is the field that says so.
    - ``evidence`` — what does the movement rest on, and did anything
      change that this layer cannot judge? Carries the operative churn,
      the ``direction_basis``, and any ``evidence.*`` findings.
    - ``verdict`` — may CI accept the candidate? This starts from
      ``direction`` and is forced to ``degraded`` by any gate below.

    ``on_inconclusive`` decides what a policy does when a required layer
    could not decide: ``report`` (the default) records the gap and exits
    successfully, ``fail`` blocks. It is a real policy key, settable from
    ``.aiharness.json`` and from ``--policy`` — its predecessor
    ``require_substantive_direction`` was a Python keyword argument that
    no configuration file or command line could reach, so the gate
    everyone was pointed at could not actually be turned on.

    Gates, in precedence order (all force a 'degraded' verdict):
    - ``schema_failure`` — the candidate introduces provider schema
      errors the baseline did not have;
    - ``repository_failure`` — the candidate introduces repository errors
      (missing/escaping scripts, broken targets) the baseline did not
      have;
    - ``critical_failure`` — the candidate introduces a critical
      validity failure;
    - ``policy_failure`` — the candidate violates an absolute policy
      floor or carries validation errors (whether or not the baseline
      had them too);
    - ``expectation_failure`` — declared expectation checks fail on the
      candidate.

    Both revisions are analyzed in the same context: the same logical
    path (so type detection and provider matching cannot differ) and the
    same base directory (so on-disk link and script checks apply to both
    sides rather than only to the one loaded from disk).
    """
    logical_name = name or candidate_path or baseline_path
    baseline = _load(
        baseline_path, baseline_text, logical_name, baseline_type or resource_type
    )
    candidate = _load(
        candidate_path, candidate_text, logical_name, candidate_type or resource_type
    )
    context = _align_context(baseline, candidate)
    comp = compare_resources(baseline, candidate, neutral_band=neutral_band)

    # Both revisions are analyzed in the same repository context (see
    # ``_align_context``), so authoritative findings can be compared
    # differentially across *every* layer rather than schema alone. An
    # error the candidate has and the baseline does not is something this
    # change introduced, and it moves the direction. Absolute policy
    # separately rejects every current candidate error, whether or not the
    # baseline had it too.
    provider_info, candidate_findings = structured_findings(candidate)
    _, baseline_findings = structured_findings(baseline)
    candidate_validation_errors = errors_in(candidate_findings)
    baseline_validation_errors = errors_in(baseline_findings)
    candidate_schema_errors = [
        finding
        for finding in candidate_validation_errors
        if finding.analysis_type == "schema"
    ]
    candidate_repository_errors = [
        finding
        for finding in candidate_validation_errors
        if finding.analysis_type != "schema"
    ]

    introduced = _introduced_findings(
        baseline_validation_errors, candidate_validation_errors
    )
    resolved = _introduced_findings(
        candidate_validation_errors, baseline_validation_errors
    )
    schema_regressions = _rule_ids(
        f for f in introduced if f.analysis_type == "schema"
    )
    repository_regressions = _rule_ids(
        f for f in introduced if f.analysis_type != "schema"
    )
    introduced_validation_errors = _rule_ids(introduced)
    resolved_validation_errors = _rule_ids(resolved)

    checks = run_expectation_checks(candidate, spec) if spec else []

    # The lexical layer's own answer, computed once and never written to
    # again. It used to be overwritten by the authoritative gates below,
    # so a schema regression was reported as lexical degradation and the
    # field could not be trusted to mean what its name said.
    lexical_direction = comp.verdict.value

    impact = classify_change(
        baseline.body,
        candidate.body,
        baseline.frontmatter,
        candidate.frontmatter,
        comparable=comp.comparable,
    )
    layers, gaps = assess_layers(
        impact=impact,
        lexical_direction=lexical_direction,
        schema_regressions=schema_regressions,
        repository_regressions=repository_regressions,
        resolved_validation_errors=resolved_validation_errors,
        critical_regressions=comp.critical_regressions,
        resolved_criticals=comp.resolved_criticals,
        path=candidate.path,
        require_bound_evidence=require_bound_evidence,
        behavioral_evidence=behavioral_evidence,
    )
    assessment = QualityAssessment(layers=layers, on_inconclusive=on_inconclusive)

    # ``direction`` keeps its old meaning for every consumer written
    # against it — lexical movement, promoted to 'degraded' by an
    # authoritative regression — while the new fields separate the
    # questions it was conflating.
    direction = lexical_direction
    verdict = direction
    gate = None
    policy_failures: List[str] = []
    if require_valid and candidate_validation_errors:
        policy_failures.append(
            f"{len(candidate_validation_errors)} authoritative validation error(s)"
        )
    if require_valid and not comp.candidate.valid:
        policy_failures.append(
            f"{len(comp.candidate.critical_failures)} critical validity failure(s)"
        )
    if comp.candidate.scored and comp.candidate.total < min_score:
        policy_failures.append(
            f"candidate score {comp.candidate.total:.1f} is below floor {min_score:.1f}"
        )
    if schema_regressions:
        # An authoritative error the baseline did not have is a real
        # regression, so it moves the direction as well as failing the
        # gate — otherwise a change that adds a broken reference reads as
        # 'neutral' and only trips the same absolute gate a pre-existing
        # defect would, leaving an orchestrator unable to tell the two
        # apart.
        direction = "degraded"
        verdict = "degraded"
        gate = "schema_failure"
    elif repository_regressions:
        direction = "degraded"
        verdict = "degraded"
        gate = "repository_failure"
    elif comp.critical_regressions:
        gate = "critical_failure"
    elif resolved_validation_errors and direction == "neutral":
        # Repairing an authoritative defect is an improvement even when no
        # heuristic metric moved.
        direction = "improved"
        verdict = "improved"
    if policy_failures:
        verdict = "degraded"
        gate = gate or "policy_failure"
    if checks and not checks_pass(checks):
        verdict = "degraded"
        gate = gate or "expectation_failure"

    payload = comp.as_dict()
    payload["direction"] = direction
    # The prose layer's answer, never overwritten by another layer's.
    payload["lexical_direction"] = lexical_direction
    payload.update(assessment.as_dict())
    payload["impact"] = impact.as_dict()
    payload["gaps"] = [gap.as_dict() for gap in gaps]
    payload["verdict"] = verdict
    payload["gate"] = gate
    payload["analysis_context"] = context
    payload["resolved_validation_errors"] = resolved_validation_errors
    payload["introduced_validation_errors"] = introduced_validation_errors
    payload["repository_regressions"] = repository_regressions
    payload["provider"] = provider_info
    payload["findings"] = [f.as_dict() for f in candidate_findings]
    payload["validation_errors"] = [
        finding.rule_id for finding in candidate_validation_errors
    ]
    payload["schema_errors"] = [
        finding.rule_id for finding in candidate_schema_errors
    ]
    payload["repository_errors"] = [
        finding.rule_id for finding in candidate_repository_errors
    ]
    payload["schema_regressions"] = schema_regressions
    payload["checks"] = [c.as_dict() for c in checks]
    payload["policy"] = {
        "name": policy_name,
        "on_inconclusive": on_inconclusive,
        "require_bound_evidence": bool(require_bound_evidence),
        "min_lint_score": float(min_score),
        "min_score": float(min_score),
        "require_valid": bool(require_valid),
        "passed": not policy_failures,
        "failures": policy_failures,
    }
    payload["report_markdown"] = render_comparison(
        comp, final_verdict=verdict, checks=checks or None, gate=gate,
        findings=candidate_findings or None, policy=payload["policy"],
        direction=direction, assessment=assessment, gaps=gaps,
    )
    return payload


def run_expectations(
    path: Optional[str] = None,
    text: Optional[str] = None,
    name: Optional[str] = None,
    resource_type: Optional[str] = None,
    spec: Optional[dict] = None,
) -> dict:
    """Run only the golden expectation checks for a resource."""
    resource = _load(path, text, name, resource_type)
    checks = run_expectation_checks(resource, spec or {})
    return {
        "passed": checks_pass(checks),
        "checks": [c.as_dict() for c in checks],
    }
