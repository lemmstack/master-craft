"""Structured finding model.

Every non-metric defect the harness reports is a Finding with a stable
rule id, severity, confidence, analysis type, and — wherever it can be
determined — an exact source span. This is the machine-readable contract
consumed by CI annotations and orchestrators.

Severities:
- ``error``   — authoritative validation failure; gates validity.
- ``warning`` — high-signal defect or heuristic worth review; never
                gates on its own.
- ``info``    — observation/opportunity; purely advisory.

Analysis types: ``schema`` (authoritative parser/schema validation),
``repository`` (filesystem/graph facts), ``heuristic`` (lexical
heuristics), ``behavioral`` (model-based evaluation).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

SEVERITIES = ("error", "warning", "info")
ANALYSIS_TYPES = ("schema", "repository", "heuristic", "behavioral")


@dataclass
class Finding:
    rule_id: str
    severity: str
    message: str
    analysis_type: str
    confidence: float = 1.0
    path: Optional[str] = None
    line: Optional[int] = None
    end_line: Optional[int] = None
    standard: Optional[str] = None
    remediation: Optional[str] = None
    suppressible: bool = True
    rule_version: str = "1.0.0"

    def __post_init__(self):
        if self.severity not in SEVERITIES:
            raise ValueError(f"severity must be one of {SEVERITIES}")
        if self.analysis_type not in ANALYSIS_TYPES:
            raise ValueError(f"analysis_type must be one of {ANALYSIS_TYPES}")

    def as_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "rule_version": self.rule_version,
            "severity": self.severity,
            "confidence": round(self.confidence, 4),
            "analysis_type": self.analysis_type,
            "message": self.message,
            "path": self.path,
            "line": self.line,
            "end_line": self.end_line,
            "standard": self.standard,
            "remediation": self.remediation,
            "suppressible": self.suppressible,
        }


def errors_in(findings: List[Finding]) -> List[Finding]:
    return [f for f in findings if f.severity == "error"]


def sort_findings(findings: List[Finding]) -> List[Finding]:
    """Stable, deterministic ordering: severity, then rule id, then line."""
    rank = {s: i for i, s in enumerate(SEVERITIES)}
    return sorted(
        findings,
        key=lambda f: (rank[f.severity], f.rule_id, f.line or 0, f.message),
    )

