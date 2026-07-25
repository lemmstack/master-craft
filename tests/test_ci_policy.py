"""Tests for the CI quality policy on new and changed resources.

Review finding: new resources must not pass CI merely because no
expectation spec matches — they are gated by validity and a score
floor, and a missing spec is called out explicitly.
"""
import json
import subprocess

import pytest

from aiharness.cli import main


CLEAN = "Summarize the document in three bullet points. Never invent facts.\n"


def _git(repo, *args):
    subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True,
        env={
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
            "HOME": str(repo), "PATH": "/usr/bin:/bin:/usr/local/bin",
        },
    )


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "base.md").write_text(CLEAN)
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "baseline")
    return tmp_path


class TestNewResourcePolicy:
    def test_invalid_new_resource_fails_ci_without_any_spec(self, repo, capsys):
        (repo / "prompts" / "new.md").write_text("TODO: write this prompt. {{x}}\n")
        code = main(["ci", "--base", "main", "--repo", str(repo)])
        out = capsys.readouterr().out
        assert code == 1
        assert "INVALID" in out

    def test_low_scoring_new_resource_fails_score_floor(self, repo, capsys):
        weak = (
            "You might possibly want to handle various things appropriately "
            "as needed and update stuff accordingly somehow, and so on etc, "
            "whenever it seems relevant or necessary or appropriate.\n"
        )
        (repo / "prompts" / "new.md").write_text(weak)
        code = main(["ci", "--base", "main", "--repo", str(repo)])
        out = capsys.readouterr().out
        assert code == 1
        assert "below the new-resource floor" in out

    def test_healthy_new_resource_passes_with_missing_spec_warning(self, repo, capsys):
        (repo / "prompts" / "new.md").write_text(CLEAN)
        code = main(["ci", "--base", "main", "--repo", str(repo)])
        out = capsys.readouterr().out
        assert code == 0
        assert "no expectation spec" in out.lower()

    def test_score_floor_configurable(self, repo, capsys):
        (repo / ".aiharness.json").write_text(
            json.dumps({
                "resource_globs": ["prompts/**"],
                "new_resource_min_score": 99.9,
            })
        )
        (repo / "prompts" / "new.md").write_text(CLEAN)
        code = main(["ci", "--base", "main", "--repo", str(repo)])
        assert code == 1

    def test_invalid_changed_resource_fails_via_critical_gate(self, repo, capsys):
        (repo / "prompts" / "base.md").write_text(CLEAN + "TODO: revisit.\n")
        code = main(["ci", "--base", "main", "--repo", str(repo)])
        out = capsys.readouterr().out
        assert code == 1
        assert "critical_failure" in out


class TestFileEdgeCases:
    def test_deleted_resource_is_skipped_with_notice(self, repo, capsys):
        (repo / "prompts" / "base.md").unlink()
        code = main(["ci", "--base", "main", "--repo", str(repo)])
        out = capsys.readouterr().out
        assert code == 0
        assert "deleted" in out.lower()

    def test_non_utf8_resource_is_usage_error_not_crash(self, repo, capsys):
        (repo / "prompts" / "bad.md").write_bytes(b"\xff\xfe\x00bad bytes")
        code = main(["analyze", str(repo / "prompts" / "bad.md")])
        assert code == 2
        assert "utf-8" in capsys.readouterr().err.lower()

    def test_non_utf8_in_ci_fails_that_file(self, repo, capsys):
        (repo / "prompts" / "bad.md").write_bytes(b"\xff\xfe\x00bad bytes")
        code = main(["ci", "--base", "main", "--repo", str(repo)])
        out = capsys.readouterr().out
        assert code == 1
        assert "not valid utf-8" in out.lower()

    def test_non_utf8_changed_file_fails_that_file(self, repo, capsys, monkeypatch):
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
        (repo / "prompts" / "base.md").write_bytes(b"\xff\xfe\x00bad bytes")
        code = main(["ci", "--base", "main", "--repo", str(repo)])
        out = capsys.readouterr().out
        assert code == 1
        assert "not valid utf-8" in out.lower()
        assert "::error" in out

