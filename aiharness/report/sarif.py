"""SARIF 2.1.0 export.

SARIF is the OASIS interchange format for static-analysis results. It is
what GitHub code scanning ingests to render findings inline on a pull
request, what Azure DevOps and several IDEs read, and what a
platform-agnostic orchestrator can consume without knowing anything
about this tool.

Emitting SARIF is how the harness surfaces findings on GitHub *without*
any GitHub-specific code in the analysis path: the workflow uploads the
file and the platform does the rest.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List

from aiharness import __version__
from aiharness.report.model import ReportItem, sort_items

SARIF_VERSION = "2.1.0"
SARIF_SCHEMA = (
    "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/main/sarif-2.1/"
    "schema/sarif-schema-2.1.0.json"
)

# SARIF levels are a fixed vocabulary; map the harness severities onto it.
_LEVELS = {"error": "error", "warning": "warning", "info": "note"}


def _rule_descriptor(item: ReportItem) -> dict:
    descriptor: Dict[str, Any] = {
        "id": item.rule_id,
        "name": item.rule_id,
        "shortDescription": {"text": item.rule_id},
        "defaultConfiguration": {"level": _LEVELS.get(item.severity, "warning")},
        "properties": {
            "analysisType": item.analysis_type,
            "ruleVersion": item.rule_version,
        },
    }
    if item.standard:
        descriptor["properties"]["standard"] = item.standard
    if item.remediation:
        descriptor["help"] = {"text": item.remediation}
    return descriptor


def _region(item: ReportItem) -> dict:
    if item.line is None:
        return {}
    region = {"startLine": max(1, int(item.line))}
    if item.end_line is not None and item.end_line >= item.line:
        region["endLine"] = int(item.end_line)
    return region


def _result(item: ReportItem) -> Dict[str, Any]:
    location: Dict[str, Any] = {
        "physicalLocation": {
            "artifactLocation": {"uri": item.path, "uriBaseId": "%SRCROOT%"},
        }
    }
    region = _region(item)
    if region:
        location["physicalLocation"]["region"] = region
    result: Dict[str, Any] = {
        "ruleId": item.rule_id,
        "level": _LEVELS.get(item.severity, "warning"),
        "message": {"text": item.message},
        "locations": [location],
        "properties": {
            "analysisType": item.analysis_type,
            "confidence": round(float(item.confidence), 4),
        },
    }
    if item.remediation:
        result["properties"]["remediation"] = item.remediation
    return result


def build_sarif(items: Iterable[ReportItem]) -> dict:
    ordered: List[ReportItem] = sort_items(items)
    rules: Dict[str, dict] = {}
    for item in ordered:
        rules.setdefault(item.rule_id, _rule_descriptor(item))
    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "aiharness",
                        "version": __version__,
                        "informationUri": "https://github.com/lemmstack/master-craft",
                        "rules": [rules[key] for key in sorted(rules)],
                    }
                },
                "results": [_result(item) for item in ordered],
                "columnKind": "unicodeCodePoints",
            }
        ],
    }


def render_sarif(items: Iterable[ReportItem]) -> str:
    """Serialize findings as a SARIF 2.1.0 document.

    Output is sorted and free of timestamps, so two runs over identical
    inputs produce byte-identical SARIF and the artifact can be diffed.
    """
    return json.dumps(build_sarif(items), indent=2, sort_keys=True) + "\n"
