"""Normalized report items shared by every exporter.

Exporters must not each re-derive what counts as a reportable item, or
the SARIF, Code Quality, and JUnit views of one run would disagree. This
module flattens a harness result into a single ordered list of items and
every exporter renders that list.

Four sources contribute, and all four are represented so a pipeline
artifact is not quietly missing a class of defect:

- structured findings (schema, repository, offload) — already carry rule
  ids, severity, and spans;
- heuristic metric findings — carry the metric id as their rule id, which
  gives them a stable identifier in machine output for the first time;
- policy and expectation failures — the gate decisions themselves, so a
  reader of the artifact can see *why* the run failed, not only what was
  observed;
- **decision layers** — a required layer that failed or could not be
  assessed.

That last source was missing, and it is the one that most often decides
a run. A change whose instructions moved with no semantic layer to judge
them produces no finding, no critical failure, no failed expectation and
no ``policy.failures`` entry: the block comes from ``policy_decision``
alone. So a strict run could exit 1, annotate the pull request, and
still write a SARIF file containing zero results — the Security tab
showing nothing while the check was red. G-09 requires every exporter to
consume the same decision object the gate did, and the layers are where
that decision is recorded.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

# Ordering used everywhere a severity needs to be ranked.
SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}


@dataclass(frozen=True)
class ReportItem:
    path: str
    rule_id: str
    severity: str
    message: str
    analysis_type: str = "heuristic"
    line: Optional[int] = None
    end_line: Optional[int] = None
    remediation: Optional[str] = None
    confidence: float = 1.0
    rule_version: str = "1.0.0"
    standard: Optional[str] = None

    def sort_key(self) -> tuple:
        return (
            self.path,
            SEVERITY_RANK.get(self.severity, 3),
            self.rule_id,
            self.line or 0,
            self.message,
        )


@dataclass
class ResourceReport:
    """One resource's outcome within a run."""

    path: str
    status: str = "analyzed"
    passed: bool = True
    direction: Optional[str] = None
    verdict: Optional[str] = None
    gate: Optional[str] = None
    score: Optional[float] = None
    quality_decision: Optional[str] = None
    scored: bool = True
    items: List[ReportItem] = field(default_factory=list)
    messages: List[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "path": self.path,
            "status": self.status,
            "passed": self.passed,
            "direction": self.direction,
            "verdict": self.verdict,
            "gate": self.gate,
            "score": self.score,
            "quality_decision": self.quality_decision,
            "scored": self.scored,
            "messages": list(self.messages),
            "findings": [
                {
                    "rule_id": item.rule_id,
                    "severity": item.severity,
                    "message": item.message,
                    "analysis_type": item.analysis_type,
                    "line": item.line,
                    "end_line": item.end_line,
                    "remediation": item.remediation,
                    "confidence": item.confidence,
                    "rule_version": item.rule_version,
                    "standard": item.standard,
                }
                for item in self.items
            ],
        }


def items_from_result(path: str, result: Dict) -> List[ReportItem]:
    """Flatten one ``review_resource``/``evaluate_change`` payload."""
    items: List[ReportItem] = []
    for finding in result.get("findings", []):
        items.append(
            ReportItem(
                path=path,
                rule_id=finding["rule_id"],
                severity=finding["severity"],
                message=finding["message"],
                analysis_type=finding.get("analysis_type", "schema"),
                line=finding.get("line"),
                end_line=finding.get("end_line"),
                remediation=finding.get("remediation"),
                confidence=finding.get("confidence", 1.0),
                rule_version=finding.get("rule_version", "1.0.0"),
                standard=finding.get("standard"),
            )
        )

    card = result.get("scorecard") or result.get("candidate") or {}
    for failure in card.get("critical_failures", []):
        items.append(
            ReportItem(
                path=path,
                rule_id=failure["id"],
                severity="error",
                message=failure["message"],
                analysis_type="heuristic",
                remediation="Resolve the critical failure; it is non-compensable",
            )
        )
    for metric in card.get("metrics", []):
        if not metric.get("weight"):
            continue
        for message in metric.get("findings", []):
            items.append(
                ReportItem(
                    path=path,
                    rule_id=metric["id"],
                    severity="warning",
                    message=message,
                    analysis_type="heuristic",
                    confidence=0.6,
                )
            )
    for check in result.get("checks", []):
        if not check.get("passed", True):
            items.append(
                ReportItem(
                    path=path,
                    rule_id=f"expectation.{check['id']}",
                    severity="error",
                    message=check["message"],
                    analysis_type="schema",
                    remediation="Update the resource or the declared expectation",
                )
            )
    policy = result.get("policy") or {}
    for failure in policy.get("failures", []):
        items.append(
            ReportItem(
                path=path,
                rule_id=f"policy.{policy.get('name', 'default')}",
                severity="error",
                message=failure,
                analysis_type="schema",
                remediation="Meet the policy floor or select a different policy",
            )
        )
    items.extend(_decision_items(path, result, policy))
    items.extend(_gate_item(path, result, policy, items))
    return sort_items(items)


