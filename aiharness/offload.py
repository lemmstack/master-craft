"""Deterministic-offloading analysis: script declarations and
script-shaped instructions.

Two independent passes:

**Declaration validation** — scripts a resource references (markdown
links or inline code mentioning ``*.sh`` / ``*.py`` paths) must exist,
be executable, carry a shebang, and pass a syntax check (``bash -n`` for
shell, ``compile()`` for Python). A referenced-but-broken script is an
error; hygiene problems are warnings.

**Opportunity detection** — instructions that describe deterministic
operations (parsing, counting, hashing, sorting, schema validation,
renaming, deduplication…) are flagged as *informational* findings
suggesting a script or hook. This is a review prompt with declared
confidence, never a gate: not every imperative belongs in a script.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import List

from aiharness.detect import Resource
from aiharness.findings import Finding, sort_findings
from aiharness.metrics import sentences_of

_SCRIPT_REF_RE = re.compile(
    r"(?:\]\(|`|^|\s)((?:\./|scripts/|hooks/|bin/)?[\w./-]+\.(?:sh|bash|py))(?:\)|`|\s|$)",
    re.MULTILINE,
)

_DETERMINISTIC_OPS = (
    "parse", "count", "sort", "hash", "deduplicate", "dedupe", "validate json",
    "validate yaml", "validate the schema", "schema validation", "rename",
    "canonicalize", "normalize", "checksum", "diff the", "compute the",
    "enumerate", "lint", "format the file", "regex", "tally", "sum the",
)
_OPPORTUNITY_THRESHOLD = 2


def _finding(rule_id, severity, message, path, remediation=None,
             confidence=1.0, analysis_type="repository") -> Finding:
    return Finding(
        rule_id=rule_id,
        severity=severity,
        message=message,
        analysis_type=analysis_type,
        confidence=confidence,
        path=path,
        remediation=remediation,
        suppressible=severity != "error",
    )


def _bash_available() -> bool:
    return shutil.which("bash") is not None


def _check_script_file(script: Path, rel: str, resource_path: str) -> List[Finding]:
    out: List[Finding] = []
    if not script.exists():
        return [
            _finding(
                "offload.script.missing", "error",
                f"referenced script '{rel}' does not exist", resource_path,
                remediation="Create the script or fix the reference",
            )
        ]
    if script.is_dir():
        return [
            _finding(
                "offload.script.is-directory", "error",
                f"referenced script '{rel}' is a directory", resource_path,
            )
        ]
    try:
        text = script.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return [
            _finding(
                "offload.script.not-utf8", "error",
                f"referenced script '{rel}' is not valid UTF-8", resource_path,
            )
        ]
    if not text.startswith("#!"):
        out.append(
            _finding(
                "offload.script.no-shebang", "warning",
                f"script '{rel}' has no shebang line", resource_path,
                remediation="Start the script with e.g. #!/usr/bin/env bash",
            )
        )
    import os

    if not os.access(script, os.X_OK):
        out.append(
            _finding(
                "offload.script.not-executable", "warning",
                f"script '{rel}' is not executable", resource_path,
                remediation=f"chmod +x {rel}",
            )
        )
    if rel.endswith((".sh", ".bash")):
        if _bash_available():
            proc = subprocess.run(
                ["bash", "-n", str(script)], capture_output=True, text=True
            )
            if proc.returncode != 0:
                out.append(
                    _finding(
                        "offload.script.shell-syntax", "error",
                        f"script '{rel}' fails bash -n: "
                        + proc.stderr.strip().splitlines()[-1],
                        resource_path,
                    )
                )
    elif rel.endswith(".py"):
        try:
            compile(text, rel, "exec")
        except SyntaxError as exc:
            out.append(
                _finding(
                    "offload.script.python-syntax", "error",
                    f"script '{rel}' has a Python syntax error: {exc.msg} "
                    f"(line {exc.lineno})",
                    resource_path,
                )
            )
    return out


def validate_script_references(resource: Resource) -> List[Finding]:
    """Validate every script the resource references. Requires the
    resource to have been loaded from disk (base_dir set); in-memory
    text yields no findings, keeping pure-text analysis deterministic."""
    if resource.base_dir is None:
        return []
    findings: List[Finding] = []
    seen: set = set()
    for match in _SCRIPT_REF_RE.findall(resource.body):
        rel = match.strip()
        if not rel or rel in seen or rel.startswith(("http", "/")):
            continue
        seen.add(rel)
        script = (Path(resource.base_dir) / rel)
        try:
            script_resolved = script.resolve()
        except OSError:  # pragma: no cover - pathological filesystem states
            continue
        findings.extend(_check_script_file(script_resolved, rel, resource.path))
    return sort_findings(findings)


def detect_offload_opportunities(resource: Resource) -> List[Finding]:
    """Flag instruction sentences describing deterministic operations
    that could be a script or hook. Informational only, confidence 0.5."""
    findings: List[Finding] = []
    for sentence in sentences_of(resource.body):
        lowered = sentence.lower()
        ops = sorted({op for op in _DETERMINISTIC_OPS if op in lowered})
        if len(ops) >= _OPPORTUNITY_THRESHOLD:
            findings.append(
                _finding(
                    "offload.opportunity.deterministic-operation", "info",
                    "instruction describes deterministic operations "
                    f"({', '.join(ops)}) that may belong in a script or hook: "
                    f"{sentence!r}",
                    resource.path,
                    remediation="Consider a script/hook with a stable exit code "
                    "and machine-readable output, invoked by the resource",
                    confidence=0.5,
                    analysis_type="heuristic",
                )
            )
    return findings


def analyze_offloading(resource: Resource) -> List[Finding]:
    return sort_findings(
        validate_script_references(resource) + detect_offload_opportunities(resource)
    )
