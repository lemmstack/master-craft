"""Repository-level reference graph and progressive-disclosure analysis."""
from __future__ import annotations

import fnmatch
import re
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from aiharness.detect import ResourceType, load_resource
from aiharness.findings import Finding, sort_findings
from aiharness.metrics import token_estimate, words_of
from aiharness.offload import (
    validate_hook_script_references,
    validate_script_references,
)
from aiharness.textregions import operative_prose

_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)\s]+)\)")
_HEADING_RE = re.compile(r"(?m)^#{1,6}\s+(.+?)\s*$")
REFERENCE_DIR_NAMES = ("references", "reference", "docs", "doc")
DEFAULT_MAX_DEPTH = 3
DUPLICATE_MIN_WORDS = 30
LARGE_ENTRYPOINT_TOKENS = 2500
REFERENCE_SIZE_WARNING = 6000
MAX_REFERENCE_FANOUT = 8


def _slugify(title: str) -> str:
    slug = re.sub(r"[^\w\s-]", "", title.lower())
    return re.sub(r"\s+", "-", slug.strip())


@dataclass
class RepoGraphReport:
    root: str
    nodes: List[str]
    edges: List[Tuple[str, str, Optional[str]]]
    findings: List[Finding] = field(default_factory=list)
    token_footprint: Dict[str, dict] = field(default_factory=dict)

    @property
    def errors(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    def as_dict(self) -> dict:
        return {
            "root": self.root,
            "nodes": list(self.nodes),
            "edges": [
                {"source": source, "target": target, "fragment": fragment}
                for source, target, fragment in self.edges
            ],
            "findings": [f.as_dict() for f in self.findings],
            "token_footprint": dict(self.token_footprint),
        }


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _resolve_target(
    root: Path, source_rel: str, raw_target: str
) -> Tuple[Optional[Path], Optional[str], Optional[str]]:
    if "://" in raw_target or raw_target.startswith(("mailto:", "#")):
        return None, None, None
    target_part, _, fragment = raw_target.partition("#")
    target_part = urllib.parse.unquote(target_part)
    if not target_part or target_part.startswith(("/", "\\")):
        return None, None, None
    candidate = (root / source_rel).parent / target_part
    try:
        canonical = candidate.resolve()
    except OSError:
        return None, None, "target path cannot be resolved"
    if root not in canonical.parents and canonical != root:
        return None, None, (
            f"target '{target_part}' resolves outside the repository ({canonical})"
        )
    return canonical, fragment or None, None


def _repo_finding(rule_id, severity, message, path, remediation=None,
                  confidence=1.0) -> Finding:
    return Finding(
        rule_id=rule_id,
        severity=severity,
        message=message,
        analysis_type="repository",
        confidence=confidence,
        path=path,
        remediation=remediation,
    )


def _find_cycles(adjacency: Dict[str, Set[str]]) -> List[List[str]]:
    cycles: List[List[str]] = []
    state: Dict[str, int] = {}
    stack: List[str] = []

    def visit(node: str):
        state[node] = 1
        stack.append(node)
        for neighbor in sorted(adjacency.get(node, ())):
            if state.get(neighbor, 0) == 1:
                idx = stack.index(neighbor)
                cycles.append(stack[idx:] + [neighbor])
            elif state.get(neighbor, 0) == 0:
                visit(neighbor)
        stack.pop()
        state[node] = 2

    for node in sorted(adjacency):
        if state.get(node, 0) == 0:
            visit(node)
    return cycles


def _chain_depth(adjacency: Dict[str, Set[str]], start: str) -> int:
    best = 0
    seen = {start}

    def walk(node: str, depth: int):
        nonlocal best
        best = max(best, depth)
        for neighbor in sorted(adjacency.get(node, ())):
            if neighbor not in seen:
                seen.add(neighbor)
                walk(neighbor, depth + 1)
                seen.discard(neighbor)

    walk(start, 0)
    return best


def _reachable(adjacency: Dict[str, Set[str]], start: str) -> Set[str]:
    out: Set[str] = set()
    frontier = [start]
    while frontier:
        node = frontier.pop()
        for neighbor in sorted(adjacency.get(node, ())):
            if neighbor not in out:
                out.add(neighbor)
                frontier.append(neighbor)
    return out


def _finding_identity(finding: Finding) -> Tuple[str, str, str]:
    return (finding.rule_id, finding.path or "", finding.message)


def compare_repositories(
    baseline: RepoGraphReport, candidate: RepoGraphReport
) -> dict:
    """Differential view of two repository-graph reports.

    Repository analysis is otherwise absolute: it reports the current
    state of the reference tree, so a cycle or an inflated eager token
    footprint that a change *introduced* is indistinguishable from one it
    inherited. On a repository adopting the harness, that difference is
    the whole question — every pre-existing finding would otherwise block
    every unrelated change.
    """
    baseline_ids = {_finding_identity(f) for f in baseline.findings}
    candidate_ids = {_finding_identity(f) for f in candidate.findings}
    introduced = [
        finding
        for finding in candidate.findings
        if _finding_identity(finding) not in baseline_ids
    ]
    resolved = [
        finding
        for finding in baseline.findings
        if _finding_identity(finding) not in candidate_ids
    ]
    introduced_errors = [f for f in introduced if f.severity == "error"]

    footprint_deltas = {}
    for source, candidate_footprint in sorted(candidate.token_footprint.items()):
        baseline_footprint = baseline.token_footprint.get(source)
        if baseline_footprint is None:
            continue
        eager = (
            candidate_footprint["eager_tokens"] - baseline_footprint["eager_tokens"]
        )
        transitive = (
            candidate_footprint["transitive_tokens"]
            - baseline_footprint["transitive_tokens"]
        )
        if eager or transitive:
            footprint_deltas[source] = {
                "eager_tokens": eager,
                "transitive_tokens": transitive,
                "estimator": "chars_div_4_approximation",
            }

    if introduced_errors:
        direction = "degraded"
    elif introduced:
        direction = "degraded" if not resolved else "mixed"
    elif resolved:
        direction = "improved"
    else:
        direction = "neutral"

    return {
        "direction": direction,
        "introduced": [f.as_dict() for f in sort_findings(introduced)],
        "resolved": [f.as_dict() for f in sort_findings(resolved)],
        "introduced_errors": [f.rule_id for f in sort_findings(introduced_errors)],
        "token_footprint_deltas": footprint_deltas,
        "baseline": baseline.as_dict(),
        "candidate": candidate.as_dict(),
    }


def analyze_repository(
    root_dir: str,
    resource_globs: List[str],
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> RepoGraphReport:
    # Canonicalize once. Mixing a relative root with resolved absolute targets
    # made the documented ``aiharness graph --repo .`` invocation crash.
    root = Path(root_dir).resolve()
    findings: List[Finding] = []
    edges: List[Tuple[str, str, Optional[str]]] = []
    adjacency: Dict[str, Set[str]] = {}

    all_files = sorted(
        _rel(root, path)
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.parts
    )
    nodes = [
        path for path in all_files
        if any(fnmatch.fnmatch(path, pattern) for pattern in resource_globs)
    ]

    # Repository analysis is the full-tree gate that still runs when only a
    # helper script changes. Validate concrete script declarations from every
    # discovered resource so script-only changes cannot bypass CI.
    for source in nodes:
        try:
            resource = load_resource(str(root / source))
        except (UnicodeDecodeError, OSError):
            continue
        resource.path = source
        if resource.type is ResourceType.CONFIG:
            findings.extend(validate_hook_script_references(resource))
        else:
            findings.extend(validate_script_references(resource))

    heading_cache: Dict[str, Set[str]] = {}

    def headings_of(rel: str) -> Set[str]:
        if rel not in heading_cache:
            try:
                text = (root / rel).read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                heading_cache[rel] = set()
            else:
                heading_cache[rel] = {
                    _slugify(match.group(1)) for match in _HEADING_RE.finditer(text)
                }
        return heading_cache[rel]

    worklist = list(nodes)
    processed: Set[str] = set()
    while worklist:
        source = worklist.pop(0)
        if source in processed:
            continue
        processed.add(source)
        try:
            text = (root / source).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            findings.append(_repo_finding(
                "repo.link.source-not-utf8", "error",
                "resource is not valid UTF-8", source,
            ))
            continue
        for raw_target in _LINK_RE.findall(
            operative_prose(text, strip_examples=False)
        ):
            canonical, fragment, error = _resolve_target(root, source, raw_target)
            if error is not None:
                findings.append(_repo_finding(
                    "repo.link.escapes-repository", "error", error, source,
                    remediation="Keep linked material inside the repository",
                ))
                continue
            if canonical is None:
                continue
            if not canonical.exists():
                findings.append(_repo_finding(
                    "repo.link.target-missing", "error",
                    f"link target '{raw_target}' does not exist", source,
                ))
                continue
            if not canonical.is_file():
                findings.append(_repo_finding(
                    "repo.link.target-is-directory", "error",
                    f"link target '{raw_target}' is a directory, not a file", source,
                    remediation="Link to a specific readable file",
                ))
                continue
            target_rel = _rel(root, canonical)
            edges.append((source, target_rel, fragment))
            adjacency.setdefault(source, set()).add(target_rel)
            if target_rel.endswith(".md") and target_rel not in processed:
                worklist.append(target_rel)
            if fragment and target_rel.endswith(".md"):
                if _slugify(urllib.parse.unquote(fragment)) not in headings_of(target_rel):
                    findings.append(_repo_finding(
                        "repo.link.fragment-missing", "error",
                        f"fragment '#{fragment}' does not match any heading in '{target_rel}'",
                        source,
                    ))

    for cycle in _find_cycles(adjacency):
        findings.append(_repo_finding(
            "repo.graph.cycle", "warning",
            "reference cycle: " + " -> ".join(cycle), cycle[0],
            remediation="Break the cycle so references form a DAG",
        ))

    for source in nodes:
        depth = _chain_depth(adjacency, source)
        if depth > max_depth:
            findings.append(_repo_finding(
                "repo.graph.chain-too-deep", "warning",
                f"reference chain depth {depth} exceeds maximum {max_depth}", source,
            ))

    linked: Set[str] = set()
    for source in nodes:
        linked |= _reachable(adjacency, source)
    for candidate in all_files:
        parts = [part.lower() for part in Path(candidate).parts[:-1]]
        if (
            candidate.endswith(".md")
            and any(part in REFERENCE_DIR_NAMES for part in parts)
            and candidate not in nodes
            and candidate not in linked
        ):
            findings.append(_repo_finding(
                "repo.graph.orphan-reference", "warning",
                "reference file is not linked from any resource", candidate,
                remediation="Link it from a resource or remove it",
            ))

    scan_targets = sorted(set(nodes) | {path for path in all_files if path.endswith(".md")})
    block_owners: Dict[str, List[str]] = {}
    for source in scan_targets:
        try:
            text = (root / source).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for paragraph in operative_prose(text, strip_examples=False).split("\n\n"):
            normalized = " ".join(word.lower() for word in words_of(paragraph))
            if len(normalized.split()) >= DUPLICATE_MIN_WORDS:
                block_owners.setdefault(normalized, [])
                if source not in block_owners[normalized]:
                    block_owners[normalized].append(source)
    for owners in block_owners.values():
        if len(owners) > 1:
            findings.append(_repo_finding(
                "repo.content.duplicated-block", "warning",
                "a content block of 30+ words is duplicated across: " + ", ".join(sorted(owners)),
                sorted(owners)[0],
                remediation="Keep one copy and reference it",
                confidence=0.9,
            ))

    footprint: Dict[str, dict] = {}
    for source in nodes:
        try:
            own = token_estimate((root / source).read_text(encoding="utf-8"))
        except (UnicodeDecodeError, OSError):
            continue
        reached_files = sorted(_reachable(adjacency, source))
        transitive = own
        reference_sizes: list[tuple[str, int]] = []
        for reached in reached_files:
            try:
                size = token_estimate((root / reached).read_text(encoding="utf-8"))
            except (UnicodeDecodeError, OSError):
                continue
            transitive += size
            reference_sizes.append((reached, size))
        footprint[source] = {
            "eager_tokens": own,
            "transitive_tokens": transitive,
            "linked_files": len(reached_files),
            "deferred_tokens": max(0, transitive - own),
            "eager_fraction": round(own / transitive, 4) if transitive else 1.0,
            "estimator": "chars_div_4_approximation",
        }

        if own > LARGE_ENTRYPOINT_TOKENS and not reached_files:
            findings.append(_repo_finding(
                "repo.progressive-disclosure.large-unpartitioned-entrypoint", "warning",
                f"entrypoint eagerly loads approximately {own} tokens and has no references",
                source,
                remediation="Move optional detail into focused references with explicit loading triggers",
                confidence=0.9,
            ))
        elif own > LARGE_ENTRYPOINT_TOKENS and own / max(transitive, 1) > 0.8:
            findings.append(_repo_finding(
                "repo.progressive-disclosure.high-eager-fraction", "warning",
                f"entrypoint eagerly loads approximately {own} of {transitive} reachable tokens",
                source,
                remediation="Extract nonessential detail so more context is loaded on demand",
                confidence=0.85,
            ))
        if len(reached_files) > MAX_REFERENCE_FANOUT:
            findings.append(_repo_finding(
                "repo.progressive-disclosure.high-fanout", "warning",
                f"entrypoint reaches {len(reached_files)} files (recommended maximum {MAX_REFERENCE_FANOUT})",
                source,
                remediation="Group references by task and make loading triggers explicit",
                confidence=0.8,
            ))
        for reached, size in reference_sizes:
            if size > REFERENCE_SIZE_WARNING:
                findings.append(_repo_finding(
                    "repo.progressive-disclosure.oversized-reference", "warning",
                    f"reference '{reached}' is approximately {size} tokens",
                    source,
                    remediation="Split the reference into narrower task-focused documents",
                    confidence=0.85,
                ))

    return RepoGraphReport(
        root=str(root),
        nodes=nodes,
        edges=sorted(edges, key=lambda edge: (edge[0], edge[1], edge[2] or "")),
        findings=sort_findings(findings),
        token_footprint=footprint,
    )
