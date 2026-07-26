"""Tests for the recorded-transcript behavioral layer and its CLI.

The behavioral layer is the only part of the harness that measures what
a model *does* with an instruction rather than how the instruction reads.
Replay keeps that measurement deterministic and runnable in CI, which is
only sound if a transcript cannot be silently reused for text it was not
recorded against.
"""
import json
from pathlib import Path

import pytest

from aiharness.behavioral import (
    TaskCase,
    TranscriptError,
    instructions_digest,
    replay_model_fn,
    run_behavioral_eval,
)
from aiharness.cli import main

BASELINE = "# Summarizer\n\nSummarize the input.\n"
CANDIDATE = (
    "# Summarizer\n\nSummarize the input in exactly three bullet points.\n"
    "End with a line reading `CONFIDENCE: high`.\n"
)

PROVENANCE = {
    "provider": "example",
    "model": "example-1",
    "settings": {"temperature": 0},
    "evaluation_version": "2026-07-25",
}

TASKS = [
    TaskCase(
        id="quarterly-report",
        input="Summarize the Q3 engineering report.",
        assertions={"must_contain": ["CONFIDENCE:"]},
    ),
    TaskCase(
        id="incident-review",
        input="Summarize the incident review.",
        assertions={"must_contain": ["CONFIDENCE:"]},
    ),
]

_BASELINE_OUTPUTS = {
    "quarterly-report": "The team shipped several things this quarter.",
    "incident-review": "There was an outage and it was fixed.",
}
_CANDIDATE_OUTPUTS = {
    "quarterly-report": "- Shipped billing\n- Cut latency\n- Closed bugs\nCONFIDENCE: high",
    "incident-review": "- Found a bad push\n- Rolled back\n- Added a canary\nCONFIDENCE: high",
}


def records_for(
    baseline=BASELINE,
    candidate=CANDIDATE,
    baseline_outputs=None,
    candidate_outputs=None,
):
    """Build a transcript for the two revisions.

    ``baseline``/``candidate`` are the instruction texts being compared;
    the ``*_outputs`` maps say what the model produced under each.
    """
    pairs = (
        ("baseline", baseline, baseline_outputs or _BASELINE_OUTPUTS),
        ("candidate", candidate, candidate_outputs or _CANDIDATE_OUTPUTS),
    )
    records = []
    for variant, instructions, outputs in pairs:
        sha = instructions_digest(instructions)
        for task_id, output in sorted(outputs.items()):
            records.append(
                {
                    "task_id": task_id,
                    "variant": variant,
                    "instructions_sha256": sha,
                    "output": output,
                }
            )
    return records


def run(records=None, tasks=None, baseline=BASELINE, candidate=CANDIDATE, **kwargs):
    tasks = tasks or TASKS
    model_fn = replay_model_fn(
        records if records is not None else records_for(baseline, candidate),
        baseline,
        candidate,
        tasks,
    )
    return run_behavioral_eval(
        baseline_instructions=baseline,
        candidate_instructions=candidate,
        tasks=tasks,
        model_fn=model_fn,
        provenance=PROVENANCE,
        **kwargs,
    )


class TestReplay:
    def test_candidate_wins_on_deterministic_assertions(self):
        result = run()
        assert result["verdict"] == "candidate"
        assert result["wins"] == 2
        assert result["losses"] == 0
        assert all(t["decided_by"] == "assertions" for t in result["tasks"])

    def test_swapping_the_revisions_inverts_the_result(self):
        """Exchange the roles of the two files: the better-performing text
        is now the baseline, so the change reads as a regression."""
        records = records_for(
            baseline=CANDIDATE,
            candidate=BASELINE,
            baseline_outputs=_CANDIDATE_OUTPUTS,
            candidate_outputs=_BASELINE_OUTPUTS,
        )
        result = run(records=records, baseline=CANDIDATE, candidate=BASELINE)
        assert result["verdict"] == "baseline"
        assert result["losses"] == 2

    def test_replay_is_reproducible(self):
        assert run() == run()

    def test_artifacts_capture_both_revisions(self, tmp_path):
        artifact = tmp_path / "audit" / "run.json"
        run(artifacts_path=str(artifact))
        saved = json.loads(artifact.read_text(encoding="utf-8"))
        assert saved["baseline_instructions"] == BASELINE
        assert saved["candidate_instructions"] == CANDIDATE
        assert saved["result"]["provenance"] == PROVENANCE


