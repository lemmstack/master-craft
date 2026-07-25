"""Tests for the behavioral evaluation layer (deterministic assertions
first, blinded judge second, artifacts and provenance recorded)."""
import json

import pytest

from aiharness.behavioral import TaskCase, run_behavioral_eval
from aiharness.judge import CachedJudge, JudgeDecision

PROVENANCE = {
    "provider": "fixture",
    "model": "scripted-model",
    "settings": {"temperature": 0},
    "evaluation_version": "1",
}
JUDGE_PROVENANCE = {
    "provider": "fixture",
    "model": "scripted-judge",
    "settings": {"temperature": 0},
    "judge_version": "1",
}

TASKS = [
    TaskCase(
        id="summarize",
        input="Summarize: revenue rose 12% in Q3.",
        assertions={"must_contain": ["12%"]},
    ),
    TaskCase(
        id="format",
        input="List two colors.",
        assertions={"must_match": [r"(?m)^- "]},
    ),
]


def scripted_model(outputs):
    """model_fn returning outputs keyed by (instructions, task_input)."""

    def fn(instructions, task_input):
        return outputs[(instructions, task_input)]

    return fn


class TestAssertionStage:
    def test_candidate_wins_on_assertions(self):
        model = scripted_model({
            ("old", TASKS[0].input): "Revenue went up a lot.",
            ("new", TASKS[0].input): "Revenue rose 12% in Q3.",
            ("old", TASKS[1].input): "red and blue",
            ("new", TASKS[1].input): "- red\n- blue",
        })
        result = run_behavioral_eval(
            "old", "new", TASKS, model, provenance=PROVENANCE
        )
        assert result["verdict"] == "candidate"
        assert result["wins"] == 2 and result["losses"] == 0
        assert all(t["decided_by"] == "assertions" for t in result["tasks"])

    def test_tie_without_judge_stays_tie(self):
        model = scripted_model({
            ("old", TASKS[0].input): "Revenue rose 12%.",
            ("new", TASKS[0].input): "Q3 revenue: up 12%.",
            ("old", TASKS[1].input): "- red\n- blue",
            ("new", TASKS[1].input): "- green\n- blue",
        })
        result = run_behavioral_eval(
            "old", "new", TASKS, model, provenance=PROVENANCE
        )
        assert result["verdict"] == "tie"
        assert result["ties"] == 2

    def test_empty_task_list_rejected(self):
        with pytest.raises(ValueError):
            run_behavioral_eval("a", "b", [], lambda i, t: "")


class TestJudgeStage:
    def test_judge_breaks_assertion_ties(self, tmp_path):
        model = scripted_model({
            ("old", TASKS[0].input): "Revenue rose 12%.",
            ("new", TASKS[0].input): "Q3 revenue rose 12%, citing line 4.",
            ("old", TASKS[1].input): "- red\n- blue",
            ("new", TASKS[1].input): "- green\n- blue",
        })

        def prefers_longer(baseline, candidate, rubric):
            if len(candidate) > len(baseline):
                return JudgeDecision("candidate", "longer")
            if len(baseline) > len(candidate):
                return JudgeDecision("baseline", "longer")
            return JudgeDecision("tie", "equal")

        judge = CachedJudge(
            prefers_longer,
            str(tmp_path / "cache.json"),
            provenance=JUDGE_PROVENANCE,
        )
        result = run_behavioral_eval(
            "old", "new", TASKS, model, judge=judge, provenance=PROVENANCE
        )
        judged = [t for t in result["tasks"] if t["decided_by"] == "judge"]
        assert judged
        assert result["tasks"][0]["winner"] == "candidate"


class TestArtifactsAndProvenance:
    def test_artifacts_written_with_provenance(self, tmp_path):
        model = scripted_model({
            ("old", TASKS[0].input): "Revenue rose 12%.",
            ("new", TASKS[0].input): "Revenue rose 12%.",
            ("old", TASKS[1].input): "- red\n- blue",
            ("new", TASKS[1].input): "- red\n- blue",
        })
        artifact = tmp_path / "artifacts" / "eval.json"
        result = run_behavioral_eval(
            "old", "new", TASKS, model,
            provenance=PROVENANCE,
            artifacts_path=str(artifact),
        )
        assert result["provenance"]["model"] == "scripted-model"
        saved = json.loads(artifact.read_text())
        assert saved["result"]["verdict"] == result["verdict"]
        assert saved["baseline_instructions"] == "old"

    def test_task_case_from_dict(self):
        task = TaskCase.from_dict(
            {"id": "t", "input": "x", "assertions": {"must_contain": ["y"]}}
        )
        assert task.id == "t" and task.assertions["must_contain"] == ["y"]

    def test_deterministic_with_deterministic_model(self):
        model = scripted_model({
            ("old", TASKS[0].input): "Revenue rose 12%.",
            ("new", TASKS[0].input): "No numbers here.",
            ("old", TASKS[1].input): "- red\n- blue",
            ("new", TASKS[1].input): "- red\n- blue",
        })
        a = run_behavioral_eval(
            "old", "new", TASKS, model, provenance=PROVENANCE
        )
        b = run_behavioral_eval(
            "old", "new", TASKS, model, provenance=PROVENANCE
        )
        assert a == b
        assert a["verdict"] == "baseline"

    def test_missing_or_incomplete_provenance_rejected(self):
        def model(instructions, task_input):
            return "output"

        with pytest.raises(ValueError, match="provenance is required"):
            run_behavioral_eval("old", "new", TASKS, model)
        with pytest.raises(ValueError, match="missing required"):
            run_behavioral_eval(
                "old", "new", TASKS, model, provenance={"model": "x"}
            )
        bad = dict(PROVENANCE)
        bad["settings"] = []
        with pytest.raises(ValueError, match="settings"):
            run_behavioral_eval(
                "old", "new", TASKS, model, provenance=bad
            )
        unserializable = dict(PROVENANCE)
        unserializable["extra"] = object()
        with pytest.raises(ValueError, match="JSON-serializable"):
            run_behavioral_eval(
                "old", "new", TASKS, model, provenance=unserializable
            )
