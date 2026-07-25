"""Tests for hardened expectation semantics (review finding 8)."""
import pytest

from aiharness.detect import resource_from_text
from aiharness.expectations import load_config, run_expectation_checks


DOC = """# Guide

## Output Rules

Use plain language.

## Extra

More text.
"""


def run(spec, text=DOC, path="prompts/p.md"):
    return run_expectation_checks(resource_from_text(path, text), spec)


class TestExactSectionMatching:
    def test_exact_section_name_matches(self):
        assert run({"required_sections": ["Output Rules"]})[0].passed

    def test_matching_is_case_insensitive_and_trimmed(self):
        assert run({"required_sections": ["  output rules "]})[0].passed

    def test_substring_of_heading_no_longer_matches(self):
        # "Rules" is a substring of the "Output Rules" heading but not an
        # exact section name — a hard gate must not fuzzy-match.
        assert not run({"required_sections": ["Rules"]})[0].passed

    def test_heading_level_is_irrelevant(self):
        assert run({"required_sections": ["Guide"]})[0].passed


class TestSpecValidation:
    def test_unknown_spec_key_rejected(self):
        with pytest.raises(ValueError, match="unknown expectation key"):
            run({"must_contian": ["typo"]})

    def test_known_keys_accepted(self):
        spec = {
            "type": "prompt",
            "must_contain": ["plain"],
            "must_not_contain": ["lorem"],
            "must_match": ["plain"],
            "must_not_match": ["lorem"],
            "required_sections": ["Guide"],
            "max_tokens": 1000,
            "min_score": 0,
        }
        results = run(spec)
        assert all(c.passed for c in results)

    def test_config_with_unknown_resource_spec_key_rejected(self, tmp_path):
        p = tmp_path / ".aiharness.json"
        p.write_text('{"resources": {"a.md": {"must_contai": ["x"]}}}')
        with pytest.raises(ValueError, match="unknown expectation key"):
            load_config(str(p))

    def test_config_with_unknown_top_level_key_rejected(self, tmp_path):
        p = tmp_path / ".aiharness.json"
        p.write_text('{"resource_glob": ["x/**"]}')
        with pytest.raises(ValueError, match="unknown config key"):
            load_config(str(p))


class TestRegexGuards:
    def test_oversized_pattern_fails_closed(self):
        huge = "(a|b)" * 200
        result = run({"must_match": [huge]})[0]
        assert not result.passed
        assert "too long" in result.message
