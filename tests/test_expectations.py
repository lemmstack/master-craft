"""Tests for user-declared expectation (golden) checks."""
from aiharness.detect import resource_from_text
from aiharness.expectations import (
    checks_pass,
    load_config,
    run_expectation_checks,
    spec_for_path,
)


PROMPT = """# Summarizer

Summarize the document in three bullet points.

## Rules

Use plain language. Never invent facts.
"""


def run(spec, text=PROMPT, path="prompts/summarize.md"):
    return run_expectation_checks(resource_from_text(path, text), spec)


class TestChecks:
    def test_must_contain_pass_and_fail(self):
        ok = run({"must_contain": ["three bullet points"]})
        bad = run({"must_contain": ["four bullet points"]})
        assert checks_pass(ok) and ok[0].passed
        assert not checks_pass(bad) and not bad[0].passed
        assert "four bullet points" in bad[0].message

    def test_must_not_contain(self):
        bad = run({"must_not_contain": ["Never invent"]})
        assert not bad[0].passed

    def test_must_match_regex(self):
        ok = run({"must_match": [r"(?im)^## Rules$"]})
        bad = run({"must_match": [r"^## Output$"]})
        assert ok[0].passed
        assert not bad[0].passed

    def test_must_not_match_regex(self):
        bad = run({"must_not_match": [r"(?i)lorem"]}, text=PROMPT + "\nlorem ipsum\n")
        assert not bad[0].passed

    def test_invalid_regex_fails_closed(self):
        bad = run({"must_match": ["("]})
        assert not bad[0].passed
        assert "invalid regex" in bad[0].message

    def test_max_tokens(self):
        ok = run({"max_tokens": 10000})
        bad = run({"max_tokens": 5})
        assert ok[0].passed
        assert not bad[0].passed

    def test_required_sections(self):
        ok = run({"required_sections": ["Rules"]})
        bad = run({"required_sections": ["Output Format"]})
        assert ok[0].passed
        assert not bad[0].passed

    def test_min_score_uses_scorecard(self):
        ok = run({"min_score": 10})
        bad = run(
            {"min_score": 100},
            text=(
                "You might possibly handle the relevant material as appropriate "
                "and report useful details when needed.\n"
            ),
        )
        assert ok[0].passed
        assert not bad[0].passed

    def test_empty_spec_yields_no_checks(self):
        assert run({}) == []

    def test_results_are_deterministic_and_ordered(self):
        spec = {
            "must_contain": ["a", "b"],
            "must_not_contain": ["z"],
            "max_tokens": 50,
        }
        first = [(c.id, c.passed, c.message) for c in run(spec)]
        second = [(c.id, c.passed, c.message) for c in run(spec)]
        assert first == second
        assert [c[0] for c in first] == sorted(c[0] for c in first)


class TestConfig:
    def test_load_config_missing_file_gives_defaults(self, tmp_path):
        cfg = load_config(str(tmp_path / ".aiharness.json"))
        assert cfg.resources == {}
        assert cfg.resource_globs

    def test_load_config_reads_file(self, tmp_path):
        p = tmp_path / ".aiharness.json"
        p.write_text(
            '{"resource_globs": ["prompts/**"], '
            '"resources": {"prompts/*.md": {"must_contain": ["x"]}}}'
        )
        cfg = load_config(str(p))
        assert cfg.resource_globs == ["prompts/**"]
        assert "prompts/*.md" in cfg.resources

    def test_load_config_rejects_bad_json(self, tmp_path):
        p = tmp_path / ".aiharness.json"
        p.write_text("{not json")
        import pytest

        with pytest.raises(ValueError):
            load_config(str(p))

    def test_load_config_rejects_non_object_root(self, tmp_path):
        p = tmp_path / ".aiharness.json"
        p.write_text("[]")
        import pytest

        with pytest.raises(ValueError, match="root must be an object"):
            load_config(str(p))

    def test_spec_for_path_exact_and_glob(self, tmp_path):
        p = tmp_path / ".aiharness.json"
        p.write_text(
            '{"resources": {'
            '"prompts/summarize.md": {"must_contain": ["exact"]}, '
            '"prompts/*.md": {"must_contain": ["glob"]}}}'
        )
        cfg = load_config(str(p))
        exact = spec_for_path(cfg, "prompts/summarize.md")
        globbed = spec_for_path(cfg, "prompts/other.md")
        assert exact == {"must_contain": ["exact"]}
        assert globbed == {"must_contain": ["glob"]}
        assert spec_for_path(cfg, "docs/nope.md") is None
