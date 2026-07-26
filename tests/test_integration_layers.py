"""Tests for provider findings, schema gates, policies, and graph CLI."""
import json
import subprocess

import pytest

from aiharness.cli import main
from aiharness.expectations import load_config, policy_for_path
from aiharness.orchestrator import evaluate_change, review_resource

VALID_AGENT = """---
name: code-reviewer
description: Review pull request diffs and report defects with line references.
tools: [Read, Grep]
---
# Code Reviewer

Review the diff line by line. Report each defect with file and line.
"""

# Unknown fields are forward-compatible warnings. A malformed known field is an
# authoritative schema error and therefore the correct gate regression fixture.
BROKEN_AGENT = VALID_AGENT.replace("tools: [Read, Grep]", "tools: 42")


class TestOrchestratorLayers:
    def test_review_reports_provider_and_findings(self):
        result = review_resource(
            text=VALID_AGENT, name=".claude/agents/code-reviewer.md"
        )
        assert result["provider"]["name"] == "claude-code"
        assert result["provider"]["kind"] == "agent"
        assert result["schema_errors"] == []
        assert result["repository_errors"] == []
        assert result["validation_errors"] == []
        assert result["passed"] is True

    def test_review_schema_error_fails_and_renders(self):
        result = review_resource(
            text=BROKEN_AGENT, name=".claude/agents/code-reviewer.md"
        )
        assert any("tools" in rule_id for rule_id in result["schema_errors"])
        assert result["validation_errors"] == result["schema_errors"]
        assert result["passed"] is False
        assert "Structured Findings" in result["report_markdown"]
        assert "tools" in result["report_markdown"]

    def test_generic_resource_labeled_generic(self):
        result = review_resource(
            text="Summarize the document in three bullet points. Never guess.\n",
            name="prompts/p.md",
        )
        assert result["provider"]["name"] == "generic"

    def test_evaluate_change_schema_gate(self):
        result = evaluate_change(
            baseline_text=VALID_AGENT,
            candidate_text=BROKEN_AGENT,
            name=".claude/agents/code-reviewer.md",
        )
        assert result["verdict"] == "degraded"
        assert result["gate"] == "schema_failure"
        assert any("tools" in rule_id for rule_id in result["schema_regressions"])
        assert "DEGRADED" in result["report_markdown"]

    def test_preexisting_schema_error_still_fails_absolute_policy(self):
        result = evaluate_change(
            baseline_text=BROKEN_AGENT,
            candidate_text=BROKEN_AGENT + "\nReport the module name too.\n",
            name=".claude/agents/code-reviewer.md",
        )
        assert result["gate"] != "schema_failure"
        assert result["gate"] == "policy_failure"
        assert result["verdict"] == "degraded"


class TestPolicies:
    def test_builtin_default_policy_used_without_spec(self, tmp_path):
        config = load_config(str(tmp_path / "missing.json"))
        policy = policy_for_path(config, "prompts/p.md")
        assert policy["name"] == "default"
        assert policy["min_score"] == config.new_resource_min_score

    def test_named_policy_resolved(self, tmp_path):
        path = tmp_path / ".aiharness.json"
        path.write_text(json.dumps({
            "resources": {"prompts/*.md": {"policy": "strict"}}
        }))
        config = load_config(str(path))
        policy = policy_for_path(config, "prompts/p.md")
        assert policy["name"] == "strict"
        assert policy["min_score"] == 85.0
        assert policy["fail_on"] == "mixed"

    def test_custom_policy_merges_over_default(self, tmp_path):
        path = tmp_path / ".aiharness.json"
        path.write_text(json.dumps({
            "policies": {"docs-lenient": {"min_score": 40, "fail_on": "never"}},
            "resources": {"docs/*.md": {"policy": "docs-lenient"}},
        }))
        config = load_config(str(path))
        policy = policy_for_path(config, "docs/d.md")
        assert policy["min_score"] == 40
        assert policy["fail_on"] == "never"
        assert policy["require_valid"] is True

    def test_unknown_policy_reference_rejected(self, tmp_path):
        path = tmp_path / ".aiharness.json"
        path.write_text(json.dumps({
            "resources": {"a.md": {"policy": "nonexistent"}}
        }))
        with pytest.raises(ValueError, match="unknown policy"):
            load_config(str(path))

    def test_bad_policy_key_rejected(self, tmp_path):
        path = tmp_path / ".aiharness.json"
        path.write_text(json.dumps({"policies": {"x": {"floor": 10}}}))
        with pytest.raises(ValueError, match="unknown policy key"):
            load_config(str(path))


def _git(repo, *args):
    subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True,
        env={
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
            "HOME": str(repo), "PATH": "/usr/bin:/bin:/usr/local/bin",
        },
    )


class TestPolicyDrivenCi:
    def test_advisory_policy_never_fails_degraded_change(self, tmp_path, capsys):
        (tmp_path / "prompts").mkdir()
        good = "Summarize the document in three bullet points. Never invent facts.\n"
        (tmp_path / "prompts" / "p.md").write_text(good)
        (tmp_path / ".aiharness.json").write_text(json.dumps({
            "resource_globs": ["prompts/**"],
            "resources": {"prompts/*.md": {"policy": "advisory"}},
        }))
        _git(tmp_path, "init", "-b", "main")
        _git(tmp_path, "add", ".")
        _git(tmp_path, "commit", "-m", "base")
        (tmp_path / "prompts" / "p.md").write_text(
            "You might possibly summarize things as needed etc somehow.\n"
        )
        code = main(["ci", "--base", "main", "--repo", str(tmp_path)])
        output = capsys.readouterr().out
        assert "degraded" in output.lower()
        assert code == 0


class TestGraphCommand:
    @pytest.fixture
    def repo(self, tmp_path):
        (tmp_path / "prompts").mkdir()
        (tmp_path / "docs").mkdir()
        (tmp_path / "prompts" / "p.md").write_text(
            "Summarize. See [guide](../docs/guide.md).\n"
        )
        (tmp_path / "docs" / "guide.md").write_text("# Guide\n\nBe concise.\n")
        (tmp_path / ".aiharness.json").write_text(
            json.dumps({"resource_globs": ["prompts/**"]})
        )
        return tmp_path

    def test_graph_clean_exits_0(self, repo, capsys):
        code = main(["graph", "--repo", str(repo)])
        output = capsys.readouterr().out
        assert code == 0
        assert "1 resource(s)" in output
        assert "transitive" in output

    def test_graph_broken_link_exits_1(self, repo, capsys):
        (repo / "prompts" / "p.md").write_text("See [gone](./missing.md).\n")
        code = main(["graph", "--repo", str(repo)])
        output = capsys.readouterr().out
        assert code == 1
        assert "repo.link.target-missing" in output

    def test_graph_json(self, repo, capsys):
        code = main(["graph", "--repo", str(repo), "--json"])
        payload = json.loads(capsys.readouterr().out)
        assert code == 0
        assert payload["nodes"] == ["prompts/p.md"]
