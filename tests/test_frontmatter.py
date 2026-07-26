"""Tests for strict, safe YAML frontmatter parsing."""
import pytest

from aiharness.frontmatter import parse_frontmatter, split_frontmatter


class TestSplitFrontmatter:
    def test_document_without_frontmatter(self):
        fm, body = split_frontmatter("# Title\n\nBody text.\n")
        assert fm is None
        assert body == "# Title\n\nBody text.\n"

    def test_document_with_frontmatter(self):
        text = "---\nname: reviewer\n---\n# Title\n"
        fm, body = split_frontmatter(text)
        assert fm == "name: reviewer"
        assert body == "# Title\n"

    def test_unterminated_frontmatter_is_treated_as_body(self):
        text = "---\nname: reviewer\n# Title\n"
        fm, body = split_frontmatter(text)
        assert fm is None
        assert body == text

    def test_empty_document(self):
        fm, body = split_frontmatter("")
        assert fm is None
        assert body == ""

    def test_frontmatter_requires_first_line(self):
        text = "\n---\nname: x\n---\nbody\n"
        fm, body = split_frontmatter(text)
        assert fm is None

    def test_empty_frontmatter_block(self):
        fm, body = split_frontmatter("---\n---\nbody\n")
        assert fm == ""
        assert body == "body\n"


class TestParseFrontmatter:
    def test_plain_scalars(self):
        data = parse_frontmatter("name: reviewer\ndescription: Reviews code")
        assert data == {"name": "reviewer", "description": "Reviews code"}

    def test_quoted_strings(self):
        data = parse_frontmatter('name: "a: b"\nother: \'c: d\'')
        assert data == {"name": "a: b", "other": "c: d"}

    def test_inline_list(self):
        data = parse_frontmatter("tools: [Read, Grep, Bash]")
        assert data == {"tools": ["Read", "Grep", "Bash"]}

    def test_inline_list_with_quotes_and_spaces(self):
        data = parse_frontmatter('tools: ["Read", \'Web Search\']')
        assert data == {"tools": ["Read", "Web Search"]}

    def test_empty_inline_list(self):
        data = parse_frontmatter("tools: []")
        assert data == {"tools": []}

    def test_block_list(self):
        data = parse_frontmatter("tools:\n  - Read\n  - Grep")
        assert data == {"tools": ["Read", "Grep"]}

    def test_booleans_and_ints(self):
        data = parse_frontmatter("enabled: true\ndisabled: false\ncount: 3")
        assert data == {"enabled": True, "disabled": False, "count": 3}

    def test_empty_value(self):
        data = parse_frontmatter("name:")
        assert data == {"name": None}

    def test_nested_mapping(self):
        data = parse_frontmatter(
            "metadata:\n  author: quality-team\nhooks:\n  PreToolUse: []\n"
        )
        assert data == {
            "metadata": {"author": "quality-team"},
            "hooks": {"PreToolUse": []},
        }

    def test_duplicate_key_raises(self):
        with pytest.raises(ValueError, match="duplicate key"):
            parse_frontmatter("name: first\nname: second\n")

    def test_timestamp_is_kept_as_string(self):
        assert parse_frontmatter("expires: 2026-12-31") == {
            "expires": "2026-12-31"
        }

    def test_non_string_mapping_key_raises(self):
        with pytest.raises(ValueError, match="key must be a string"):
            parse_frontmatter("1: value")

    def test_comments_and_blank_lines_ignored(self):
        data = parse_frontmatter("# a comment\n\nname: x\n")
        assert data == {"name": "x"}

    def test_malformed_line_raises(self):
        with pytest.raises(ValueError):
            parse_frontmatter("not a mapping line")

    def test_block_list_item_without_key_raises(self):
        with pytest.raises(ValueError):
            parse_frontmatter("- orphan item")

    def test_parse_is_deterministic(self):
        text = "name: x\ntools: [A, B]\nenabled: true"
        assert parse_frontmatter(text) == parse_frontmatter(text)
