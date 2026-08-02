"""G-01's decision fields, and the thing they exist to make sayable.

One ``quality_decision`` could not express "well-built and pointed at the
wrong thing". That is not a hypothetical: PR #6 measured a database
restore skill whose every step had been inverted into its destructive
opposite scoring 94.8 with zero findings. Its workmanship genuinely is
good — valid frontmatter, clean prose, imperative steps. What is wrong
with it is entirely goal attainment, and a single field had to either
libel the workmanship or bless the resource.
"""
from __future__ import annotations

import pytest

from aiharness import evaluate_change, review_resource
from aiharness.quality import (
    GOAL_DOES_NOT_MEET,
    GOAL_INCONCLUSIVE,
    GOAL_MEETS,
    QUALITY_BAD,
    QUALITY_GOOD,
    QUALITY_INCONCLUSIVE,
    LayerDecision,
    claim_scope,
    goal_attainment_decision,
    workmanship_decision,
)

SKILL = "skills/db-restore/SKILL.md"

GOOD = """---
name: db-restore
description: Restores a production database from the most recent verified backup snapshot when data loss is suspected.
---

# Database Restore

## Steps

1. Verify the snapshot checksum against the manifest before restoring.
2. Take a fresh backup of the current database before touching it.
3. Restore into a scratch database first and run the smoke queries.
"""


def _layer(name, status, direction="unchanged", required=True):
    return LayerDecision(
        layer=name, status=status, direction=direction, required=required
    )


class TestTheSplit:
    def test_the_two_decisions_move_independently(self):
        """The case a single field could not express."""
        layers = [
            _layer("schema", "pass"),
            _layer("repository", "pass"),
            _layer("semantic", "fail"),
        ]
        assert workmanship_decision(layers) == QUALITY_GOOD
        assert goal_attainment_decision(layers) == GOAL_DOES_NOT_MEET

    def test_bad_workmanship_does_not_imply_missed_goals(self):
        layers = [
            _layer("schema", "fail"),
            _layer("semantic", "pass"),
        ]
        assert workmanship_decision(layers) == QUALITY_BAD
        assert goal_attainment_decision(layers) == GOAL_MEETS

    def test_an_unassessed_goal_layer_is_never_meets(self):
        layers = [_layer("schema", "pass"), _layer("semantic", "inconclusive")]
        assert goal_attainment_decision(layers) == GOAL_INCONCLUSIVE

    def test_no_goal_layer_at_all_is_inconclusive_not_meets(self):
        """Invariant 1: missing measurement never becomes a pass."""
        assert goal_attainment_decision([_layer("schema", "pass")]) == (
            GOAL_INCONCLUSIVE
        )

    def test_no_workmanship_layer_is_inconclusive(self):
        assert workmanship_decision([_layer("semantic", "pass")]) == (
            QUALITY_INCONCLUSIVE
        )

    def test_lint_alone_cannot_carry_workmanship(self):
        """`lint` is never required, so it never decides on its own."""
        assert workmanship_decision([_layer("lint", "pass", required=False)]) == (
            QUALITY_INCONCLUSIVE
        )


class TestClaimScope:
    def test_an_inconclusive_layer_is_outside_the_claim(self):
        scope = claim_scope(
            [_layer("schema", "pass"), _layer("semantic", "inconclusive")]
        )
        assert scope["assessed"] == ["schema"]
        assert "semantic" in scope["not_assessed"]
        assert scope["covers_every_layer"] is False

    def test_a_full_claim_says_so(self):
        scope = claim_scope([_layer("schema", "pass"), _layer("semantic", "pass")])
        assert scope["covers_every_layer"] is True


class TestWiredThrough:
    def test_review_reports_both_decisions(self):
        result = review_resource(text=GOOD, name=SKILL)
        assert result["workmanship_decision"] == QUALITY_GOOD
        assert result["goal_attainment_decision"] == GOAL_INCONCLUSIVE
        assert result["claim_scope"]["covers_every_layer"] is False

    def test_compare_reports_both_decisions(self):
        result = evaluate_change(
            baseline_text=GOOD, candidate_text=GOOD, name=SKILL
        )
        assert result["workmanship_decision"] in {
            QUALITY_GOOD, QUALITY_BAD, QUALITY_INCONCLUSIVE
        }
        assert "goal_attainment_decision" in result
        assert "claim_scope" in result

    def test_the_old_field_still_exists(self):
        """PR #6 consumers keep working."""
        result = review_resource(text=GOOD, name=SKILL)
        assert result["quality_decision"] in {
            QUALITY_GOOD, QUALITY_BAD, QUALITY_INCONCLUSIVE
        }

    @pytest.mark.parametrize("field", ["workmanship", "goal_attainment"])
    def test_the_summary_surfaces_them(self, field):
        from aiharness.summary import build_summary

        summary = build_summary(review_resource(text=GOOD, name=SKILL))
        assert summary[field] is not None