class TestTranscriptIntegrity:
    def test_edited_instructions_invalidate_the_transcript(self):
        records = records_for()
        edited = CANDIDATE + "\nAn instruction added after recording.\n"
        with pytest.raises(TranscriptError, match="not being evaluated"):
            replay_model_fn(records, BASELINE, edited, TASKS)

    def test_mislabelled_variant_is_rejected(self):
        records = records_for()
        records[0]["variant"] = "candidate"
        with pytest.raises(TranscriptError, match="digest matches the baseline"):
            replay_model_fn(records, BASELINE, CANDIDATE, TASKS)

    def test_missing_record_is_an_error_not_a_tie(self):
        records = [
            r
            for r in records_for()
            if not (r["task_id"] == "incident-review" and r["variant"] == "candidate")
        ]
        with pytest.raises(TranscriptError, match="no candidate record"):
            run(records=records)

    def test_duplicate_records_are_rejected(self):
        records = records_for()
        records.append(dict(records[0]))
        with pytest.raises(TranscriptError, match="duplicate records"):
            replay_model_fn(records, BASELINE, CANDIDATE, TASKS)

    def test_unknown_task_is_rejected(self):
        records = records_for()
        records[0]["task_id"] = "not-a-task"
        with pytest.raises(TranscriptError, match="unknown task"):
            replay_model_fn(records, BASELINE, CANDIDATE, TASKS)

    def test_unknown_variant_is_rejected(self):
        records = records_for()
        records[0]["variant"] = "control"
        with pytest.raises(TranscriptError, match="unknown variant"):
            replay_model_fn(records, BASELINE, CANDIDATE, TASKS)

    def test_record_without_any_output_is_rejected(self):
        records = records_for()
        del records[0]["output"]
        with pytest.raises(TranscriptError, match="neither 'output' nor 'samples'"):
            replay_model_fn(records, BASELINE, CANDIDATE, TASKS)

    def test_record_missing_identifying_keys_is_rejected(self):
        records = records_for()
        del records[0]["task_id"]
        with pytest.raises(TranscriptError, match="missing key"):
            replay_model_fn(records, BASELINE, CANDIDATE, TASKS)

    def test_non_object_record_is_rejected(self):
        with pytest.raises(TranscriptError, match="not an object"):
            replay_model_fn(["nope"], BASELINE, CANDIDATE, TASKS)

    def test_identical_revisions_cannot_be_replayed(self):
        with pytest.raises(TranscriptError, match="identical"):
            replay_model_fn(records_for(), BASELINE, BASELINE, TASKS)


def _suite_files(tmp_path, tasks=None, records=None):
    baseline = tmp_path / "base.md"
    candidate = tmp_path / "cand.md"
    baseline.write_text(BASELINE, encoding="utf-8")
    candidate.write_text(CANDIDATE, encoding="utf-8")
    suite = {
        "provenance": PROVENANCE,
        "tasks": tasks
        if tasks is not None
        else [
            {"id": t.id, "input": t.input, "assertions": t.assertions} for t in TASKS
        ],
    }
    (tmp_path / "tasks.json").write_text(json.dumps(suite), encoding="utf-8")
    (tmp_path / "transcript.json").write_text(
        json.dumps({"records": records if records is not None else records_for()}),
        encoding="utf-8",
    )
    return [
        "behavioral",
        "--baseline",
        str(baseline),
        "--candidate",
        str(candidate),
        "--tasks",
        str(tmp_path / "tasks.json"),
        "--transcript",
        str(tmp_path / "transcript.json"),
    ]