def _gate_item(
    path: str, result: Dict, policy: Dict, existing: List[ReportItem]
) -> List[ReportItem]:
    """Guarantee a failing gate is visible in the exported artifact.

    The invariant this enforces: **a run whose gate failed never exports
    zero errors.** Without it the artifact and the exit code disagree,
    and the artifact is what a reviewer reads days later.

    The uncovered case was a lexical `degraded` verdict. It fails
    ``fail_on: degraded`` while producing no finding, no critical
    failure, no failed expectation, no ``policy.failures`` entry, and —
    since the lint layer is not required — no decision item either. Every
    other source stayed silent and SARIF came out empty on a red check.

    Only emitted when nothing else already carries an error, so the
    normal case keeps the specific rule id rather than gaining a generic
    second entry beside it.
    """
    from aiharness.summary import gate_decision

    if any(item.severity == "error" for item in existing):
        return []
    decision = gate_decision(result)
    if decision["decision"] != "fail":
        return []
    reasons = decision["reasons"] or [
        f"verdict {result.get('verdict', 'unknown')} fails "
        f"fail_on={decision['fail_on']}"
    ]
    return [
        ReportItem(
            path=path,
            rule_id=f"gate.{policy.get('name', 'default')}",
            severity="error",
            message="; ".join(reasons),
            analysis_type="schema",
            remediation="Resolve the blocking reason or select a different policy",
        )
    ]


def _decision_items(path: str, result: Dict, policy: Dict) -> List[ReportItem]:
    """One item per required layer that failed or could not be assessed.

    Severity tracks what the *selected policy* does about it, because an
    exporter that always reported `error` would make an advisory run look
    like a blocking one, and always reporting `warning` would hide a
    strict refusal. ``on_inconclusive`` is the setting that decides, and
    it travels on the payload.

    Remediation comes from the matching gap's ``resolves_with`` when
    there is one — a reader who sees "no semantic layer assessed this"
    needs to be told a purpose contract, behavioral evidence, or human
    review is what clears it.
    """
    on_inconclusive = policy.get("on_inconclusive", "report")
    remediation_for = {}
    for gap in result.get("gaps") or []:
        layer = str(gap.get("kind", "")).split(".", 1)[0]
        resolves = gap.get("resolves_with") or []
        if layer and resolves:
            remediation_for[layer] = "Resolved by: " + ", ".join(resolves)

    items: List[ReportItem] = []
    for layer in result.get("layers") or []:
        if not layer.get("required"):
            continue
        status = layer.get("status")
        if status == "fail":
            severity = "error"
        elif status == "inconclusive":
            severity = "error" if on_inconclusive == "fail" else "warning"
        else:
            continue
        name = layer.get("layer", "?")
        items.append(
            ReportItem(
                path=path,
                rule_id=f"decision.{name}",
                severity=severity,
                message=f"{name}: {layer.get('detail', status)}",
                analysis_type="schema",
                remediation=remediation_for.get(
                    name, "Supply the evidence this layer requires"
                ),
            )
        )
    return items


def sort_items(items: Iterable[ReportItem]) -> List[ReportItem]:
    return sorted(items, key=lambda item: item.sort_key())


def all_items(resources: Iterable[ResourceReport]) -> List[ReportItem]:
    collected: List[ReportItem] = []
    for resource in resources:
        collected.extend(resource.items)
    return sort_items(collected)
