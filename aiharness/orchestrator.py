"""Embedding API for multi-agent orchestrators.

These entry points take plain text (or file paths) and return plain
dicts, so any orchestrator — Python-based or shelling out to the CLI —
can call the harness without touching its internals:

- :func:`review_resource`   — analysis review for an initial creation
- :func:`evaluate_change`   — improved/degraded verdict for a change
- :func:`run_expectations`  — golden checks only

All three are pure functions of their inputs.
"""
from __future__ import annotations

from typing import Optional

from aiharness.comparison import compare_resources
from aiharness.detect import load_resource, resource_from_text
from aiharness.expectations import checks_pass, run_expectation_checks
from aiharness.review import render_comparison, render_review
from aiharness.scorecard import build_scorecard


def _load(path: Optional[str], text: Optional[str], name: Optional[str], rtype: Optional[str]):
    if text is not None:
        return resource_from_text(name or "resource.md", text, type_override=rtype)
    if path is not None:
        return load_resource(path, type_override=rtype)
    raise ValueError("provide either 'text' (with optional 'name') or 'path'")


def review_resource(
    path: Optional[str] = None,
    text: Optional[str] = None,
    name: Optional[str] = None,
    resource_type: Optional[str] = None,
    spec: Optional[dict] = None,
) -> dict:
    """Analyze a single resource (initial creation) and return the
    scorecard, expectation check results, and a markdown review."""
    resource = _load(path, text, name, resource_type)
    card = build_scorecard(resource)
    checks = run_expectation_checks(resource, spec) if spec else []
    return {
        "scorecard": card.as_dict(),
        "checks": [c.as_dict() for c in checks],
        "checks_passed": checks_pass(checks),
        "report_markdown": render_review(card, checks=checks or None),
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

    Expectation checks run against the candidate; any failure is a hard
    gate that forces the verdict to 'degraded' regardless of metric
    movement (``gate == "expectation_failure"``).
    """
    baseline = _load(baseline_path, baseline_text, name, resource_type)
    candidate = _load(candidate_path, candidate_text, name, resource_type)
    comp = compare_resources(baseline, candidate, neutral_band=neutral_band)

    checks = run_expectation_checks(candidate, spec) if spec else []
    verdict = comp.verdict.value
    gate = None
    if comp.critical_regressions:
        gate = "critical_failure"
    if checks and not checks_pass(checks):
        verdict = "degraded"
        gate = gate or "expectation_failure"

    payload = comp.as_dict()
    payload["verdict"] = verdict
    payload["gate"] = gate
    payload["checks"] = [c.as_dict() for c in checks]
    payload["report_markdown"] = render_comparison(
        comp, final_verdict=verdict, checks=checks or None, gate=gate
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
