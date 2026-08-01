"""Metamorphic invariants for the improved/degraded signal.

These are properties that must hold for *any* resource, independent of
how the individual analyzers score it. They are the cheapest defence
against the failure mode that matters most here: a change evaluation
that blames a change for a defect it did not introduce, or that hides an
improvement behind an unrelated pre-existing one.
"""
import json

import pytest

from aiharness.orchestrator import evaluate_change

SKILL_WITH_BROKEN_LINK = """---
name: deploy
description: Deploys the service to production with verification and rollback steps.
---

# Deploy

Run the deployment for the service.

## Steps

1. Run `pytest -q` and confirm every test passes.
2. Deploy with `kubectl rollout restart deploy/svc`.

See [the rollback guide](./references/rollback.md) for recovery.
"""

SKILL_WITH_MISSING_SCRIPT = """---
name: release
description: Cuts a release once the verification script reports success.
---

# Release

Run `python scripts/verify_release.py` and continue only when it exits zero.
Tag the release with `git tag -s v$VERSION` after verification succeeds.
"""

PLAIN_PROMPT = """Summarize the document in three bullet points.

Use plain language. Keep each bullet under 20 words. Never invent facts.
"""

VAGUE_PROMPT = """You might possibly want to summarize things appropriately as needed.

It could be a good idea to maybe consider some of the relevant points somehow.
"""

# A duplicated block that both revisions carry: a pre-existing defect
# severe enough to pin the reported total to the catastrophic cap.
_DUPLICATED = "\n".join(["Run the linter before committing."] * 6)

CAPPED_BASELINE = f"""# Release Process

{_DUPLICATED}

Basically, you should probably just kind of handle the release somehow. It might
be a good idea to maybe check some things and stuff, and then possibly continue
on with the rest of the process as appropriate, more or less, and so on.
"""

CAPPED_CANDIDATE = f"""# Release Process

{_DUPLICATED}

## Steps

1. Run `pytest -q` and confirm every test passes.
2. Tag the release with `git tag -s v$VERSION`.
3. Publish with `python -m build`.

## Verification

Confirm the published version matches `$VERSION` before announcing the release.
"""


def _write(tmp_path, rel, text):
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class TestIdenticalRevisionsAreNeutral:
    """A change that changes nothing has improved nothing and degraded
    nothing — including when the resource already fails its own checks."""

    @pytest.mark.parametrize(
        "rel,text",
        [
            ("skills/deploy/SKILL.md", SKILL_WITH_BROKEN_LINK),
            ("skills/release/SKILL.md", SKILL_WITH_MISSING_SCRIPT),
            ("prompts/summarize.md", PLAIN_PROMPT),
        ],
    )
    def test_on_disk_candidate_against_in_memory_baseline(self, tmp_path, rel, text):
        # This is exactly how `aiharness ci` calls the API: the baseline
        # comes from `git show` as text, the candidate from the worktree.
        path = _write(tmp_path, rel, text)
        result = evaluate_change(
            baseline_text=text, candidate_path=str(path), name=rel
        )
        assert result["direction"] == "neutral"
        assert result["total_delta"] == 0.0
        assert result["uncapped_delta"] == 0.0
        assert result["critical_regressions"] == []
        assert result["schema_regressions"] == []
        assert result["regressions"] == []
        assert result["improvements"] == []

    def test_pre_existing_defect_still_fails_the_gate(self, tmp_path):
        """Neutral direction is not a pass: the broken link is real, so
        the candidate must still be rejected — just not blamed on the
        change."""
        path = _write(tmp_path, "skills/deploy/SKILL.md", SKILL_WITH_BROKEN_LINK)
        result = evaluate_change(
            baseline_text=SKILL_WITH_BROKEN_LINK,
            candidate_path=str(path),
            name="skills/deploy/SKILL.md",
        )
        assert result["direction"] == "neutral"
        assert result["verdict"] == "degraded"
        assert result["gate"] == "policy_failure"
        assert result["baseline"]["valid"] is False
        assert result["candidate"]["valid"] is False


