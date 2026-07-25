"""Deterministic-offloading analysis."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import List

from aiharness.detect import Resource, ResourceType
from aiharness.findings import Finding, sort_findings
from aiharness.jsonutil import DuplicateKeyError, loads_strict
from aiharness.metrics import sentences_of
from aiharness.textregions import declaration_text

_SCRIPT_REF_RE = re.compile(
    r"(?:\]\(|`|^|\s)((?:\./|scripts/|hooks/|bin/)?[\w./-]+\.(?:sh|bash|py))(?:\)|`|\s|$)",
    re.MULTILINE,
)
_DETERMINISTIC_OPS = (
    "parse", "count", "sort", "hash", "deduplicate", "dedupe", "validate json",
    "validate yaml", "validate the schema", "schema validation", "rename",
    "canonicalize", "normalize", "checksum", "diff the", "compute the",
    "enumerate", "lint", "format the file", "regex", "tally", "sum the",
    "compare exact", "check whether", "verify the path", "list files",
)
_OPPORTUNITY_THRESHOLD = 1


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
        return [_finding(
            "offload.script.missing", "error",
            f"referenced script '{rel}' does not exist", resource_path,
            remediation="Create the script or fix the reference",
        )]
    if script.is_dir():
        return [_finding(
            "offload.script.is-directory", "error",
            f"referenced script '{rel}' is a directory", resource_path,
        )]
    try:
        text = script.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return [_finding(
            "offload.script.not-utf8", "error",
            f"referenced script '{rel}' is not valid UTF-8", resource_path,
        )]
    if rel.endswith((".sh", ".bash")):
        if not text.startswith("#!"):
            out.append(_finding(
                "offload.script.no-shebang", "warning",
                f"shell script '{rel}' has no shebang line", resource_path,
                remediation="Start the script with e.g. #!/usr/bin/env bash",
            ))
        if not os.access(script, os.X_OK):
            out.append(_finding(
                "offload.script.not-executable", "warning",
                f"shell script '{rel}' is not executable", resource_path,
                remediation=f"chmod +x {rel}",
            ))
    if rel.endswith((".sh", ".bash")) and _bash_available():
        proc = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        if proc.returncode != 0:
            detail = proc.stderr.strip().splitlines()
            out.append(_finding(
                "offload.script.shell-syntax", "error",
                f"script '{rel}' fails bash -n: " + (detail[-1] if detail else "syntax error"),
                resource_path,
            ))
    elif rel.endswith(".py"):
        try:
            compile(text, rel, "exec")
        except SyntaxError as exc:
            out.append(_finding(
                "offload.script.python-syntax", "error",
                f"script '{rel}' has a Python syntax error: {exc.msg} (line {exc.lineno})",
                resource_path,
            ))
    return out


def script_references(resource: Resource) -> list[str]:
    prose = declaration_text(resource.body)
    return sorted({
        match.strip() for match in _SCRIPT_REF_RE.findall(prose)
        if match.strip() and not match.strip().startswith(("http", "/"))
    })


def validate_script_references(resource: Resource) -> List[Finding]:
    if resource.base_dir is None:
        return []
    findings: List[Finding] = []
    root = Path(resource.base_dir).resolve()
    for rel in script_references(resource):
        script = root / rel
        try:
            script_resolved = script.resolve()
        except OSError:
            continue
        try:
            script_resolved.relative_to(root)
        except ValueError:
            findings.append(_finding(
                "offload.script.escapes-resource", "error",
                f"referenced script '{rel}' resolves outside the resource directory",
                resource.path,
                remediation="Keep executable helpers inside the resource directory",
            ))
            continue
        findings.extend(_check_script_file(script_resolved, rel, resource.path))
    return sort_findings(findings)


def _hook_commands(value):
    if isinstance(value, dict):
        if value.get("type") == "command" and isinstance(
            value.get("command"), str
        ):
            yield value["command"]
        for child in value.values():
            yield from _hook_commands(child)
    elif isinstance(value, list):
        for child in value:
            yield from _hook_commands(child)


def _command_script_tokens(command: str) -> list[str]:
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    return sorted({
        token.strip("'\"(),;")
        for token in tokens
        if token.strip("'\"(),;").lower().endswith((".sh", ".bash", ".py"))
    })


def _project_root_for_settings(resource: Resource) -> Path:
    base = Path(resource.base_dir or ".").resolve()
    for candidate in (base, *base.parents):
        if candidate.name == ".claude":
            return candidate.parent
    return base


def validate_hook_script_references(resource: Resource) -> List[Finding]:
    """Validate concrete scripts invoked by Claude command hooks."""
    if resource.type is not ResourceType.CONFIG or resource.base_dir is None:
        return []
    try:
        data = loads_strict(resource.raw)
    except (json.JSONDecodeError, DuplicateKeyError):
        return []
    if not isinstance(data, dict):
        return []
    project_root = _project_root_for_settings(resource)
    findings: List[Finding] = []
    seen: set[str] = set()
    for command in _hook_commands(data.get("hooks", {})):
        for token in _command_script_tokens(command):
            expanded = token.replace(
                "${CLAUDE_PROJECT_DIR}", str(project_root)
            ).replace("$CLAUDE_PROJECT_DIR", str(project_root))
            path = Path(expanded)
            if not path.is_absolute():
                path = project_root / path
            try:
                resolved = path.resolve()
            except OSError:
                continue
            label = token
            if str(resolved) in seen:
                continue
            seen.add(str(resolved))
            try:
                resolved.relative_to(project_root)
            except ValueError:
                findings.append(_finding(
                    "offload.hook-script.escapes-project", "error",
                    f"hook script '{label}' resolves outside the project",
                    resource.path,
                    remediation="Keep hook scripts inside the project and reference them with $CLAUDE_PROJECT_DIR",
                ))
                continue
            findings.extend(_check_script_file(resolved, label, resource.path))
    return sort_findings(findings)


def detect_offload_opportunities(resource: Resource) -> List[Finding]:
    findings: List[Finding] = []
    opportunities: list[tuple[str, list[str]]] = []
    for sentence in sentences_of(resource.body):
        lowered = sentence.lower()
        ops = sorted({op for op in _DETERMINISTIC_OPS if op in lowered})
        if len(ops) >= _OPPORTUNITY_THRESHOLD:
            opportunities.append((sentence, ops))
            confidence = min(0.85, 0.45 + 0.1 * len(ops))
            findings.append(_finding(
                "offload.opportunity.deterministic-operation", "info",
                "instruction describes deterministic operations "
                f"({', '.join(ops)}) that may belong in a script or hook: {sentence!r}",
                resource.path,
                remediation="Consider a script/hook with a stable exit code and machine-readable output",
                confidence=confidence,
                analysis_type="heuristic",
            ))
    if opportunities and not script_references(resource):
        findings.append(_finding(
            "offload.opportunity.no-script-declared", "warning",
            f"{len(opportunities)} deterministic-operation instruction(s) were detected, but no script is referenced",
            resource.path,
            remediation="Reference a tested script/hook, or document why agent reasoning is required",
            confidence=min(0.9, 0.6 + 0.05 * len(opportunities)),
            analysis_type="heuristic",
        ))
    return sort_findings(findings)


def analyze_offloading(resource: Resource) -> List[Finding]:
    if resource.type is ResourceType.CONFIG:
        return validate_hook_script_references(resource)
    return sort_findings(
        validate_script_references(resource) + detect_offload_opportunities(resource)
    )
