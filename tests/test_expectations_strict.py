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

    def test_duplicate_config_keys_are_rejected(self, tmp_path):
        p = tmp_path / ".aiharness.json"
        p.write_text('{"neutral_band": 1, "neutral_band": 5}')
        with pytest.raises(ValueError, match="duplicate JSON key 'neutral_band'"):
            load_config(str(p))

    @pytest.mark.parametrize(
        ("payload", "message"),
        [
            ({"resource_globs": "prompts/**"}, "resource_globs"),
            ({"resources": []}, "resources"),
            ({"resources": {"p.md": []}}, "expectation must be an object"),
            (
                {"resources": {"p.md": {"must_contain": "text"}}},
                "list of strings",
            ),
            (
                {"resources": {"p.md": {"max_tokens": True}}},
                "positive integer",
            ),
            (
                {"resources": {"p.md": {"min_score": 101}}},
                "0 through 100",
            ),
            ({"neutral_band": -1}, "neutral_band"),
            ({"new_resource_min_score": "70"}, "0 through 100"),
            ({"policies": []}, "policies"),
            ({"policies": {"x": []}}, "must be an object"),
            (
                {"policies": {"x": {"require_valid": "yes"}}},
                "must be a boolean",
            ),
        ],
    )
    def test_malformed_config_types_fail_closed(self, tmp_path, payload, message):
        import json

        p = tmp_path / ".aiharness.json"
        p.write_text(json.dumps(payload))
        with pytest.raises(ValueError, match=message):
            load_config(str(p))

    def test_direct_invalid_spec_value_fails_closed(self):
        with pytest.raises(ValueError, match="0 through 100"):
            run({"min_score": 101})


class TestRegexGuards:
    def test_oversized_pattern_fails_closed(self):
        huge = "(a|b)" * 200
        result = run({"must_match": [huge]})[0]
        assert not result.passed
        assert "too long" in result.message

    def test_catastrophic_pattern_times_out(self):
        result = run(
            {"must_match": ["(a+)+$"]},
            text="a" * 30_000 + "!",
        )[0]
        assert not result.passed
        assert "safety limit" in result.message
