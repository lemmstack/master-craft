"""End-to-end tests for the aiharness CLI."""
import json
import subprocess

import pytest

from aiharness.cli import main


CLEAN = "Summarize the document in three bullet points. Never invent facts.\n"
MESSY = (
    "You might possibly summarize things appropriately as needed etc.\n"
    "TODO: write instructions. {{tone}}\n"
)


@pytest.fixture
def workspace(tmp_path):
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "clean.md").write_text(CLEAN)
    (prompts / "messy.md").write_text(MESSY)
    return tmp_path


class TestAnalyze:
    def test_markdown_output(self, workspace, capsys):
        code = main(["analyze", str(workspace / "prompts" / "clean.md")])
        out = capsys.readouterr().out
        assert code == 0
        assert "# AI Resource Review" in out

    def test_json_output(self, workspace, capsys):
        code = main(["analyze", str(workspace / "prompts" / "clean.md"), "--json"])
        payload = json.loads(capsys.readouterr().out)
        assert code == 0
        assert payload["scorecard"]["resource_type"] == "prompt"

    def test_missing_file_errors(self, workspace, capsys):
        code = main(["analyze", str(workspace / "nope.md")])
        assert code == 2
        assert "error" in capsys.readouterr().err.lower()

    def test_failing_expectations_exit_1(self, workspace, capsys):
        cfg = workspace / ".aiharness.json"
        cfg.write_text(json.dumps({
            "resources": {"**/clean.md": {"must_contain": ["absent phrase"]}}
        }))
        code = main([
            "analyze", str(workspace / "prompts" / "clean.md"),
            "--config", str(cfg), "--resource-name", "prompts/clean.md",
        ])
        assert code == 1

    def test_valid_but_below_floor_exits_1(self, workspace, capsys):
        weak = workspace / "prompts" / "weak.md"
        weak.write_text(
            "You might possibly handle various things appropriately as needed "
            "and update stuff somehow whenever it seems relevant.\n"
        )
        code = main(["analyze", str(weak)])
        assert code == 1
        assert "Policy Failures" in capsys.readouterr().out

    def test_malformed_config_is_usage_error_not_traceback(
        self, workspace, capsys
    ):
        cfg = workspace / ".aiharness.json"
        cfg.write_text('{"resource_globs": "prompts/**"}')
        code = main(
            [
                "analyze",
                str(workspace / "prompts" / "clean.md"),
                "--config",
                str(cfg),
            ]
        )
        assert code == 2
        assert "resource_globs" in capsys.readouterr().err


class TestCompare:
    def test_improved_exits_0(self, workspace, capsys):
        code = main([
            "compare", str(workspace / "prompts" / "clean.md"),
            "--baseline", str(workspace / "prompts" / "messy.md"),
        ])
        assert code == 0
        assert "IMPROVED" in capsys.readouterr().out

    def test_degraded_exits_1(self, workspace, capsys):
        code = main([
            "compare", str(workspace / "prompts" / "messy.md"),
            "--baseline", str(workspace / "prompts" / "clean.md"),
        ])
        assert code == 1
        assert "DEGRADED" in capsys.readouterr().out

    def test_fail_on_never_overrides_default_policy(self, workspace, capsys):
        code = main([
            "compare", str(workspace / "prompts" / "messy.md"),
            "--baseline", str(workspace / "prompts" / "clean.md"),
            "--fail-on", "never",
        ])
        assert code == 0
        assert "DEGRADED" in capsys.readouterr().out

    def test_json_verdict(self, workspace, capsys):
        code = main([
            "compare", str(workspace / "prompts" / "clean.md"),
            "--baseline", str(workspace / "prompts" / "messy.md"), "--json",
        ])
        payload = json.loads(capsys.readouterr().out)
        assert payload["verdict"] == "improved"
        assert code == 0

    def test_requires_baseline_or_git_base(self, workspace, capsys):
        code = main(["compare", str(workspace / "prompts" / "clean.md")])
        assert code == 2


