"""Tests for git baseline resolution (uses real temp git repos)."""
import subprocess

import pytest

from aiharness.gitdiff import changed_files, git_show
from aiharness.expectations import DEFAULT_RESOURCE_GLOBS


def git(repo, *args):
    subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        env={
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
            "HOME": str(repo),
            "PATH": "/usr/bin:/bin:/usr/local/bin",
        },
    )


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-b", "main")
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "a.md").write_text("Summarize the text.\n")
    (tmp_path / "unrelated.py").write_text("x = 1\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "initial")
    return tmp_path


class TestGitShow:
    def test_reads_file_at_ref(self, repo):
        assert git_show(str(repo), "main", "prompts/a.md") == "Summarize the text.\n"

    def test_missing_file_returns_none(self, repo):
        assert git_show(str(repo), "main", "prompts/new.md") is None

    def test_bad_ref_returns_none(self, repo):
        assert git_show(str(repo), "no-such-ref", "prompts/a.md") is None


class TestChangedFiles:
    def test_working_tree_changes_detected(self, repo):
        (repo / "prompts" / "a.md").write_text("Summarize the text in bullets.\n")
        (repo / "prompts" / "b.md").write_text("New prompt.\n")
        (repo / "unrelated.py").write_text("x = 2\n")
        changed = changed_files(str(repo), "main", ["prompts/**"])
        assert changed == ["prompts/a.md", "prompts/b.md"]

    def test_no_changes_gives_empty_list(self, repo):
        assert changed_files(str(repo), "main", ["prompts/**"]) == []

    def test_glob_filter_excludes_non_resources(self, repo):
        (repo / "unrelated.py").write_text("x = 3\n")
        assert changed_files(str(repo), "main", ["prompts/**"]) == []

    def test_bad_ref_raises(self, repo):
        with pytest.raises(RuntimeError):
            changed_files(str(repo), "definitely-not-a-ref", ["prompts/**"])

    def test_default_globs_discover_current_instruction_locations(self, repo):
        paths = [
            repo / "AGENTS.md",
            repo / ".agents" / "skills" / "audit" / "SKILL.md",
            repo / ".claude" / "agents" / "reviewer.md",
            repo / ".claude" / "commands" / "audit.md",
            repo / ".claude" / "settings.json",
            repo / "packages" / "api" / "CLAUDE.md",
        ]
        for path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("changed\n")
        changed = changed_files(str(repo), "main", DEFAULT_RESOURCE_GLOBS)
        assert changed == sorted(str(path.relative_to(repo)) for path in paths)
