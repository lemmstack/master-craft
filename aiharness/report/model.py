"""Normalized report items shared by every exporter.

Exporters must not each re-derive what counts as a reportable item, or
the SARIF, Code Quality, and JUnit views of one run would disagree. This
module flattens a harness result into a single ordered list of items and
every exporter renders that list.

Three sources contribute, and all three are represented so a pipeline
artifact is not quietly missing a class of defect:

- structured findings (schema, repository, offload) — already carry rule
  ids, severity, and spans;
- heuristic metric findings — carry the metric id as their rule id, which
  gives them a stable identifier in machine output for the first time;
- policy and expectation failures — the gate decisions themselves, so a
  reader of the artifact can see *why* the run failed, not only what was
  observed.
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
    return sort_items(items)


def sort_items(items: Iterable[ReportItem]) -> List[ReportItem]:
    return sorted(items, key=lambda item: item.sort_key())


def all_items(resources: Iterable[ResourceReport]) -> List[ReportItem]:
    collected: List[ReportItem] = []
    for resource in resources:
        collected.extend(resource.items)
    return sort_items(collected)
