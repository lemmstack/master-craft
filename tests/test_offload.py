"""Tests for script validation and deterministic-offload opportunity detection."""
import stat

from aiharness.detect import load_resource, resource_from_text
from aiharness.offload import (
    analyze_offloading,
    detect_offload_opportunities,
    script_references,
    validate_hook_script_references,
    validate_script_references,
)
from aiharness.orchestrator import evaluate_change, review_resource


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
        review = review_resource(path=resource.path, min_score=0)
        assert review["schema_errors"] == ["agent-skills.frontmatter.missing"]
        assert review["repository_errors"] == ["offload.script.missing"]
        assert set(review["validation_errors"]) == {
            "agent-skills.frontmatter.missing",
            "offload.script.missing",
        }

    FRONTMATTER = (
        "---\n"
        "name: deploy\n"
        "description: Validate release manifests and report exact failures.\n"
        "---\n"
    )
    BODY = (
        "Validate every release manifest. Stop on failure and report "
        "the exact diagnostic evidence.\n"
    )
    BROKEN_BODY = (
        "Run `scripts/gone.sh` to validate every release manifest. "
        "Stop on failure and report the exact diagnostic evidence.\n"
    )

    def test_change_that_introduces_a_missing_script_degrades_direction(
        self, tmp_path
    ):
        """A change that adds a broken reference made the resource worse.

        Reporting it only through the absolute policy gate would make it
        indistinguishable from a defect the change inherited.
        """
        resource = make_skill(tmp_path, self.FRONTMATTER + self.BROKEN_BODY)
        result = evaluate_change(
            baseline_text=self.FRONTMATTER + self.BODY,
            candidate_path=resource.path,
            name="skills/deploy/SKILL.md",
            min_score=0,
        )
        assert result["direction"] == "degraded"
        assert result["verdict"] == "degraded"
        assert result["gate"] == "repository_failure"
        assert result["schema_errors"] == []
        assert result["repository_errors"] == ["offload.script.missing"]
        assert result["introduced_validation_errors"] == ["offload.script.missing"]
        assert result["repository_regressions"] == ["offload.script.missing"]

    def test_pre_existing_missing_script_is_not_blamed_on_the_change(
        self, tmp_path
    ):
        """The same defect on both sides fails the absolute gate but is
        not movement: the change did not introduce it."""
        resource = make_skill(tmp_path, self.FRONTMATTER + self.BROKEN_BODY)
        result = evaluate_change(
            baseline_text=self.FRONTMATTER + self.BROKEN_BODY,
            candidate_path=resource.path,
            name="skills/deploy/SKILL.md",
            min_score=0,
        )
        assert result["direction"] == "neutral"
        assert result["verdict"] == "degraded"
        assert result["gate"] == "policy_failure"
        assert result["introduced_validation_errors"] == []
        assert result["repository_errors"] == ["offload.script.missing"]

    def test_change_that_repairs_a_missing_script_reads_as_improved(
        self, tmp_path
    ):
        resource = make_skill(tmp_path, self.FRONTMATTER + self.BODY)
        result = evaluate_change(
            baseline_text=self.FRONTMATTER + self.BROKEN_BODY,
            candidate_path=resource.path,
            name="skills/deploy/SKILL.md",
            min_score=0,
        )
        assert result["direction"] == "improved"
        assert result["resolved_validation_errors"] == ["offload.script.missing"]
        assert result["introduced_validation_errors"] == []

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

    def test_fenced_workflow_is_a_declaration(self, tmp_path):
        resource = make_skill(
            tmp_path,
            "## Workflow\n\n```bash\npython scripts/not-real.py\n```\n"
            "Interpret the machine-readable result after the command exits.\n",
        )
        assert script_references(resource) == ["scripts/not-real.py"]
        findings = validate_script_references(resource)
        assert findings[0].rule_id == "offload.script.missing"

    def test_script_cannot_escape_resource_directory(self, tmp_path):
        outside = tmp_path / "skills" / "outside.py"
        outside.parent.mkdir(parents=True)
        outside.write_text("#!/usr/bin/env python3\nprint('outside')\n")
        resource = make_skill(
            tmp_path,
            "Run `../outside.py` to validate the input, then report the result.\n",
        )
        findings = validate_script_references(resource)
        assert findings[0].rule_id == "offload.script.escapes-resource"


class TestHookScriptValidation:
    def test_valid_project_relative_hook_script_is_clean(self, tmp_path):
        hook = tmp_path / ".claude" / "hooks" / "validate.py"
        hook.parent.mkdir(parents=True)
        hook.write_text("#!/usr/bin/env python3\nprint('ok')\n")
        settings = tmp_path / ".claude" / "settings.json"
        settings.write_text(
            '{"hooks":{"ConfigChange":[{"hooks":['
            '{"type":"command","command":"python '
            '\\"$CLAUDE_PROJECT_DIR/.claude/hooks/validate.py\\""}]}]}}'
        )
        assert validate_hook_script_references(load_resource(str(settings))) == []

    def test_missing_hook_script_is_error(self, tmp_path):
        settings = tmp_path / ".claude" / "settings.json"
        settings.parent.mkdir()
        settings.write_text(
            '{"hooks":{"PreToolUse":[{"matcher":"Bash","hooks":['
            '{"type":"command","command":"python '
            '\\"$CLAUDE_PROJECT_DIR/.claude/hooks/validate.py\\""}]}]}}'
        )
        findings = validate_hook_script_references(load_resource(str(settings)))
        assert any(f.rule_id == "offload.script.missing" for f in findings)

    def test_hook_script_syntax_is_checked(self, tmp_path):
        hook = tmp_path / ".claude" / "hooks" / "validate.py"
        hook.parent.mkdir(parents=True)
        hook.write_text("#!/usr/bin/env python3\ndef broken(:\n")
        settings = tmp_path / ".claude" / "settings.json"
        settings.write_text(
            '{"hooks":{"ConfigChange":[{"hooks":['
            '{"type":"command","command":"python '
            '\\"$CLAUDE_PROJECT_DIR/.claude/hooks/validate.py\\""}]}]}}'
        )
        findings = analyze_offloading(load_resource(str(settings)))
        assert any(f.rule_id == "offload.script.python-syntax" for f in findings)

    def test_hook_script_cannot_escape_project(self, tmp_path):
        outside = tmp_path.parent / "outside.py"
        outside.write_text("#!/usr/bin/env python3\nprint('outside')\n")
        settings = tmp_path / ".claude" / "settings.json"
        settings.parent.mkdir()
        settings.write_text(
            '{"hooks":{"ConfigChange":[{"hooks":['
            '{"type":"command","command":"python ../outside.py"}]}]}}'
        )
        findings = validate_hook_script_references(load_resource(str(settings)))
        assert findings[0].rule_id == "offload.hook-script.escapes-project"

    def test_non_config_resource_has_no_hook_findings(self):
        resource = resource_from_text("prompts/p.md", '{"hooks": {}}')
        assert validate_hook_script_references(resource) == []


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
