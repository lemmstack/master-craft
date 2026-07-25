"""Embedding API for multi-agent orchestrators.

These entry points take plain text (or file paths) and return plain
dicts, so any orchestrator — Python-based or shelling out to the CLI —
can call the harness without touching its internals:

- :func:`review_resource`   — analysis review for an initial creation
- :func:`evaluate_change`   — improved/degraded verdict for a change
- :func:`run_expectations`  — golden checks only

All three are pure functions of their inputs. Each result carries three
distinct layers, reported separately (never collapsed into one score):

- ``provider`` + ``findings`` — authoritative schema/repository
  validation (structured findings with rule ids, severity, spans);
- ``scorecard`` — heuristic lint metrics plus non-compensable validity;
- ``checks`` — user-declared expectation gates.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from aiharness.comparison import compare_resources
from aiharness.detect import Resource, load_resource, resource_from_text
from aiharness.expectations import checks_pass, run_expectation_checks
from aiharness.findings import Finding, errors_in, sort_findings
from aiharness.offload import analyze_offloading
from aiharness.providers import get_adapter
from aiharness.review import render_comparison, render_review
from aiharness.scorecard import build_scorecard
from aiharness.suppressions import active_rule_ids, parse_suppressions


def _load(path: Optional[str], text: Optional[str], name: Optional[str], rtype: Optional[str]):
    if text is not None:
        return resource_from_text(name or "resource.md", text, type_override=rtype)
    if path is not None:
        return load_resource(path, type_override=rtype)
    raise ValueError("provide either 'text' (with optional 'name') or 'path'")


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
) -> dict:
    """Analyze a single resource (initial creation): provider schema
    findings, heuristic scorecard, expectation checks, markdown review."""
    resource = _load(path, text, name, resource_type)
    provider_info, findings = structured_findings(resource)
    card = build_scorecard(resource)
    checks = run_expectation_checks(resource, spec) if spec else []
    error_findings = errors_in(findings)
    return {
        "provider": provider_info,
        "findings": [f.as_dict() for f in findings],
        "schema_errors": [f.rule_id for f in error_findings],
        "scorecard": card.as_dict(),
        "checks": [c.as_dict() for c in checks],
        "checks_passed": checks_pass(checks),
        "passed": checks_pass(checks) and card.valid and not error_findings,
        "report_markdown": render_review(
            card, checks=checks or None, findings=findings or None,
            provider=provider_info,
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
) -> dict:
    """Compare a baseline and candidate version of a resource.

    Gates, in precedence order (all force 'degraded'):
    - ``schema_failure`` — the candidate introduces provider schema
      errors the baseline did not have;
    - ``critical_failure`` — the candidate introduces a critical
      validity failure;
    - ``expectation_failure`` — declared expectation checks fail on the
      candidate.
    """
    baseline = _load(baseline_path, baseline_text, name, resource_type)
    candidate = _load(candidate_path, candidate_text, name, resource_type)
    comp = compare_resources(baseline, candidate, neutral_band=neutral_band)

    # Schema gate compares provider (schema) errors only: repository/
    # script findings depend on disk context that an in-memory baseline
    # cannot reproduce, so they inform but do not gate a comparison.
    provider_info, candidate_findings = structured_findings(candidate)
    _, baseline_findings = structured_findings(baseline)
    baseline_error_ids = {
        f.rule_id for f in errors_in(baseline_findings) if f.analysis_type == "schema"
    }
    schema_regressions = sorted(
        {
            f.rule_id
            for f in errors_in(candidate_findings)
            if f.analysis_type == "schema" and f.rule_id not in baseline_error_ids
        }
    )

    checks = run_expectation_checks(candidate, spec) if spec else []
    verdict = comp.verdict.value
    gate = None
    if schema_regressions:
        verdict = "degraded"
        gate = "schema_failure"
    elif comp.critical_regressions:
        gate = "critical_failure"
    if checks and not checks_pass(checks):
        verdict = "degraded"
        gate = gate or "expectation_failure"

    payload = comp.as_dict()
    payload["verdict"] = verdict
    payload["gate"] = gate
    payload["provider"] = provider_info
    payload["findings"] = [f.as_dict() for f in candidate_findings]
    payload["schema_regressions"] = schema_regressions
    payload["checks"] = [c.as_dict() for c in checks]
    payload["report_markdown"] = render_comparison(
        comp, final_verdict=verdict, checks=checks or None, gate=gate,
        findings=candidate_findings or None,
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
