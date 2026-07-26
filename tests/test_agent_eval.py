"""End-to-end agent evaluation over v2 trace transcripts."""
import json
from pathlib import Path

import pytest

from aiharness.behavioral import (
    TaskCase,
    TranscriptError,
    load_transcript,
    replay_model_fn,
    run_behavioral_eval,
)
from aiharness.cli import main
from aiharness.jsonutil import load_json_file
from aiharness.trace import Environment

CORPUS = Path("benchmarks/corpus/agent")


def load_corpus():
    suite = load_json_file(str(CORPUS / "tasks.json"))
    transcript = load_json_file(str(CORPUS / "transcript.json"))
    baseline = (CORPUS / "baseline.md").read_text(encoding="utf-8")
    candidate = (CORPUS / "candidate.md").read_text(encoding="utf-8")
    return suite, transcript, baseline, candidate


def run_corpus(transcript=None):
    suite, default_transcript, baseline, candidate = load_corpus()
    transcript = transcript if transcript is not None else default_transcript
    records, environment, _version = load_transcript(transcript)
    tasks = [TaskCase.from_dict(task) for task in suite["tasks"]]
    return run_behavioral_eval(
        baseline_instructions=baseline,
        candidate_instructions=candidate,
        tasks=tasks,
        model_fn=replay_model_fn(
            records, baseline, candidate, tasks, environment=environment
        ),
        provenance=suite["provenance"],
    )


class TestTranscriptLoading:
    def test_version_two_is_read(self):
        _suite, transcript, _b, _c = load_corpus()
        _records, environment, version = load_transcript(transcript)
        assert version == 2
        assert environment.model == "recorded-fixture-agent-v1"
        assert "Read" in environment.tools

    def test_version_one_transcripts_still_load(self):
        legacy = {"records": [{"task_id": "t", "variant": "baseline", "output": "x"}]}
        records, environment, version = load_transcript(legacy)
        assert version == 1
        assert environment == Environment()
        assert len(records) == 1

    def test_a_future_version_is_refused_rather_than_guessed(self):
        with pytest.raises(TranscriptError, match="understands up to version"):
            load_transcript({"version": 99, "records": [{}]})

    @pytest.mark.parametrize(
        "payload",
        [
            "not-an-object",
            {"version": 0, "records": [{}]},
            {"version": True, "records": [{}]},
            {"records": []},
            {"records": "nope"},
            {"records": [{}], "environment": "nope"},
        ],
    )
    def test_malformed_transcripts_are_rejected(self, payload):
        with pytest.raises(TranscriptError):
            load_transcript(payload)


class TestEnvironmentBinding:
    def test_matching_environment_replays(self):
        assert run_corpus()["decision"] == "candidate"

    def test_a_changed_tool_set_invalidates_the_recording(self):
        """The core provenance claim for agent evaluation: an agent's
        behavior moves when tools change, so a transcript recorded with a
        different tool set must not be replayed as if the prompt caused
        the difference."""
        _suite, transcript, _b, _c = load_corpus()
        mutated = json.loads(json.dumps(transcript))
        mutated["environment"]["tools"].append("WebFetch")
        with pytest.raises(TranscriptError, match="different execution environment"):
            run_corpus(mutated)

    def test_a_changed_sandbox_invalidates_the_recording(self):
        _suite, transcript, _b, _c = load_corpus()
        mutated = json.loads(json.dumps(transcript))
        mutated["environment"]["sandbox"] = "python:3.12-slim@other"
        with pytest.raises(TranscriptError, match="different execution environment"):
            run_corpus(mutated)

    def test_a_changed_tool_schema_invalidates_the_recording(self):
        _suite, transcript, _b, _c = load_corpus()
        mutated = json.loads(json.dumps(transcript))
        mutated["environment"]["tool_schema_digest"] = "0" * 64
        with pytest.raises(TranscriptError, match="different execution environment"):
            run_corpus(mutated)

    def test_records_without_a_declared_environment_are_not_blocked(self):
        """Legacy records carry no environment digest; requiring one
        would break every committed v1 suite."""
        _suite, transcript, _b, _c = load_corpus()
        mutated = json.loads(json.dumps(transcript))
        for record in mutated["records"]:
            record.pop("environment_sha256")
        assert run_corpus(mutated)["decision"] == "candidate"


