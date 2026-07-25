"""Differential repository-graph analysis.

Repository analysis is otherwise absolute — it reports the state of the
reference tree, so a pre-existing cycle blocks every unrelated change and
a cycle the branch *introduced* looks identical to one it inherited. On
any repository adopting the harness, telling those apart is the whole
question.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from aiharness.cli import main
from aiharness.expectations import DEFAULT_RESOURCE_GLOBS
from aiharness.gitdiff import GitError, temporary_worktree
from aiharness.repograph import analyze_repository, compare_repositories

SKILL = """---
name: deploy
description: Deploy the service safely and repeatably on every release.
---

# Deploy

Read [the rollback guide](references/rollback.md) before deploying.
Always verify that the health check passes.
"""

ROLLBACK = "# Rollback\n\nRun the rollback command and verify the previous version responds.\n"
# Placed under docs/ rather than references/: the default discovery globs
# claim references/, which would make this file a resource in its own right
# instead of an unreferenced one.
ORPHAN = "# Orphan\n\nThis reference is not linked from anywhere in the tree.\n"


def _git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    )


@pytest.fixture()
def repo(tmp_path):
    """A repository that already has a finding before any change is made."""
    root = tmp_path / "repo"
    (root / "skills" / "deploy" / "references").mkdir(parents=True)
    (root / "skills" / "deploy" / "docs").mkdir(parents=True)
    (root / "skills" / "deploy" / "SKILL.md").write_text(SKILL, encoding="utf-8")
    (root / "skills" / "deploy" / "references" / "rollback.md").write_text(
        ROLLBACK, encoding="utf-8"
    )
    (root / "skills" / "deploy" / "docs" / "orphan.md").write_text(
        ORPHAN, encoding="utf-8"
    )
    _git(root.parent, "init", "-q", "-b", "main", str(root))
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "Test")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    return root


def _analyze(path):
    return analyze_repository(str(path), DEFAULT_RESOURCE_GLOBS)


class TestWorktree:
    def test_base_revision_is_materialized_and_cleaned_up(self, repo):
        (repo / "skills" / "deploy" / "SKILL.md").write_text(
            SKILL + "\nA line only the working tree has.\n", encoding="utf-8"
        )
        with temporary_worktree(repo, "HEAD") as tree:
            checked_out = (Path(tree) / "skills/deploy/SKILL.md").read_text(
                encoding="utf-8"
            )
            assert "only the working tree has" not in checked_out
            materialized = Path(tree)
        assert not materialized.exists()

    def test_working_tree_is_untouched(self, repo):
        before = (repo / "skills" / "deploy" / "SKILL.md").read_text(encoding="utf-8")
        with temporary_worktree(repo, "HEAD"):
            pass
        assert (repo / "skills" / "deploy" / "SKILL.md").read_text(
            encoding="utf-8"
        ) == before
        status = subprocess.run(
            ["git", "-C", str(repo), "status", "--porcelain"],
            capture_output=True,
            text=True,
        )
        assert status.stdout.strip() == ""

    def test_unknown_revision_is_an_error(self, repo):
        with pytest.raises(GitError, match="could not check out"):
            with temporary_worktree(repo, "no-such-revision"):
                pass  # pragma: no cover - the context never opens


class TestComparison:
    def test_identical_trees_are_neutral(self, repo):
        report = _analyze(repo)
        diff = compare_repositories(report, report)
        assert diff["direction"] == "neutral"
        assert diff["introduced"] == []
        assert diff["resolved"] == []

    def test_pre_existing_finding_is_not_attributed_to_the_change(self, repo):
        """The orphan reference exists on both sides. It is a real finding
        and `graph` still reports it — but not as something this change
        did."""
        baseline = _analyze(repo)
        assert any(
            f.rule_id == "repo.graph.orphan-reference" for f in baseline.findings
        )
        diff = compare_repositories(baseline, _analyze(repo))
        assert diff["introduced"] == []
        assert diff["direction"] == "neutral"

    def test_introduced_broken_link_is_isolated(self, repo):
        baseline = _analyze(repo)
        (repo / "skills" / "deploy" / "SKILL.md").write_text(
            SKILL + "\nAlso read [the missing guide](references/gone.md).\n",
            encoding="utf-8",
        )
        diff = compare_repositories(baseline, _analyze(repo))
        assert diff["direction"] == "degraded"
        assert diff["introduced_errors"] == ["repo.link.target-missing"]
        assert len(diff["introduced"]) == 1

    def test_resolved_finding_reads_as_improved(self, repo):
        baseline = _analyze(repo)
        (repo / "skills" / "deploy" / "docs" / "orphan.md").unlink()
        diff = compare_repositories(baseline, _analyze(repo))
        assert diff["direction"] == "improved"
        assert "repo.graph.orphan-reference" in {
            finding["rule_id"] for finding in diff["resolved"]
        }

    def test_token_footprint_growth_is_measured(self, repo):
        baseline = _analyze(repo)
        target = repo / "skills" / "deploy" / "SKILL.md"
        target.write_text(SKILL + "\n" + ("Explain the deployment. " * 200), encoding="utf-8")
        diff = compare_repositories(baseline, _analyze(repo))
        delta = diff["token_footprint_deltas"]["skills/deploy/SKILL.md"]
        assert delta["eager_tokens"] > 500
        assert delta["transitive_tokens"] > 500


class TestCli:
    def test_differential_mode_passes_despite_a_pre_existing_finding(self, repo):
        """The adoption case: a repository with existing findings must not
        be permanently red for changes that do not touch them."""
        assert main(["graph", "--repo", str(repo), "--base", "main"]) == 0

    def test_differential_mode_fails_on_an_introduced_error(self, repo, capsys):
        (repo / "skills" / "deploy" / "SKILL.md").write_text(
            SKILL + "\nAlso read [the missing guide](references/gone.md).\n",
            encoding="utf-8",
        )
        assert main(["graph", "--repo", str(repo), "--base", "main"]) == 1
        assert "INTRODUCED ERROR" in capsys.readouterr().out

    def test_json_payload_is_versioned_and_complete(self, repo, capsys):
        main(["graph", "--repo", str(repo), "--base", "main", "--json"])
        document = json.loads(capsys.readouterr().out)
        assert document["kind"] == "graph"
        assert document["schema_version"]
        assert document["direction"] == "neutral"
        assert document["used_merge_base"] is True
        assert "baseline" in document and "candidate" in document

    def test_unknown_base_is_a_usage_error(self, repo, capsys):
        assert main(["graph", "--repo", str(repo), "--base", "nope"]) == 2
        assert "could not check out" in capsys.readouterr().err

    def test_absolute_mode_still_reports_everything(self, repo, capsys):
        main(["graph", "--repo", str(repo), "--json"])
        document = json.loads(capsys.readouterr().out)
        assert any(
            finding["rule_id"] == "repo.graph.orphan-reference"
            for finding in document["findings"]
        )
