"""Attribution invariants: a change is only blamed for what it changed.

Every property here is about *attribution* rather than about whether the
analyzers are any good. They hold whatever the metrics score, which is
what makes them a check on the harness rather than a restatement of it.
"""
from __future__ import annotations

import subprocess

import pytest

from aiharness.expectations import HarnessConfig, policy_for_path, spec_for_path
from aiharness.gitdiff import changed_files, merge_base, resolve_comparison_base
from aiharness.orchestrator import evaluate_change

AGENT = (
    "---\n"
    "name: reviewer\n"
    "description: Reviews code changes and reports the problems it finds.\n"
    "---\n"
    "\n"
    "# Reviewer\n"
    "\n"
    "You might want to check the diff as appropriate.\n"
    "Possibly review things and various stuff as needed.\n"
    "It is important to basically just review the code properly.\n"
)


def _git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    )


@pytest.fixture()
def diverged_repo(tmp_path):
    """A branch, plus a commit landed on the base branch after the branch
    point — the everyday state of any repository with more than one
    contributor."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Test")
    prompts = repo / "prompts"
    prompts.mkdir()
    (prompts / "mine.md").write_text("# Task\n\nWrite a summary.\n", encoding="utf-8")
    (prompts / "theirs.md").write_text("# Other\n\nDo the other thing.\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")

    _git(repo, "checkout", "-qb", "feature")
    (prompts / "mine.md").write_text(
        "# Task\n\nWrite a summary.\nReturn the result as JSON.\n", encoding="utf-8"
    )
    _git(repo, "commit", "-qam", "my change")

    _git(repo, "checkout", "-q", "main")
    (prompts / "theirs.md").write_text(
        "# Other\n\nDo the other thing.\nAlways verify the output first.\n",
        encoding="utf-8",
    )
    _git(repo, "commit", "-qam", "somebody else's change")
    _git(repo, "checkout", "-q", "feature")
    return repo


class TestBaselineAttribution:
    """The comparison point must be the branch point, not the base tip."""

    GLOBS = ["prompts/**"]

    def test_only_files_this_branch_touched_are_evaluated(self, diverged_repo):
        changed = changed_files(diverged_repo, "main", self.GLOBS)
        assert changed == ["prompts/mine.md"]

    def test_comparing_against_the_tip_blames_the_branch_for_other_work(
        self, diverged_repo
    ):
        """Documents precisely what the default protects against: without
        merge-base resolution, a file this branch never touched shows up
        as changed, with the two revisions swapped."""
        changed = changed_files(
            diverged_repo, "main", self.GLOBS, use_merge_base=False
        )
        assert changed == ["prompts/mine.md", "prompts/theirs.md"]

    def test_resolved_base_is_the_branch_point(self, diverged_repo):
        revision, used = resolve_comparison_base(diverged_repo, "main")
        assert used is True
        assert revision == merge_base(diverged_repo, "main", "HEAD")
        assert revision != merge_base(diverged_repo, "main", "main")

    def test_missing_merge_base_is_reported_not_assumed(self, tmp_path):
        repo = tmp_path / "solo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _git(repo, "config", "user.email", "t@example.com")
        _git(repo, "config", "user.name", "Test")
        (repo / "a.md").write_text("# A\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "one")
        revision, used = resolve_comparison_base(repo, "does-not-exist")
        assert used is False
        assert revision == "does-not-exist"

    def test_paths_needing_quoting_survive(self, tmp_path):
        """git C-quotes unusual paths unless -z is used, and a quoted path
        no longer matches anything on disk."""
        repo = tmp_path / "unicode"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _git(repo, "config", "user.email", "t@example.com")
        _git(repo, "config", "user.name", "Test")
        prompts = repo / "prompts"
        prompts.mkdir()
        (prompts / "café brûlée.md").write_text("# Café\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        _git(repo, "checkout", "-qb", "feature")
        (prompts / "café brûlée.md").write_text("# Café\n\nUpdated.\n", encoding="utf-8")
        _git(repo, "commit", "-qam", "edit")
        assert changed_files(repo, "main", ["prompts/**"]) == [
            "prompts/café brûlée.md"
        ]


class TestSuppressionCannotManufactureImprovement:
    """Suppression excludes a metric from the gate. It must not be able to
    move the improve/degrade signal, or the cheapest way to report an
    improvement is to write a suppression instead of better instructions."""

    SUPPRESSIONS = (
        '\n<!-- aiharness-ignore clarity.ambiguity reason="reviewed" -->\n'
        '<!-- aiharness-ignore clarity.hedging reason="reviewed" -->\n'
        '<!-- aiharness-ignore efficiency.filler reason="reviewed" -->\n'
    )

    def test_adding_only_suppressions_is_not_an_improvement(self):
        result = evaluate_change(
            baseline_text=AGENT,
            candidate_text=AGENT + self.SUPPRESSIONS,
            name="agents/reviewer.md",
        )
        assert result["direction"] == "neutral"
        assert result["unsuppressed_delta"] == 0.0

    def test_the_reported_total_still_reflects_the_active_policy(self):
        """Suppression legitimately changes what the gate measures; the
        payload exposes both numbers so neither view is hidden."""
        result = evaluate_change(
            baseline_text=AGENT,
            candidate_text=AGENT + self.SUPPRESSIONS,
            name="agents/reviewer.md",
        )
        assert result["candidate"]["total"] > result["baseline"]["total"]
        assert (
            result["candidate"]["unsuppressed_total"]
            == result["baseline"]["unsuppressed_total"]
        )

    def test_a_real_repair_alongside_a_suppression_still_reads_as_improved(self):
        repaired = AGENT.replace(
            "You might want to check the diff as appropriate.\n"
            "Possibly review things and various stuff as needed.\n"
            "It is important to basically just review the code properly.\n",
            "Read the diff.\nReport each defect with a file and line reference.\n"
            "Never approve a change that removes a test.\n",
        )
        result = evaluate_change(
            baseline_text=AGENT,
            candidate_text=repaired + self.SUPPRESSIONS,
            name="agents/reviewer.md",
        )
        assert result["direction"] == "improved"
        assert result["unsuppressed_delta"] > 0


class TestPolicySelection:
    """A gate must not weaken as a side effect of adding a broad pattern."""

    def test_most_specific_pattern_wins_over_a_catch_all(self):
        config = HarnessConfig(
            resources={
                "**/*.md": {"policy": "advisory"},
                "agents/*.md": {"policy": "strict"},
            }
        )
        assert policy_for_path(config, "agents/reviewer.md")["name"] == "strict"

    def test_catch_all_still_applies_where_nothing_more_specific_matches(self):
        config = HarnessConfig(
            resources={
                "**/*.md": {"policy": "advisory"},
                "agents/*.md": {"policy": "strict"},
            }
        )
        assert policy_for_path(config, "docs/guide.md")["name"] == "advisory"

    def test_exact_path_beats_every_glob(self):
        config = HarnessConfig(
            resources={
                "agents/*.md": {"policy": "advisory"},
                "agents/reviewer.md": {"policy": "strict"},
            }
        )
        assert spec_for_path(config, "agents/reviewer.md")["policy"] == "strict"

    def test_selection_is_deterministic_across_insertion_orders(self):
        patterns = {
            "**/*.md": {"policy": "advisory"},
            "agents/**/*.md": {"policy": "default"},
            "agents/*.md": {"policy": "strict"},
        }
        forward = HarnessConfig(resources=dict(patterns))
        reversed_config = HarnessConfig(
            resources=dict(reversed(list(patterns.items())))
        )
        assert (
            policy_for_path(forward, "agents/reviewer.md")["name"]
            == policy_for_path(reversed_config, "agents/reviewer.md")["name"]
        )