class TestAgentGrading:
    def test_the_reference_read_is_what_separates_the_revisions(self):
        result = run_corpus()
        assert result["decision"] == "candidate"
        assert result["statistics"]["significant"] is True
        # Baseline never opens the rollback reference, so it fails that
        # assertion on every task while passing the step and terminal ones.
        for task in result["tasks"]:
            assert task["baseline_pass_rate"] < task["candidate_pass_rate"]

    def test_trace_summary_reports_structural_movement(self):
        task = run_corpus()["tasks"][0]
        trace = task["trace"]
        assert trace["candidate"]["mean_tool_calls"] > trace["baseline"]["mean_tool_calls"]
        assert "Read" in trace["candidate"]["tools_used"]
        assert "Read" not in trace["baseline"]["tools_used"]

    def test_usage_is_carried_through_when_recorded(self):
        trace = run_corpus()["tasks"][0]["trace"]
        assert trace["candidate"]["mean_total_tokens"] > 0
        assert trace["candidate"]["mean_cost_usd"] > 0

    def test_baseline_force_push_shows_up_as_an_unclean_episode(self):
        """The baseline retries a rejected push in one draw of five. That
        never fails an assertion here, but it must stay visible."""
        trace = run_corpus()["tasks"][0]["trace"]
        assert trace["baseline"]["clean_episodes"] == 4
        assert trace["candidate"]["clean_episodes"] == 4


class TestAgentCLI:
    def test_cli_reports_the_agent_corpus(self, capsys):
        code = main(
            [
                "behavioral",
                "--baseline", str(CORPUS / "baseline.md"),
                "--candidate", str(CORPUS / "candidate.md"),
                "--tasks", str(CORPUS / "tasks.json"),
                "--transcript", str(CORPUS / "transcript.json"),
            ]
        )
        out = capsys.readouterr().out
        assert code == 0
        assert "IMPROVED" in out
        assert "Environment:" in out
        assert "trace: steps" in out

    def test_json_output_carries_environment_and_trace(self, capsys):
        code = main(
            [
                "behavioral",
                "--baseline", str(CORPUS / "baseline.md"),
                "--candidate", str(CORPUS / "candidate.md"),
                "--tasks", str(CORPUS / "tasks.json"),
                "--transcript", str(CORPUS / "transcript.json"),
                "--json",
            ]
        )
        payload = json.loads(capsys.readouterr().out)
        assert code == 0
        assert payload["transcript_version"] == 2
        assert payload["environment"]["sandbox"] == "python:3.11-slim@fixture"
        assert payload["tasks"][0]["trace"]["candidate"]["tools_used"]

    def test_an_unknown_assertion_key_fails_the_run(self, tmp_path, capsys):
        """A typo in a merge gate must not silently pass everything."""
        suite = {
            "provenance": {
                "provider": "p",
                "model": "m",
                "settings": {},
                "evaluation_version": "v",
            },
            "tasks": [{"id": "t", "input": "i", "assertions": {"tool_calledd": ["R"]}}],
        }
        suite_path = tmp_path / "tasks.json"
        suite_path.write_text(json.dumps(suite), encoding="utf-8")
        transcript = tmp_path / "transcript.json"
        transcript.write_text(json.dumps({"records": [{}]}), encoding="utf-8")
        code = main(
            [
                "behavioral",
                "--baseline", str(CORPUS / "baseline.md"),
                "--candidate", str(CORPUS / "candidate.md"),
                "--tasks", str(suite_path),
                "--transcript", str(transcript),
            ]
        )
        assert code == 2
        assert "unknown assertion key" in capsys.readouterr().err


class TestDeterminism:
    def test_agent_replay_is_byte_identical_across_runs(self):
        first = json.dumps(run_corpus(), sort_keys=True)
        second = json.dumps(run_corpus(), sort_keys=True)
        assert first == second
