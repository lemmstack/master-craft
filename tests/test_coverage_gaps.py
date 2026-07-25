"""Targeted tests for edge-case branches: CLI git integration, error
paths, and metric boundary behavior."""
import json
import subprocess

import pytest

from aiharness.cli import main
from aiharness.detect import ResourceType, detect_type, resource_from_text
from aiharness.metrics import (
    analyze_assertions,
    analyze_examples,
    analyze_headings,
    analyze_sentence_length,
)


def _git(repo, *args):
    subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True,
        env={
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
            "HOME": str(repo), "PATH": "/usr/bin:/bin:/usr/local/bin",
        },
    )


CLEAN = "Summarize the document in three bullet points. Never invent facts.\n"
MESSY = "You might possibly summarize things as needed etc. TODO: fix. {{x}}\n"


@pytest.fixture
def git_repo(tmp_path):
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "p.md").write_text(MESSY)
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "baseline")
    return tmp_path


class TestCompareGitBase:
    def test_git_base_baseline_resolved(self, git_repo, capsys):
        (git_repo / "prompts" / "p.md").write_text(CLEAN)
        code = main([
            "compare", str(git_repo / "prompts" / "p.md"),
            "--git-base", "main", "--repo", str(git_repo),
        ])
        assert code == 0
        assert "IMPROVED" in capsys.readouterr().out

    def test_git_base_missing_file_is_usage_error(self, git_repo, capsys):
        new = git_repo / "prompts" / "new.md"
        new.write_text(CLEAN)
        code = main([
            "compare", str(new), "--git-base", "main", "--repo", str(git_repo),
        ])
        assert code == 2
        assert "not found at ref" in capsys.readouterr().err

    def test_fail_on_mixed_flag_accepted(self, git_repo, capsys):
        (git_repo / "prompts" / "p.md").write_text(CLEAN)
        code = main([
            "compare", str(git_repo / "prompts" / "p.md"),
            "--git-base", "main", "--repo", str(git_repo),
            "--fail-on", "mixed",
        ])
        assert code == 0


class TestCliErrorPaths:
    def test_ci_bad_base_ref_is_usage_error(self, git_repo, capsys):
        code = main(["ci", "--base", "no-such-ref", "--repo", str(git_repo)])
        assert code == 2
        assert "error" in capsys.readouterr().err.lower()

    def test_bad_config_json_is_usage_error(self, git_repo, capsys):
        cfg = git_repo / ".aiharness.json"
        cfg.write_text("{broken")
        code = main([
            "analyze", str(git_repo / "prompts" / "p.md"), "--config", str(cfg),
        ])
        assert code == 2
        assert "invalid json" in capsys.readouterr().err.lower()

    def test_prove_nondeterministic_exit_code(self, git_repo, capsys, monkeypatch):
        from aiharness.determinism import DeterminismProof

        monkeypatch.setattr(
            "aiharness.cli.prove_determinism",
            lambda produce, runs: DeterminismProof(
                runs=2, hashes=["a", "b"], deterministic=False
            ),
        )
        code = main(["prove", str(git_repo / "prompts" / "p.md")])
        assert code == 1
        assert "NON-DETERMINISTIC" in capsys.readouterr().out


class TestMetricEdgeCases:
    def test_multiple_h1_headings_penalized(self):
        r = resource_from_text("docs/d.md", "# One\n\ntext\n\n# Two\n\ntext\n")
        result = analyze_headings(r)
        assert result.score < 100.0
        assert any("level-1" in f for f in result.findings)

    def test_document_not_opening_with_h1_penalized(self):
        r = resource_from_text("docs/d.md", "## Sub First\n\ntext\n")
        assert analyze_headings(r).score < 100.0

    def test_long_agent_without_headings_penalized(self):
        body = ("word " * 200).strip() + "."
        r = resource_from_text("agents/a.md", body)
        assert analyze_headings(r).score < 100.0

    def test_sixty_plus_word_sentence_gets_split_finding(self):
        sentence = ("word " * 70).strip() + "."
        r = resource_from_text("prompts/p.txt", sentence)
        result = analyze_sentence_length(r)
        assert any("split" in f for f in result.findings)

    def test_long_resource_without_examples_scores_40(self):
        body = ("Run the step now. " * 100).strip()
        r = resource_from_text("skills/s/SKILL.md", body)
        assert analyze_examples(r).score == 40.0

    def test_zero_assertions_yields_finding(self):
        r = resource_from_text("prompts/p.txt", "Sort the list.")
        result = analyze_assertions(r)
        assert result.findings


