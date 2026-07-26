"""Git integration: resolve baseline content and discover changed files.

Only a few primitives are needed and all shell out to ``git`` directly,
so the harness works in any checkout (local clone, GitHub runner, GitLab
runner) without extra dependencies.

Every invocation is hardened for unattended pipeline use: UTF-8 decoding
regardless of runner locale, a wall-clock timeout, and credential prompts
disabled so a misconfigured remote fails fast instead of hanging a job.
"""
from __future__ import annotations

import fnmatch
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from typing import List, Optional, Tuple

GIT_TIMEOUT_SECONDS = 60


class GitError(RuntimeError):
    """A git invocation failed in a way the caller must surface."""


def _git_env() -> dict:
    env = dict(os.environ)
    # An unattended run must never block on a credential or SSH prompt.
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("GIT_ASKPASS", "")
    env.setdefault("GCM_INTERACTIVE", "never")
    return env


def _run_git(repo_dir: str, *args: str) -> subprocess.CompletedProcess:
    """Run git with explicit UTF-8 decoding and a timeout.

    ``text=True`` alone decodes with the runner's locale encoding, which
    mangles UTF-8 content under ``LANG=C``; the harness would then report
    a decode error for a file that is perfectly valid.
    """
    try:
        return subprocess.run(
            ["git", "-C", repo_dir, *args],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            timeout=GIT_TIMEOUT_SECONDS,
            env=_git_env(),
        )
    except subprocess.TimeoutExpired as exc:
        raise GitError(
            f"git {' '.join(args)} timed out after {GIT_TIMEOUT_SECONDS}s"
        ) from exc
    except FileNotFoundError as exc:  # pragma: no cover - environment specific
        raise GitError("git executable not found on PATH") from exc


def git_show(repo_dir: str, ref: str, path: str) -> Optional[str]:
    """Content of ``path`` at ``ref``, or None if the file (or ref) does
    not exist there."""
    proc = _run_git(repo_dir, "show", f"{ref}:{path}")
    if proc.returncode != 0:
        return None
    return proc.stdout


def merge_base(repo_dir: str, base_ref: str, head: str = "HEAD") -> Optional[str]:
    """Best common ancestor of ``base_ref`` and ``head``.

    Returns ``None`` when the two have no common ancestor (unrelated
    histories) or when the clone is too shallow to contain one.
    """
    proc = _run_git(repo_dir, "merge-base", base_ref, head)
    if proc.returncode != 0:
        return None
    revision = proc.stdout.strip()
    return revision or None


def resolve_comparison_base(
    repo_dir: str, base_ref: str, head: str = "HEAD"
) -> Tuple[str, bool]:
    """Resolve the revision a change should actually be measured against.

    A pull request asks "what did *this branch* change?", which is the
    diff since the branch point — ``git diff base...HEAD`` — not the diff
    against the current tip of the base branch. Using the tip makes every
    commit landed on the base branch after the branch point look like part
    of this change, with the two revisions swapped: the base branch's newer
    text becomes the "baseline" and the branch's older text becomes the
    "candidate", so somebody else's improvement is reported as this
    branch's regression.

    Returns ``(revision, used_merge_base)``. When no merge base exists the
    caller still gets a usable ref, and ``used_merge_base`` is False so the
    limitation can be reported rather than silently assumed away.
    """
    base = merge_base(repo_dir, base_ref, head)
    if base is None:
        return base_ref, False
    return base, True


@contextmanager
def temporary_worktree(repo_dir: str, revision: str):
    """Check ``revision`` out into a throwaway worktree.

    Repository-level analysis needs a whole tree on disk, not one file's
    contents, so comparing a repository property between two revisions
    means materializing the base revision somewhere. A detached worktree
    does that without touching the working tree, the index, or the
    checked-out branch, and is removed afterwards even when analysis
    raises.
    """
    parent = tempfile.mkdtemp(prefix="aiharness-base-")
    path = os.path.join(parent, "tree")
    created = _run_git(repo_dir, "worktree", "add", "--detach", path, revision)
    if created.returncode != 0:
        shutil.rmtree(parent, ignore_errors=True)
        raise GitError(
            f"could not check out {revision!r} for comparison: "
            f"{created.stderr.strip()}"
        )
    try:
        yield path
    finally:
        _run_git(repo_dir, "worktree", "remove", "--force", path)
        shutil.rmtree(parent, ignore_errors=True)
        # Leave no bookkeeping behind if the removal above was partial.
        _run_git(repo_dir, "worktree", "prune")


def _matches(path: str, globs: List[str]) -> bool:
    return any(fnmatch.fnmatch(path, g) for g in globs)


def _split_z(output: str) -> List[str]:
    return [entry for entry in output.split("\0") if entry]


def changed_files(
    repo_dir: str,
    base_ref: str,
    globs: List[str],
    use_merge_base: bool = True,
) -> List[str]:
    """Repo-relative paths this working tree changed relative to
    ``base_ref``, filtered to the given globs and sorted.

    By default the comparison point is the merge base of ``base_ref`` and
    ``HEAD``, so unrelated commits landed on the base branch are not
    attributed to this change. Pass ``use_merge_base=False`` to compare
    against the ref itself.

    Includes tracked modifications and untracked files. Raises
    :class:`GitError` for an unresolvable ref.
    """
    revision = base_ref
    if use_merge_base:
        revision, _ = resolve_comparison_base(repo_dir, base_ref)
    # -z keeps paths containing spaces, quotes, or non-ASCII bytes intact;
    # git otherwise C-quotes them and the path no longer matches on disk.
    diff = _run_git(repo_dir, "diff", "--name-only", "-z", revision)
    if diff.returncode != 0:
        raise GitError(
            f"git diff against {revision!r} failed: {diff.stderr.strip()}"
        )
    untracked = _run_git(
        repo_dir, "ls-files", "--others", "--exclude-standard", "-z"
    )
    candidates = set()
    for out in (diff.stdout, untracked.stdout):
        for line in _split_z(out):
            line = line.strip()
            if line:
                candidates.add(line)
    return sorted(p for p in candidates if _matches(p, globs))
