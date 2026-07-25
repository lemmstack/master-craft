"""Code Climate issue JSON export (GitLab Code Quality).

GitLab reads this format natively via ``artifacts:reports:codequality``
and renders each issue inline on the merge request diff, plus a
"Code Quality" summary of issues introduced and resolved by the branch.

The format is a flat JSON array of issue objects. GitLab requires
``description``, ``fingerprint``, ``severity``, and
``location.path`` with either ``lines.begin`` or ``positions``. The
fingerprint must be stable across runs for the same issue, otherwise
GitLab reports every issue as newly introduced on each pipeline.
"""
from __future__ import annotations

import hashlib
import json
from typing import Iterable, List

from aiharness.report.model import ReportItem, sort_items

# GitLab's accepted severities. The harness has three levels; "error"
# maps to major rather than blocker so that a project can still reserve
# blocker for its own escalations.
_SEVERITY = {"error": "major", "warning": "minor", "info": "info"}


def _fingerprint(item: ReportItem) -> str:
    """Stable identity for an issue across pipeline runs.

    Deliberately excludes the line number: a finding that shifts because
    unrelated lines were inserted above it is the same finding, and
    including the line would make GitLab report it as resolved-and-newly-
    introduced on every reformat.
    """
    payload = "\0".join([item.path, item.rule_id, item.message])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_code_quality(items: Iterable[ReportItem]) -> List[dict]:
    issues: List[dict] = []
    for item in sort_items(items):
        issue = {
            "type": "issue",
            "check_name": item.rule_id,
            "description": item.message,
            "categories": ["Style" if item.analysis_type == "heuristic" else "Bug Risk"],
            "fingerprint": _fingerprint(item),
            "severity": _SEVERITY.get(item.severity, "minor"),
            "location": {
                "path": item.path,
                "lines": {"begin": max(1, int(item.line or 1))},
            },
        }
        if item.remediation:
            issue["content"] = {"body": item.remediation}
        issues.append(issue)
    return issues


def render_code_quality(items: Iterable[ReportItem]) -> str:
    """Serialize findings as a GitLab Code Quality report."""
    return json.dumps(build_code_quality(items), indent=2, sort_keys=True) + "\n"
