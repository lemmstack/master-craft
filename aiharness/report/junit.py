"""JUnit XML export.

Every mainstream CI platform renders JUnit XML: GitLab shows it in the
merge request test widget, GitHub Actions surfaces it through reporter
actions, and Jenkins, CircleCI, Azure DevOps, Bitbucket, and Buildkite
all ingest it directly.

Modelling each resource as a test case is what turns "this gate failed"
into something a pipeline can display per-file, with the failure text
attached, rather than a wall of log output the reader has to scroll.
"""
from __future__ import annotations

from typing import Iterable, List
from xml.etree import ElementTree as ET

from aiharness.report.model import ResourceReport

SUITE_NAME = "aiharness"


def _failure_text(resource: ResourceReport) -> str:
    lines: List[str] = []
    if resource.verdict:
        lines.append(f"verdict: {resource.verdict}")
    if resource.direction:
        lines.append(f"direction: {resource.direction}")
    if resource.gate:
        lines.append(f"gate: {resource.gate}")
    lines.extend(resource.messages)
    for item in resource.items:
        if item.severity != "error":
            continue
        location = f":{item.line}" if item.line else ""
        lines.append(f"[{item.severity}] {item.rule_id}{location} — {item.message}")
    return "\n".join(lines) or "gate failed"


def build_junit(resources: Iterable[ResourceReport]) -> ET.Element:
    entries = list(resources)
    failures = sum(1 for resource in entries if not resource.passed)
    skipped = sum(1 for resource in entries if resource.status == "deleted")
    suite = ET.Element(
        "testsuite",
        {
            "name": SUITE_NAME,
            "tests": str(len(entries)),
            "failures": str(failures),
            "errors": "0",
            "skipped": str(skipped),
            # No time attribute: reports stay byte-identical between runs
            # over identical inputs, which keeps artifacts diffable.
            "time": "0",
        },
    )
    for resource in entries:
        case = ET.SubElement(
            suite,
            "testcase",
            {
                "name": resource.path,
                "classname": f"{SUITE_NAME}.{resource.status}",
                "time": "0",
            },
        )
        if resource.status == "deleted":
            ET.SubElement(case, "skipped", {"message": "resource deleted"})
        elif not resource.passed:
            failure = ET.SubElement(
                case,
                "failure",
                {
                    "message": resource.gate or resource.verdict or "gate failed",
                    "type": resource.gate or "policy",
                },
            )
            failure.text = _failure_text(resource)
    return suite


def render_junit(resources: Iterable[ResourceReport]) -> str:
    """Serialize per-resource outcomes as a JUnit XML test suite."""
    suite = build_junit(resources)
    body = ET.tostring(suite, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n"
