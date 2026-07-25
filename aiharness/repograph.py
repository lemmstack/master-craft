"""Repository-level reference graph analysis.

Builds a typed dependency graph (resource -> linked file) across the
configured resource files and validates properties that no single-file
analysis can see:

- repository containment after canonical path resolution (symlink and
  ``..`` escapes are errors);
- link targets must be readable files, not directories;
- fragments in linked markdown documents must resolve to a heading;
- reference cycles;
- chain depth beyond a configured maximum;
- orphan references (files under reference directories that no resource
  links to);
- duplicated content blocks across files;
- eager vs. transitive token footprint per entrypoint (progressive
  disclosure: a small entrypoint that links out is cheaper at load time
  than one that inlines everything).

Everything is a pure function of the repository tree — deterministic
given identical checkouts.
"""
from __future__ import annotations

import fnmatch
import re
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from aiharness.findings import Finding, sort_findings
from aiharness.metrics import strip_code_fences, token_estimate, words_of

_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)\s]+)\)")
_HEADING_RE = re.compile(r"(?m)^#{1,6}\s+(.+?)\s*$")

REFERENCE_DIR_NAMES = ("references", "reference", "docs", "doc")
DEFAULT_MAX_DEPTH = 3
DUPLICATE_MIN_WORDS = 30


def _slugify(title: str) -> str:
    slug = re.sub(r"[^\w\s-]", "", title.lower())
    return re.sub(r"\s+", "-", slug.strip())


