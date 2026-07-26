"""Tests for repository-level reference graph analysis."""
import os

import pytest

from aiharness.repograph import analyze_repository

GLOBS = ["prompts/**", "agents/**/*.md"]


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "prompts").mkdir()
    (tmp_path / "docs").mkdir()
    (tmp_path / "prompts" / "main.md").write_text(
        "Summarize the document.\n\nSee [style guide](../docs/style.md) "
        "and [rules](../docs/style.md#rules).\n"
    )
    (tmp_path / "docs" / "style.md").write_text(
        "# Style Guide\n\n## Rules\n\nUse plain language at all times.\n"
    )
    return tmp_path


class TestGraphConstruction:
    def test_nodes_and_edges(self, repo):
        report = analyze_repository(str(repo), GLOBS)
        assert report.nodes == ["prompts/main.md"]
        targets = {t for _, t, _ in report.edges}
        assert targets == {"docs/style.md"}

    def test_clean_repo_has_no_errors(self, repo):
        report = analyze_repository(str(repo), GLOBS)
        assert report.errors == []

    def test_as_dict_is_json_shaped(self, repo):
        d = analyze_repository(str(repo), GLOBS).as_dict()
        assert d["nodes"] and d["edges"] and "token_footprint" in d


class TestLinkIntegrity:
    def test_missing_target_is_error(self, repo):
        (repo / "prompts" / "main.md").write_text("See [gone](./nothing.md).\n")
        report = analyze_repository(str(repo), GLOBS)
        assert any(f.rule_id == "repo.link.target-missing" for f in report.errors)

    def test_directory_target_is_error(self, repo):
        (repo / "prompts" / "main.md").write_text("See [docs](../docs).\n")
        report = analyze_repository(str(repo), GLOBS)
        assert any(f.rule_id == "repo.link.target-is-directory" for f in report.errors)

    def test_escape_via_dotdot_is_error(self, repo):
        (repo / "prompts" / "main.md").write_text("See [pw](../../outside.md).\n")
        report = analyze_repository(str(repo), GLOBS)
        assert any(f.rule_id == "repo.link.escapes-repository" for f in report.errors)

    def test_symlink_escape_is_error(self, repo, tmp_path_factory):
        outside = tmp_path_factory.mktemp("outside")
        (outside / "secret.md").write_text("# Secret\n")
        os.symlink(outside / "secret.md", repo / "docs" / "leak.md")
        (repo / "prompts" / "main.md").write_text("See [leak](../docs/leak.md).\n")
        report = analyze_repository(str(repo), GLOBS)
        assert any(f.rule_id == "repo.link.escapes-repository" for f in report.errors)

    def test_missing_fragment_in_target_is_error(self, repo):
        (repo / "prompts" / "main.md").write_text(
            "See [rules](../docs/style.md#nonexistent).\n"
        )
        report = analyze_repository(str(repo), GLOBS)
        assert any(f.rule_id == "repo.link.fragment-missing" for f in report.errors)

    def test_url_encoded_paths_are_normalized(self, repo):
        (repo / "docs" / "my file.md").write_text("# My File\n")
        (repo / "prompts" / "main.md").write_text("See [f](../docs/my%20file.md).\n")
        report = analyze_repository(str(repo), GLOBS)
        assert report.errors == []

    def test_external_urls_ignored(self, repo):
        (repo / "prompts" / "main.md").write_text(
            "See [site](https://example.test/page) and [mail](mailto:a@b.c).\n"
        )
        assert analyze_repository(str(repo), GLOBS).errors == []


class TestGraphProperties:
    def test_referenced_script_syntax_is_repository_gated(self, tmp_path):
        skill = tmp_path / "skills" / "release" / "SKILL.md"
        script = skill.parent / "scripts" / "validate.py"
        script.parent.mkdir(parents=True)
        skill.write_text(
            "---\n"
            "name: release\n"
            "description: Validate release inputs with the bundled checker.\n"
            "---\n"
            "Run `scripts/validate.py`, stop on failure, and report exact evidence.\n"
        )
        script.write_text("def broken(:\n")
        report = analyze_repository(
            str(tmp_path), ["skills/**/SKILL.md"]
        )
        assert any(
            finding.rule_id == "offload.script.python-syntax"
            for finding in report.errors
        )

    def test_cycle_detected(self, repo):
        (repo / "prompts" / "a.md").write_text("See [b](./b.md).\n")
        (repo / "prompts" / "b.md").write_text("See [a](./a.md).\n")
        report = analyze_repository(str(repo), GLOBS)
        assert any(f.rule_id == "repo.graph.cycle" for f in report.findings)

    def test_deep_chain_flagged(self, repo):
        for i in range(5):
            (repo / "docs" / f"d{i}.md").write_text(f"# D{i}\n\n[next](./d{i+1}.md)\n")
        (repo / "docs" / "d5.md").write_text("# D5\n\nEnd.\n")
        (repo / "prompts" / "main.md").write_text("[start](../docs/d0.md)\n")
        report = analyze_repository(str(repo), GLOBS, max_depth=3)
        assert any(f.rule_id == "repo.graph.chain-too-deep" for f in report.findings)

    def test_orphan_reference_flagged(self, repo):
        (repo / "docs" / "unused.md").write_text("# Unused\n\nNobody links here.\n")
        report = analyze_repository(str(repo), GLOBS)
        orphans = [
            f for f in report.findings if f.rule_id == "repo.graph.orphan-reference"
        ]
        assert orphans and orphans[0].path == "docs/unused.md"

    def test_linked_reference_is_not_orphan(self, repo):
        report = analyze_repository(str(repo), GLOBS)
        assert not any(
            f.rule_id == "repo.graph.orphan-reference" and f.path == "docs/style.md"
            for f in report.findings
        )

    def test_duplicated_block_flagged(self, repo):
        block = ("All deployment steps must be verified against the health "
                 "endpoint before reporting success to the operator. " * 2)
        (repo / "prompts" / "main.md").write_text("Intro.\n\n" + block + "\n")
        (repo / "docs" / "style.md").write_text("# Style Guide\n\n" + block + "\n")
        report = analyze_repository(str(repo), GLOBS)
        assert any(
            f.rule_id == "repo.content.duplicated-block" for f in report.findings
        )


class TestTokenFootprint:
    def test_footprint_reports_eager_and_transitive(self, repo):
        report = analyze_repository(str(repo), GLOBS)
        fp = report.token_footprint["prompts/main.md"]
        assert fp["transitive_tokens"] > fp["eager_tokens"] > 0
        assert fp["linked_files"] == 1
        assert fp["estimator"] == "chars_div_4_approximation"

    def test_deterministic(self, repo):
        a = analyze_repository(str(repo), GLOBS).as_dict()
        b = analyze_repository(str(repo), GLOBS).as_dict()
        assert a == b
