"""Tests for script validation and deterministic-offload opportunity detection."""
import stat

from aiharness.detect import load_resource, resource_from_text
from aiharness.offload import (
    analyze_offloading,
    detect_offload_opportunities,
    validate_script_references,
)


def make_skill(tmp_path, body, scripts=None):
    skill_dir = tmp_path / "skills" / "deploy"
    skill_dir.mkdir(parents=True)
    for rel, content, executable in scripts or []:
        script = skill_dir / rel
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(content)
        if executable:
            script.chmod(script.stat().st_mode | stat.S_IXUSR)
    path = skill_dir / "SKILL.md"
    path.write_text(body)
    return load_resource(str(path))


GOOD_SCRIPT = "#!/usr/bin/env bash\nset -euo pipefail\necho ok\n"


class TestScriptValidation:
    def test_healthy_script_reference_is_clean(self, tmp_path):
        resource = make_skill(
            tmp_path,
            "Run [deploy](scripts/deploy.sh) to ship.\n",
            scripts=[("scripts/deploy.sh", GOOD_SCRIPT, True)],
        )
        assert validate_script_references(resource) == []

    def test_missing_script_is_error(self, tmp_path):
        resource = make_skill(tmp_path, "Run `scripts/gone.sh` to ship.\n")
        findings = validate_script_references(resource)
        assert findings[0].rule_id == "offload.script.missing"
        assert findings[0].severity == "error"

    def test_shell_syntax_error_detected(self, tmp_path):
        bad = "#!/usr/bin/env bash\nif [ true; then echo hi\n"
        resource = make_skill(
            tmp_path,
            "Run `scripts/broken.sh` now.\n",
            scripts=[("scripts/broken.sh", bad, True)],
        )
        assert any(
            finding.rule_id == "offload.script.shell-syntax"
            for finding in validate_script_references(resource)
        )

    def test_python_syntax_error_detected(self, tmp_path):
        resource = make_skill(
            tmp_path,
            "Run `scripts/calc.py` now.\n",
            scripts=[("scripts/calc.py", "#!/usr/bin/env python3\ndef f(:\n", True)],
        )
        assert any(
            finding.rule_id == "offload.script.python-syntax"
            for finding in validate_script_references(resource)
        )

    def test_missing_shebang_and_exec_bit_are_warnings(self, tmp_path):
        resource = make_skill(
            tmp_path,
            "Run `scripts/plain.sh` now.\n",
            scripts=[("scripts/plain.sh", "echo hi\n", False)],
        )
        ids = {
            finding.rule_id: finding.severity
            for finding in validate_script_references(resource)
        }
        assert ids.get("offload.script.no-shebang") == "warning"
        assert ids.get("offload.script.not-executable") == "warning"

    def test_in_memory_text_yields_no_findings(self):
        resource = resource_from_text("skills/s/SKILL.md", "Run `scripts/x.sh` now.\n")
        assert validate_script_references(resource) == []

    def test_fenced_example_is_not_a_declaration(self, tmp_path):
        resource = make_skill(
            tmp_path,
            "Example:\n```bash\n./scripts/not-real.sh\n```\nContinue the analysis.\n",
        )
        assert validate_script_references(resource) == []


class TestOpportunityDetection:
    def test_deterministic_instruction_emits_info_and_no_script_warning(self):
        resource = resource_from_text(
            "prompts/p.md",
            "Parse the changelog and count the entries per release, then sort them by date.\n",
        )
        findings = detect_offload_opportunities(resource)
        by_id = {finding.rule_id: finding for finding in findings}
        assert by_id["offload.opportunity.deterministic-operation"].severity == "info"
        assert by_id["offload.opportunity.deterministic-operation"].confidence > 0.5
        assert by_id["offload.opportunity.no-script-declared"].severity == "warning"

    def test_ordinary_instruction_not_flagged(self):
        resource = resource_from_text(
            "prompts/p.md", "Summarize the document in three bullet points.\n"
        )
        assert detect_offload_opportunities(resource) == []

    def test_single_strong_operation_is_flagged(self):
        resource = resource_from_text("prompts/p.md", "Sort the bullet list.\n")
        ids = {finding.rule_id for finding in detect_offload_opportunities(resource)}
        assert "offload.opportunity.deterministic-operation" in ids
        assert "offload.opportunity.no-script-declared" in ids


class TestCombined:
    def test_analyze_offloading_merges_and_sorts(self, tmp_path):
        resource = make_skill(
            tmp_path,
            "Run `scripts/gone.sh`. Parse the manifest and count the files.\n",
        )
        findings = analyze_offloading(resource)
        severities = [finding.severity for finding in findings]
        assert severities == sorted(
            severities, key=lambda severity: ["error", "warning", "info"].index(severity)
        )
        assert any(finding.rule_id == "offload.script.missing" for finding in findings)
        assert any(
            finding.rule_id == "offload.opportunity.deterministic-operation"
            for finding in findings
        )