class TestCheck:
    def test_check_passes(self, workspace, capsys):
        cfg = workspace / ".aiharness.json"
        cfg.write_text(json.dumps({
            "resources": {"**/clean.md": {"must_contain": ["three bullet"]}}
        }))
        code = main([
            "check", str(workspace / "prompts" / "clean.md"), "--config", str(cfg),
        ])
        assert code == 0

    def test_check_fails(self, workspace, capsys):
        cfg = workspace / ".aiharness.json"
        cfg.write_text(json.dumps({
            "resources": {"**/clean.md": {"must_contain": ["absent"]}}
        }))
        code = main([
            "check", str(workspace / "prompts" / "clean.md"), "--config", str(cfg),
        ])
        assert code == 1

    def test_check_without_spec_reports_and_passes(self, workspace, capsys):
        code = main(["check", str(workspace / "prompts" / "clean.md")])
        assert code == 0
        assert "no expectations" in capsys.readouterr().out.lower()


class TestProve:
    def test_prove_reports_deterministic(self, workspace, capsys):
        code = main(["prove", str(workspace / "prompts" / "clean.md"), "--runs", "7"])
        out = capsys.readouterr().out
        assert code == 0
        assert "DETERMINISTIC" in out
        assert "7" in out

    def test_prove_json(self, workspace, capsys):
        code = main(["prove", str(workspace / "prompts" / "clean.md"), "--json"])
        payload = json.loads(capsys.readouterr().out)
        assert payload["deterministic"] is True
        assert len(set(payload["hashes"])) == 1
        assert code == 0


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
def git_workspace(workspace):
    _git(workspace, "init", "-b", "main")
    _git(workspace, "add", ".")
    _git(workspace, "commit", "-m", "baseline")
    return workspace


class TestCi:
    def test_no_changes_passes(self, git_workspace, capsys):
        code = main(["ci", "--base", "main", "--repo", str(git_workspace)])
        assert code == 0
        assert "no changed" in capsys.readouterr().out.lower()

    def test_degrading_change_fails(self, git_workspace, capsys):
        (git_workspace / "prompts" / "clean.md").write_text(MESSY)
        code = main(["ci", "--base", "main", "--repo", str(git_workspace)])
        out = capsys.readouterr().out
        assert code == 1
        assert "degraded" in out.lower()

    def test_improving_change_passes(self, git_workspace, capsys):
        (git_workspace / "prompts" / "messy.md").write_text(CLEAN)
        code = main(["ci", "--base", "main", "--repo", str(git_workspace)])
        assert code == 0
        assert "improved" in capsys.readouterr().out.lower()

    def test_new_resource_gets_review(self, git_workspace, capsys):
        (git_workspace / "prompts" / "brand-new.md").write_text(CLEAN)
        code = main(["ci", "--base", "main", "--repo", str(git_workspace)])
        out = capsys.readouterr().out
        assert code == 0
        assert "new resource" in out.lower()

    def test_github_annotations_emitted(self, git_workspace, capsys, monkeypatch):
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
        (git_workspace / "prompts" / "clean.md").write_text(MESSY)
        code = main(["ci", "--base", "main", "--repo", str(git_workspace)])
        out = capsys.readouterr().out
        assert code == 1
        assert "::error" in out

    def test_step_summary_written(self, git_workspace, capsys, monkeypatch, tmp_path):
        summary = tmp_path / "summary.md"
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
        (git_workspace / "prompts" / "messy.md").write_text(CLEAN)
        main(["ci", "--base", "main", "--repo", str(git_workspace)])
        assert "improved" in summary.read_text().lower()


class TestMainDispatch:
    def test_no_args_shows_usage(self, capsys):
        code = main([])
        assert code == 2

    def test_version(self, capsys):
        with pytest.raises(SystemExit) as exc:
            main(["--version"])
        assert exc.value.code == 0


class TestBrokenPipe:
    """`aiharness behavioral | head` is normal shell usage, not an error.

    Verified in a subprocess rather than in-process: the handler closes
    process stdout, which would tear down pytest's own capture. A real
    pipe that closes early is the thing being tested, so a real pipe is
    what the test uses.
    """

    def test_piping_to_head_does_not_traceback(self):
        """End-to-end: the real command through a pipe that closes early."""
        import subprocess
        import sys

        completed = subprocess.run(
            f"{sys.executable} -m aiharness.cli behavioral "
            "--baseline benchmarks/corpus/agent/baseline.md "
            "--candidate benchmarks/corpus/agent/candidate.md "
            "--tasks benchmarks/corpus/agent/tasks.json "
            "--transcript benchmarks/corpus/agent/transcript.json | head -3",
            shell=True,
            capture_output=True,
            text=True,
        )
        assert "BrokenPipeError" not in completed.stderr
        assert "Traceback" not in completed.stderr
