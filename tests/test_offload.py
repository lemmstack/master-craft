"""Tests for script declaration validation and offloading-opportunity
detection."""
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
        r = make_skill(
            tmp_path,
            "Run [deploy](scripts/deploy.sh) to ship.\n",
            scripts=[("scripts/deploy.sh", GOOD_SCRIPT, True)],
        )
        assert validate_script_references(r) == []

    def test_missing_script_is_error(self, tmp_path):
        r = make_skill(tmp_path, "Run `scripts/gone.sh` to ship.\n")
        findings = validate_script_references(r)
        assert findings[0].rule_id == "offload.script.missing"
        assert findings[0].severity == "error"

    def test_shell_syntax_error_detected(self, tmp_path):
        bad = "#!/usr/bin/env bash\nif [ true; then echo hi\n"
        r = make_skill(
            tmp_path,
            "Run `scripts/broken.sh` now.\n",
            scripts=[("scripts/broken.sh", bad, True)],
        )
        findings = validate_script_references(r)
        assert any(f.rule_id == "offload.script.shell-syntax" for f in findings)

    def test_python_syntax_error_detected(self, tmp_path):
        r = make_skill(
            tmp_path,
            "Run `scripts/calc.py` now.\n",
            scripts=[("scripts/calc.py", "#!/usr/bin/env python3\ndef f(:\n", True)],
        )
        findings = validate_script_references(r)
        assert any(f.rule_id == "offload.script.python-syntax" for f in findings)

    def test_missing_shebang_and_exec_bit_are_warnings(self, tmp_path):
        r = make_skill(
            tmp_path,
            "Run `scripts/plain.sh` now.\n",
            scripts=[("scripts/plain.sh", "echo hi\n", False)],
        )
        ids = {f.rule_id: f.severity for f in validate_script_references(r)}
        assert ids.get("offload.script.no-shebang") == "warning"
        assert ids.get("offload.script.not-executable") == "warning"

    def test_in_memory_text_yields_no_findings(self):
        r = resource_from_text("skills/s/SKILL.md", "Run `scripts/x.sh` now.\n")
        assert validate_script_references(r) == []


class TestOpportunityDetection:
    def test_deterministic_instruction_flagged_as_info(self):
        r = resource_from_text(
            "prompts/p.md",
            "Parse the changelog and count the entries per release, then "
            "sort them by date.\n",
        )
        findings = detect_offload_opportunities(r)
        assert findings
        assert findings[0].severity == "info"
        assert findings[0].confidence == 0.5

    def test_ordinary_instruction_not_flagged(self):
        r = resource_from_text(
            "prompts/p.md", "Summarize the document in three bullet points.\n"
        )
        assert detect_offload_opportunities(r) == []

    def test_single_operation_below_threshold(self):
        r = resource_from_text("prompts/p.md", "Sort the bullet list.\n")
        assert detect_offload_opportunities(r) == []


class TestCombined:
    def test_analyze_offloading_merges_and_sorts(self, tmp_path):
        r = make_skill(
            tmp_path,
            "Run `scripts/gone.sh`. Parse the manifest and count the files.\n",
        )
        findings = analyze_offloading(r)
        severities = [f.severity for f in findings]
        assert severities == sorted(
            severities, key=lambda s: ["error", "warning", "info"].index(s)
        )
        assert any(f.rule_id == "offload.script.missing" for f in findings)
        assert any(
            f.rule_id == "offload.opportunity.deterministic-operation"
            for f in findings
        )