@dataclass
class RepoGraphReport:
    root: str
    nodes: List[str]
    edges: List[Tuple[str, str, Optional[str]]]  # (source, target, fragment)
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
                {"source": s, "target": t, "fragment": frag}
                for s, t, frag in self.edges
            ],
            "findings": [f.as_dict() for f in self.findings],
            "token_footprint": dict(self.token_footprint),
        }


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _resolve_target(
    root: Path, source_rel: str, raw_target: str
) -> Tuple[Optional[Path], Optional[str], Optional[str]]:
    """Resolve a link target to (canonical path, fragment, error).

    External URLs, mailto:, and absolute paths return (None, None, None)
    — they are out of graph scope. Escapes return an error string.
    """
    if "://" in raw_target or raw_target.startswith(("mailto:", "#")):
        return None, None, None
    target_part, _, fragment = raw_target.partition("#")
    target_part = urllib.parse.unquote(target_part)
    if not target_part:
        return None, None, None
    if target_part.startswith(("/", "\\")):
        return None, None, None
    candidate = (root / source_rel).parent / target_part
    try:
        canonical = candidate.resolve()
        canonical_root = root.resolve()
    except OSError:  # pragma: no cover - pathological filesystem states
        return None, None, "target path cannot be resolved"
    if canonical_root not in canonical.parents and canonical != canonical_root:
        return None, None, (
            f"target '{target_part}' resolves outside the repository "
            f"({canonical})"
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
    """Longest simple link chain starting at ``start``."""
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


def analyze_repository(
    root_dir: str,
    resource_globs: List[str],
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> RepoGraphReport:
    root = Path(root_dir)
    findings: List[Finding] = []
    edges: List[Tuple[str, str, Optional[str]]] = []
    adjacency: Dict[str, Set[str]] = {}

    all_files = sorted(
        _rel(root, p)
        for p in root.rglob("*")
        if p.is_file() and ".git" not in p.parts
    )
    nodes = [
        f for f in all_files if any(fnmatch.fnmatch(f, g) for g in resource_globs)
    ]

    heading_cache: Dict[str, Set[str]] = {}

    def headings_of(rel: str) -> Set[str]:
        if rel not in heading_cache:
            try:
                text = (root / rel).read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                heading_cache[rel] = set()
            else:
                heading_cache[rel] = {
                    _slugify(m.group(1)) for m in _HEADING_RE.finditer(text)
                }
        return heading_cache[rel]

    # -- build edges and per-edge findings --------------------------------
    # Traverse transitively: linked markdown documents may link onward,
    # and chain depth / cycles / footprints must see the whole graph.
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
            findings.append(
                _repo_finding(
                    "repo.link.source-not-utf8", "error",
                    "resource is not valid UTF-8", source,
                )
            )
            continue
        for raw_target in _LINK_RE.findall(strip_code_fences(text)):
            canonical, fragment, error = _resolve_target(root, source, raw_target)
            if error is not None:
                findings.append(
                    _repo_finding(
                        "repo.link.escapes-repository", "error",
                        error, source,
                        remediation="Keep linked material inside the repository",
                    )
                )
                continue
            if canonical is None:
                continue
            if not canonical.exists():
                findings.append(
                    _repo_finding(
                        "repo.link.target-missing", "error",
                        f"link target '{raw_target}' does not exist", source,
                    )
                )
                continue
            if canonical.is_dir():
                findings.append(
                    _repo_finding(
                        "repo.link.target-is-directory", "error",
                        f"link target '{raw_target}' is a directory, not a file",
                        source,
                        remediation="Link to a specific file",
                    )
                )
                continue
            target_rel = _rel(root, canonical.resolve())
            edges.append((source, target_rel, fragment))
            adjacency.setdefault(source, set()).add(target_rel)
            if target_rel.endswith(".md") and target_rel not in processed:
                worklist.append(target_rel)
            if fragment and target_rel.endswith(".md"):
                if fragment.lower() not in headings_of(target_rel):
                    findings.append(
                        _repo_finding(
                            "repo.link.fragment-missing", "error",
                            f"fragment '#{fragment}' does not match any heading "
                            f"in '{target_rel}'",
                            source,
                        )
                    )

    # -- graph-level findings ---------------------------------------------
    for cycle in _find_cycles(adjacency):
        findings.append(
            _repo_finding(
                "repo.graph.cycle", "warning",
                "reference cycle: " + " -> ".join(cycle),
                cycle[0],
                remediation="Break the cycle so references form a DAG",
            )
        )

    for source in nodes:
        depth = _chain_depth(adjacency, source)
        if depth > max_depth:
            findings.append(
                _repo_finding(
                    "repo.graph.chain-too-deep", "warning",
                    f"reference chain depth {depth} exceeds maximum {max_depth}",
                    source,
                )
            )

    linked: Set[str] = set()
    for source in nodes:
        linked |= _reachable(adjacency, source)
    for candidate in all_files:
        parts = [p.lower() for p in Path(candidate).parts[:-1]]
        if (
            candidate.endswith(".md")
            and any(p in REFERENCE_DIR_NAMES for p in parts)
            and candidate not in nodes
            and candidate not in linked
        ):
            findings.append(
                _repo_finding(
                    "repo.graph.orphan-reference", "warning",
                    "reference file is not linked from any resource", candidate,
                    remediation="Link it from a resource or remove it",
                )
            )

    # -- duplicated content blocks ----------------------------------------
    # Scan every markdown file in the repository: duplication between an
    # instruction file and an unlinked reference is still duplication.
    scan_targets = sorted(
        set(nodes) | {f for f in all_files if f.endswith(".md")}
    )
    block_owners: Dict[str, List[str]] = {}
    for source in scan_targets:
        try:
            text = (root / source).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for paragraph in strip_code_fences(text).split("\n\n"):
            normalized = " ".join(w.lower() for w in words_of(paragraph))
            if len(normalized.split()) >= DUPLICATE_MIN_WORDS:
                block_owners.setdefault(normalized, [])
                if source not in block_owners[normalized]:
                    block_owners[normalized].append(source)
    for owners in block_owners.values():
        if len(owners) > 1:
            findings.append(
                _repo_finding(
                    "repo.content.duplicated-block", "warning",
                    "a content block of 30+ words is duplicated across: "
                    + ", ".join(sorted(owners)),
                    sorted(owners)[0],
                    remediation="Keep one copy and reference it",
                    confidence=0.9,
                )
            )

    # -- token footprint (progressive disclosure) -------------------------
    footprint: Dict[str, dict] = {}
    for source in nodes:
        try:
            own = token_estimate((root / source).read_text(encoding="utf-8"))
        except (UnicodeDecodeError, OSError):
            continue
        transitive = own
        for reached in sorted(_reachable(adjacency, source)):
            try:
                transitive += token_estimate(
                    (root / reached).read_text(encoding="utf-8")
                )
            except (UnicodeDecodeError, OSError):
                continue
        footprint[source] = {
            "eager_tokens": own,
            "transitive_tokens": transitive,
            "linked_files": len(_reachable(adjacency, source)),
            "estimator": "chars_div_4_approximation",
        }

    return RepoGraphReport(
        root=str(root),
        nodes=nodes,
        edges=sorted(edges, key=lambda e: (e[0], e[1], e[2] or "")),
        findings=sort_findings(findings),
        token_footprint=footprint,
    )
