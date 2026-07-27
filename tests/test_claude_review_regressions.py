"""Regression coverage for the independent Claude Opus audit."""
from __future__ import annotations

import json
from pathlib import Path

from aiharness.detect import ResourceType, load_resource, resource_from_text
from aiharness.frontmatter import parse_frontmatter
from aiharness.metrics import analyze_contradictions, analyze_links
from aiharness.offload import analyze_offloading, validate_script_references
from aiharness.providers import get_adapter
from aiharness.repograph import analyze_repository
from aiharness.scorecard import build_scorecard


def _skill(body: str, description: str = "A sufficiently descriptive routing sentence for this skill.") -> str:
    return f"---\nname: audit-skill\ndescription: {description}\n---\n# Audit skill\n\n{body}\n"


def test_graph_default_relative_root_with_cross_file_link(tmp_path, monkeypatch):
    (tmp_path / "skills/x/references").mkdir(parents=True)
    (tmp_path / "skills/x/SKILL.md").write_text(
        _skill("Read [rollback](references/rollback.md) before reverting a release."),
        encoding="utf-8",
    )
    (tmp_path / "skills/x/references/rollback.md").write_text(
        "# Rollback\n\nUse the recorded release identifier and verify the exact checksum.\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    report = analyze_repository(".", ["skills/**/SKILL.md"])
    assert report.errors == []
    assert report.edges == [("skills/x/SKILL.md", "skills/x/references/rollback.md", None)]


def test_suppression_cannot_restore_validity_or_award_points():
    text = _skill(
        '<!-- aiharness-ignore robustness.placeholders reason="template docs" -->\n'
        "Use TODO as an unresolved operative instruction and report the result clearly."
    )
    card = build_scorecard(resource_from_text("skills/audit-skill/SKILL.md", text))
    metric = next(m for m in card.metrics if m.id == "robustness.placeholders")
    assert card.valid is False
    assert card.valid is False
    assert metric.weight == 0.0
    assert metric.score < 100.0
    assert metric.details["original_score"] == metric.score


def test_multiple_suppressions_exclude_metrics_without_awarding_100():
    suppressed = resource_from_text(
        "prompts/a.md",
        "<!-- aiharness-ignore clarity.hedging reason=\"conditional\" -->\n"
        "<!-- aiharness-ignore clarity.ambiguity reason=\"domain wording\" -->\n"
        "<!-- aiharness-ignore efficiency.filler reason=\"quoted style\" -->\n"
        "# Task\n\nMaybe handle things as appropriate, then really report the exact result.\n",
    )
    card = build_scorecard(suppressed)
    selected = {
        metric.id: metric for metric in card.metrics
        if metric.id in {"clarity.hedging", "clarity.ambiguity", "efficiency.filler"}
    }
    assert all(metric.weight == 0.0 for metric in selected.values())
    assert all(metric.score < 100.0 for metric in selected.values())
    assert all(metric.details["suppressed"] for metric in selected.values())


def test_contradiction_does_not_self_match_or_flag_complementary_scopes():
    same = resource_from_text(
        "prompts/a.md", "Always explain why the words always and never are context dependent."
    )
    complementary = resource_from_text(
        "prompts/a.md",
        "Always use Read before editing text files. Never use Read on binary files.",
    )
    assert analyze_contradictions(same).findings == []
    assert analyze_contradictions(complementary).findings == []


def test_config_metrics_are_uniformly_non_applicable():
    card = build_scorecard(
        resource_from_text(
            ".claude/settings.json",
            '{"hooks": {"ConfigChange": []}}',
        )
    )
    assert card.total == 100
    assert all(metric.weight == 0 for metric in card.metrics)
    assert all(metric.score == 100 for metric in card.metrics)
    assert all(metric.findings == [] for metric in card.metrics)
    assert all(metric.details == {"applicable": False} for metric in card.metrics)


def test_inline_code_link_is_not_operational(tmp_path):
    resource = resource_from_text(
        str(tmp_path / "SKILL.md"),
        _skill("Document link syntax as `[label](missing.md)` and then continue normally."),
    )
    resource.base_dir = str(tmp_path)
    assert analyze_links(resource).findings == []


def test_reference_under_skill_directory_is_reference():
    resource = resource_from_text(
        "skills/deploy/references/rollback.md",
        "# Rollback\n\nDescribe rollback conditions, artifact selection, checksum verification, failure handling, and final reporting steps.\n",
    )
    assert resource.type is ResourceType.REFERENCE
    assert build_scorecard(resource).valid


def test_script_reference_in_explicit_example_section_is_not_executed(tmp_path):
    resource = resource_from_text(
        str(tmp_path / "SKILL.md"),
        _skill("## Example\n\n```bash\npython build_release.py\n```\nVerify the release identifier."),
    )
    resource.base_dir = str(tmp_path)
    assert validate_script_references(resource) == []


def test_frontmatter_block_scalars_and_nested_mapping_support():
    data = parse_frontmatter(
        "name: learn\n"
        "description: |\n"
        "  Learn from a repository.\n"
        "  Preserve important constraints.\n"
        "compatibility: Claude Code\n"
    )
    assert data["description"] == "Learn from a repository.\nPreserve important constraints.\n"
    assert parse_frontmatter("metadata:\n  author: example\n") == {
        "metadata": {"author": "example"}
    }


def test_unknown_provider_field_is_suppressible_warning():
    text = (
        "---\nname: file-reading\n"
        "description: Read files safely while preserving exact content and provenance.\n"
        "future-field: enabled\n---\n# File reading\n\nRead the requested file and report failures.\n"
    )
    adapter, kind = get_adapter(".claude/skills/file-reading/SKILL.md", text)
    findings = adapter.validate(
        ".claude/skills/file-reading/SKILL.md", text, kind
    )
    unknown = [finding for finding in findings if finding.rule_id.endswith("unknown-field")]
    assert unknown
    assert all(finding.severity == "warning" and finding.suppressible for finding in unknown)


def test_padding_cannot_turn_vague_prompt_into_a():
    vague = "# Task\n\nMaybe handle things as appropriate and somehow report relevant parts.\n"
    padding = "\n".join(f"Report neutral checkpoint {index}." for index in range(60))
    base = build_scorecard(resource_from_text("prompts/vague.md", vague))
    padded = build_scorecard(resource_from_text("prompts/vague.md", vague + padding))
    # The letter is gone; the property it stood for is not. Padding a
    # vague prompt with sixty neutral lines must not lift it into the
    # range a reader would treat as clean.
    assert padded.lint_score < 90.0
    assert padded.lint_score <= base.lint_score + 5.0


def test_offload_threshold_one_and_no_script_signal():
    resource = resource_from_text(
        "skills/audit/SKILL.md",
        _skill("Parse the JSON response exactly, then explain any semantic uncertainty."),
    )
    findings = analyze_offloading(resource)
    ids = {finding.rule_id for finding in findings}
    assert "offload.opportunity.deterministic-operation" in ids
    assert "offload.opportunity.no-script-declared" in ids


def test_token_footprint_emits_progressive_disclosure_finding(tmp_path):
    skill = tmp_path / "skills/large/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(_skill("Validate each input.\n" * 1800), encoding="utf-8")
    report = analyze_repository(str(tmp_path), ["skills/**/SKILL.md"])
    ids = {finding.rule_id for finding in report.findings}
    assert "repo.progressive-disclosure.large-unpartitioned-entrypoint" in ids


def test_headline_fixture_tree_exercises_references_hooks_and_scripts():
    root = Path("benchmarks/corpus/integration")
    report = analyze_repository(str(root), ["skills/**/SKILL.md"])
    assert report.edges
    assert report.errors == []
    settings = (root / ".claude/settings.json").read_text(encoding="utf-8")
    adapter, kind = get_adapter(".claude/settings.json", settings)
    assert adapter.validate(".claude/settings.json", settings, kind) == []
    settings_resource = load_resource(str(root / ".claude/settings.json"))
    assert analyze_offloading(settings_resource) == []
    resource = load_resource(str(root / "skills/release/SKILL.md"))
    ids = {finding.rule_id for finding in analyze_offloading(resource)}
    assert "offload.script.missing" not in ids


def test_false_positive_corpus_has_no_f_grade_or_schema_error():
    cases = json.loads(
        Path("benchmarks/false_positive_corpus/cases.json").read_text(encoding="utf-8")
    )
    assert len(cases) >= 10
    assert len({case["content"] for case in cases}) == len(cases)
    assert len({case["category"] for case in cases}) >= 8
    for case in cases:
        resource = resource_from_text(case["path"], case["content"])
        card = build_scorecard(resource)
        assert card.valid is True, case["id"]
        matched = get_adapter(case["path"], case["content"])
        actual_provider = matched[0].provider if matched else "generic"
        assert actual_provider == case["expected_provider"], case["id"]
        if matched:
            adapter, kind = matched
            errors = [
                finding
                for finding in adapter.validate(case["path"], case["content"], kind)
                if finding.severity == "error"
            ]
            assert not errors, (case["id"], [finding.message for finding in errors])
