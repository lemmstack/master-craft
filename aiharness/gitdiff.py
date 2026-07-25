"""Git integration: resolve baseline content and discover changed files.

Only two primitives are needed and both shell out to ``git`` directly,
so the harness works in any checkout (local clone, CI runner) without
extra dependencies.
"""
from __future__ import annotations

import fnmatch
import subprocess
from typing import List, Optional


def _run_git(repo_dir: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", repo_dir, *args],
        capture_output=True,
        text=True,
    )


def git_show(repo_dir: str, ref: str, path: str) -> Optional[str]:
    """Content of ``path`` at ``ref``, or None if the file (or ref) does
    not exist there."""
    proc = _run_git(repo_dir, "show", f"{ref}:{path}")
    if proc.returncode != 0:
        return None
    return proc.stdout


def _matches(path: str, globs: List[str]) -> bool:
    return any(fnmatch.fnmatch(path, g) for g in globs)


def changed_files(repo_dir: str, base_ref: str, globs: List[str]) -> List[str]:
    """Repo-relative paths changed between ``base_ref`` and the working
    tree (tracked changes plus untracked files), filtered to the given
    globs and sorted. Raises RuntimeError for an unresolvable ref."""
    diff = _run_git(repo_dir, "diff", "--name-only", base_ref)
    if diff.returncode != 0:
        raise RuntimeError(
            f"git diff against {base_ref!r} failed: {diff.stderr.strip()}"
        )
    untracked = _run_git(
        repo_dir, "ls-files", "--others", "--exclude-standard"
    )
    candidates = set()
    for out in (diff.stdout, untracked.stdout):
        for line in out.splitlines():
            line = line.strip()
            if line:
                candidates.add(line)
    return sorted(p for p in candidates if _matches(p, globs))