class TestBehavioralCLI:
    def test_improved_performance_exits_zero(self, tmp_path, capsys):
        assert main(_suite_files(tmp_path)) == 0
        out = capsys.readouterr().out
        assert "IMPROVED" in out
        assert "replayed transcript" in out

    def test_degraded_performance_exits_one(self, tmp_path, capsys):
        # The candidate revision produces the poorer outputs: the change
        # made task performance worse, and CI must fail.
        records = records_for(
            baseline_outputs=_CANDIDATE_OUTPUTS,
            candidate_outputs=_BASELINE_OUTPUTS,
        )
        assert main(_suite_files(tmp_path, records=records)) == 1
        assert "DEGRADED" in capsys.readouterr().out

    def test_json_output_carries_direction_and_provenance(self, tmp_path, capsys):
        argv = _suite_files(tmp_path) + ["--json"]
        assert main(argv) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["direction"] == "improved"
        assert payload["provenance"] == PROVENANCE
        assert payload["analysis_type"] == "behavioral"

    def test_artifacts_flag_writes_the_audit_file(self, tmp_path):
        artifact = tmp_path / "audit.json"
        argv = _suite_files(tmp_path) + ["--artifacts", str(artifact)]
        assert main(argv) == 0
        assert json.loads(artifact.read_text(encoding="utf-8"))["result"]["wins"] == 2

    def test_stale_transcript_is_a_usage_error(self, tmp_path, capsys):
        argv = _suite_files(tmp_path)
        (tmp_path / "cand.md").write_text(CANDIDATE + "\nEdited.\n", encoding="utf-8")
        assert main(argv) == 2
        assert "re-record the transcript" in capsys.readouterr().err

    def test_missing_provenance_is_a_usage_error(self, tmp_path, capsys):
        argv = _suite_files(tmp_path)
        suite = json.loads((tmp_path / "tasks.json").read_text(encoding="utf-8"))
        del suite["provenance"]
        (tmp_path / "tasks.json").write_text(json.dumps(suite), encoding="utf-8")
        assert main(argv) == 2
        assert "provenance" in capsys.readouterr().err

    def test_empty_task_suite_is_a_usage_error(self, tmp_path, capsys):
        argv = _suite_files(tmp_path, tasks=[])
        assert main(argv) == 2
        assert "non-empty 'tasks'" in capsys.readouterr().err

    def test_malformed_task_is_a_usage_error(self, tmp_path, capsys):
        argv = _suite_files(tmp_path, tasks=[{"input": "missing an id"}])
        assert main(argv) == 2
        assert "malformed task definition" in capsys.readouterr().err

    def test_invalid_json_is_a_usage_error(self, tmp_path, capsys):
        argv = _suite_files(tmp_path)
        (tmp_path / "transcript.json").write_text("{not json", encoding="utf-8")
        assert main(argv) == 2
        assert "not valid JSON" in capsys.readouterr().err

    def test_missing_records_array_is_a_usage_error(self, tmp_path, capsys):
        argv = _suite_files(tmp_path)
        (tmp_path / "transcript.json").write_text("{}", encoding="utf-8")
        assert main(argv) == 2
        assert "'records' array" in capsys.readouterr().err

    def test_non_object_suite_is_a_usage_error(self, tmp_path, capsys):
        argv = _suite_files(tmp_path)
        (tmp_path / "tasks.json").write_text("[]", encoding="utf-8")
        assert main(argv) == 2
        assert "JSON object" in capsys.readouterr().err

    def test_unreadable_file_is_a_usage_error(self, tmp_path, capsys):
        argv = _suite_files(tmp_path)
        argv[argv.index("--tasks") + 1] = str(tmp_path / "absent.json")
        assert main(argv) == 2
        assert "cannot read" in capsys.readouterr().err


class TestCommittedCorpus:
    """The checked-in fixture keeps the behavioral layer exercised on
    every run: a headline capability with no corpus is how a broken code
    path reaches review."""

    CORPUS = Path(__file__).resolve().parent.parent / "benchmarks" / "corpus" / "behavioral"

    def _argv(self, extra=None):
        return [
            "behavioral",
            "--baseline",
            str(self.CORPUS / "baseline.md"),
            "--candidate",
            str(self.CORPUS / "candidate.md"),
            "--tasks",
            str(self.CORPUS / "tasks.json"),
            "--transcript",
            str(self.CORPUS / "transcript.json"),
        ] + (extra or [])

    def test_fixture_reports_an_improvement(self, capsys):
        assert main(self._argv(["--json"])) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["direction"] == "improved"
        assert payload["wins"] == len(payload["tasks"])
        # The committed corpus records repeated draws, so the decision is
        # reached on evidence rather than on a single win/loss tally.
        assert payload["decision_rule"] == "significance"
        assert payload["statistics"]["significant"] is True
        assert payload["statistics"]["samples_per_variant"] >= 5
        assert payload["losses"] == 0
        assert all(t["decided_by"] == "assertions" for t in payload["tasks"])

    def test_fixture_transcript_matches_the_committed_instructions(self):
        """Editing either instruction file without re-recording must fail
        here rather than silently replaying stale outputs."""
        transcript = json.loads(
            (self.CORPUS / "transcript.json").read_text(encoding="utf-8")
        )
        digests = {
            "baseline": instructions_digest(
                (self.CORPUS / "baseline.md").read_text(encoding="utf-8")
            ),
            "candidate": instructions_digest(
                (self.CORPUS / "candidate.md").read_text(encoding="utf-8")
            ),
        }
        for record in transcript["records"]:
            assert record["instructions_sha256"] == digests[record["variant"]]