class TestAnalysisContextIsSymmetric:
    def test_both_revisions_get_the_repository_context(self, tmp_path):
        path = _write(tmp_path, "skills/deploy/SKILL.md", SKILL_WITH_BROKEN_LINK)
        result = evaluate_change(
            baseline_text=SKILL_WITH_BROKEN_LINK,
            candidate_path=str(path),
            name="skills/deploy/SKILL.md",
        )
        assert result["analysis_context"]["repository_checks"] is True
        # The link check ran on both sides, so the defect is present in
        # both scorecards rather than appearing only in the candidate.
        assert result["baseline"]["critical_failures"]
        assert result["candidate"]["critical_failures"]

    def test_checkout_location_does_not_change_classification(self, tmp_path):
        """The candidate is read from an absolute path whose ancestors
        may carry semantic directory names ('prompts', 'skills'). Type
        detection must follow the repository-relative name so the two
        revisions are scored against the same rubric."""
        checkout = tmp_path / "prompts" / "prompts"
        path = _write(checkout, "guides/tone.md", PLAIN_PROMPT)
        result = evaluate_change(
            baseline_text=PLAIN_PROMPT,
            candidate_path=str(path),
            name="guides/tone.md",
        )
        context = result["analysis_context"]
        assert context["baseline_type"] == context["candidate_type"]
        assert result["comparable"] is True
        assert result["direction"] == "neutral"

    def test_in_memory_comparison_stays_pure(self):
        result = evaluate_change(
            baseline_text=VAGUE_PROMPT, candidate_text=PLAIN_PROMPT, name="p.md"
        )
        assert result["analysis_context"]["repository_checks"] is False
        assert result["analysis_context"]["base_dir"] is None


class TestImprovementRemainsVisible:
    def test_unfixed_catastrophic_defect_does_not_hide_progress(self):
        """Both revisions are pinned to the catastrophic cap, so the
        reported totals are identical. The change still improved three
        metrics and regressed none, and must be reported as such."""
        result = evaluate_change(
            baseline_text=CAPPED_BASELINE,
            candidate_text=CAPPED_CANDIDATE,
            name="release.md",
        )
        assert result["baseline"]["total"] == result["candidate"]["total"]
        assert result["total_delta"] == 0.0
        assert result["uncapped_delta"] > 0
        assert result["direction"] == "improved"
        assert result["regressions"] == []

    def test_direction_survives_a_failing_policy(self):
        result = evaluate_change(
            baseline_text=CAPPED_BASELINE,
            candidate_text=CAPPED_CANDIDATE,
            name="release.md",
            min_score=90.0,
        )
        assert result["direction"] == "improved"
        assert result["verdict"] == "degraded"
        assert result["gate"] == "policy_failure"
        assert result["policy"]["passed"] is False

    def test_repairing_a_critical_failure_reads_as_improvement(self, tmp_path):
        broken = SKILL_WITH_BROKEN_LINK
        fixed = SKILL_WITH_BROKEN_LINK.replace("./references/rollback.md", "#steps")
        path = _write(tmp_path, "skills/deploy/SKILL.md", fixed)
        result = evaluate_change(
            baseline_text=broken,
            candidate_path=str(path),
            name="skills/deploy/SKILL.md",
        )
        assert result["resolved_criticals"] == ["critical.broken_links"]
        assert result["direction"] == "improved"
        assert result["candidate"]["valid"] is True


class TestRevertSymmetry:
    @pytest.mark.parametrize(
        "before,after",
        [
            (VAGUE_PROMPT, PLAIN_PROMPT),
            (CAPPED_BASELINE, CAPPED_CANDIDATE),
        ],
    )
    def test_reverting_a_change_inverts_the_direction(self, before, after):
        forward = evaluate_change(
            baseline_text=before, candidate_text=after, name="p.md"
        )
        backward = evaluate_change(
            baseline_text=after, candidate_text=before, name="p.md"
        )
        assert forward["direction"] == "improved"
        assert backward["direction"] == "degraded"
        assert forward["uncapped_delta"] == pytest.approx(
            -backward["uncapped_delta"]
        )


class TestReportAgreesWithPayload:
    def test_markdown_states_both_direction_and_verdict(self):
        result = evaluate_change(
            baseline_text=CAPPED_BASELINE,
            candidate_text=CAPPED_CANDIDATE,
            name="release.md",
            min_score=90.0,
        )
        report = result["report_markdown"]
        # Labelled for what it measures. A bare "Change direction: IMPROVED"
        # reads as a claim that the resource got better, which is more than
        # a lexical score can support.
        assert "**Prose-signal movement:** **IMPROVED**" in report
        assert "**Verdict:** **DEGRADED**" in report
        assert "policy_failure" in report

    def test_payload_is_json_serializable(self, tmp_path):
        path = _write(tmp_path, "skills/deploy/SKILL.md", SKILL_WITH_BROKEN_LINK)
        result = evaluate_change(
            baseline_text=SKILL_WITH_BROKEN_LINK,
            candidate_path=str(path),
            name="skills/deploy/SKILL.md",
        )
        assert json.loads(json.dumps(result, sort_keys=True))["direction"] == "neutral"
