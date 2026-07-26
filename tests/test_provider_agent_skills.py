"""Open Agent Skills specification adapter tests."""
from aiharness.providers import get_adapter
from aiharness.providers.agent_skills import STANDARD, AgentSkillsAdapter

ADAPTER = AgentSkillsAdapter()
VALID = """---
name: release-audit
description: Validate a release manifest and explain every actionable failure.
license: MIT
compatibility: Requires Python 3.10 or later.
metadata:
  author: quality-team
  version: "2"
allowed-tools: Read Bash
---
# Release audit

Read the manifest, run deterministic validation, and report exact evidence for every failure.
"""


def test_detection_and_valid_nested_metadata():
    assert ADAPTER.detect(".agents/skills/release-audit/SKILL.md", VALID) == "skill"
    assert ADAPTER.validate(
        ".agents/skills/release-audit/SKILL.md", VALID, "skill"
    ) == []
    adapter, kind = get_adapter(".agents/skills/release-audit/SKILL.md", VALID)
    assert adapter.standard == STANDARD
    assert kind == "skill"


def test_missing_and_unparseable_frontmatter_fail():
    missing = ADAPTER.validate(
        "skills/release-audit/SKILL.md", "# Release audit\n", "skill"
    )
    assert missing[0].rule_id == "agent-skills.frontmatter.missing"
    malformed = ADAPTER.validate(
        "skills/release-audit/SKILL.md",
        "---\nname: [broken\n---\nbody\n",
        "skill",
    )
    assert malformed[0].rule_id == "agent-skills.frontmatter.unparseable"


def test_required_fields_and_unknown_field():
    doc = "---\nname: ''\ndescription: 4\nfuture-field: true\n---\nbody\n"
    findings = ADAPTER.validate("skills/release-audit/SKILL.md", doc, "skill")
    ids = {finding.rule_id for finding in findings}
    assert "agent-skills.frontmatter.name-required" in ids
    assert "agent-skills.frontmatter.description-required" in ids
    assert "agent-skills.frontmatter.unknown-field" in ids


def test_name_constraints_and_directory_match():
    long_name = "a" * 65
    doc = VALID.replace("name: release-audit", f"name: {long_name}_bad")
    ids = {
        finding.rule_id
        for finding in ADAPTER.validate(
            "skills/wrong-directory/SKILL.md", doc, "skill"
        )
    }
    assert {
        "agent-skills.frontmatter.name-length",
        "agent-skills.frontmatter.name-format",
        "agent-skills.location.dir-name-mismatch",
    } <= ids


def test_optional_field_types_and_limits():
    doc = """---
name: release-audit
description: PLACEHOLDER
license: [MIT]
compatibility: PLACEHOLDER_COMPAT
metadata:
  count: 2
allowed-tools: [Read, Bash]
---
Body with enough words to exercise every malformed optional field deterministically.
""".replace("PLACEHOLDER\n", "x" * 1025 + "\n").replace(
        "PLACEHOLDER_COMPAT", "y" * 501
    )
    ids = {
        finding.rule_id
        for finding in ADAPTER.validate(
            "skills/release-audit/SKILL.md", doc, "skill"
        )
    }
    assert {
        "agent-skills.frontmatter.description-length",
        "agent-skills.frontmatter.license-type",
        "agent-skills.frontmatter.compatibility-length",
        "agent-skills.frontmatter.metadata-values",
        "agent-skills.frontmatter.allowed-tools-type",
    } <= ids


def test_wrong_optional_container_types():
    doc = VALID.replace(
        "compatibility: Requires Python 3.10 or later.",
        "compatibility: [Python]",
    ).replace(
        "metadata:\n  author: quality-team\n  version: \"2\"",
        "metadata: metadata",
    )
    ids = {
        finding.rule_id
        for finding in ADAPTER.validate(
            ".agents/skills/release-audit/SKILL.md", doc, "skill"
        )
    }
    assert "agent-skills.frontmatter.compatibility-type" in ids
    assert "agent-skills.frontmatter.metadata-type" in ids


def test_empty_compatibility_is_rejected():
    doc = VALID.replace(
        "compatibility: Requires Python 3.10 or later.", "compatibility: ''"
    )
    ids = {
        finding.rule_id
        for finding in ADAPTER.validate(
            ".agents/skills/release-audit/SKILL.md", doc, "skill"
        )
    }
    assert "agent-skills.frontmatter.compatibility-length" in ids