class TestDetectEdgeCases:
    def test_root_skill_md_detected(self):
        assert detect_type("SKILL.md", "# S\n") == ResourceType.SKILL


class TestComparisonEdgeCases:
    def test_unknown_candidate_metric_skipped(self):
        from aiharness.comparison import compare_scorecards
        from aiharness.metrics import MetricResult
        from aiharness.scorecard import Scorecard

        base = Scorecard(
            path="p", resource_type="prompt", total=50.0,
            metrics=[MetricResult("m.a", "A", 50.0, 1.0)],
            token_estimate=1, word_count=1,
        )
        cand = Scorecard(
            path="p", resource_type="prompt", total=50.0,
            metrics=[
                MetricResult("m.a", "A", 50.0, 1.0),
                MetricResult("m.new", "New", 10.0, 1.0),
            ],
            token_estimate=1, word_count=1,
        )
        comp = compare_scorecards(base, cand)
        assert [d.id for d in comp.metric_deltas] == ["m.a"]


class TestJudgeEdgeCases:
    def test_non_dict_cache_file_rebuilt(self, tmp_path):
        from aiharness.judge import CachedJudge, JudgeDecision

        cache = tmp_path / "cache.json"
        cache.write_text("[1, 2, 3]")
        judge = CachedJudge(
            lambda b, c, r: JudgeDecision("tie", "even"),
            str(cache),
            provenance={
                "provider": "fixture",
                "model": "scripted-judge",
                "settings": {"temperature": 0},
                "judge_version": "1",
            },
        )
        assert judge.compare("a", "b", "r").winner == "tie"
        assert isinstance(json.loads(cache.read_text()), dict)


class TestReviewEdgeCases:
    def test_flawless_resource_review_has_no_recommendations(self):
        from aiharness.review import render_review
        from aiharness.scorecard import build_scorecard

        perfect = (
            "Summarize the document in exactly three bullet points.\n\n"
            "Never invent facts. Always cite the source line. "
            "Keep each bullet under 20 words. Never add commentary. "
            "Always preserve figures verbatim.\n\n"
            "```text\n- Revenue rose 12% in Q3.\n```\n"
        )
        card = build_scorecard(resource_from_text("prompts/p.md", perfect))
        assert all(m.score == 100.0 for m in card.metrics if m.weight > 0)
        report = render_review(card)
        assert "Nothing actionable" in report


class TestCiEdgeCases:
    def test_new_resource_failing_checks_fails_ci_with_annotation(
        self, git_repo, capsys, monkeypatch
    ):
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
        cfg = git_repo / ".aiharness.json"
        cfg.write_text(json.dumps({
            "resource_globs": ["prompts/**"],
            "resources": {"prompts/new.md": {"must_contain": ["absent phrase"]}},
        }))
        (git_repo / "prompts" / "new.md").write_text(CLEAN)
        code = main(["ci", "--base", "main", "--repo", str(git_repo)])
        out = capsys.readouterr().out
        assert code == 1
        assert "expectation checks FAILED" in out
        assert "::error" in out

    def test_expectation_gate_shown_for_changed_resource(self, git_repo, capsys):
        cfg = git_repo / ".aiharness.json"
        cfg.write_text(json.dumps({
            "resource_globs": ["prompts/**"],
            "resources": {"prompts/p.md": {"must_contain": ["absent phrase"]}},
        }))
        (git_repo / "prompts" / "p.md").write_text(CLEAN)
        code = main(["ci", "--base", "main", "--repo", str(git_repo)])
        out = capsys.readouterr().out
        assert code == 1
        assert "[gate: expectation_failure]" in out


class TestMoreMetricEdgeCases:
    def test_short_frontmatter_description_flagged(self):
        from aiharness.metrics import analyze_frontmatter

        r = resource_from_text(
            "agents/a.md", "---\nname: x\ndescription: too short\n---\nbody\n"
        )
        result = analyze_frontmatter(r)
        assert any("20 characters" in f for f in result.findings)

    def test_please_prefix_counts_as_imperative(self):
        from aiharness.metrics import analyze_imperatives

        r = resource_from_text("prompts/p.txt", "Please summarize the text.")
        assert analyze_imperatives(r).score == 100.0

    def test_external_links_ignored(self):
        from aiharness.metrics import analyze_links

        r = resource_from_text(
            "docs/d.md", "# T\n\nSee [site](https://example.test/page).\n"
        )
        result = analyze_links(r)
        assert result.score == 100.0
        assert result.details["anchors_checked"] == 0
