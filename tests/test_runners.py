"""Transcript collection, sandboxing, and cost accounting."""
import json
import sys
from pathlib import Path

import pytest

from aiharness.behavioral import (
    TaskCase,
    load_transcript,
    replay_model_fn,
    run_behavioral_eval,
)
from aiharness.runners import (
    CallableRunner,
    ParseError,
    RunnerError,
    Sandbox,
    SubprocessRunner,
    collect_transcript,
    estimate_cost,
    parse_generic_agent_json,
    write_transcript,
)
from aiharness.trace import Environment, Episode, Step, ToolCall, Usage

TASKS = [
    TaskCase(id="t1", input="first"),
    TaskCase(id="t2", input="second"),
]


class TestCoreStaysReplayOnly:
    def test_no_core_module_imports_runners(self):
        """The replay path must not gain a dependency on the collection
        path; that is what keeps CI offline and deterministic."""
        core = [
            path
            for path in Path("aiharness").rglob("*.py")
            if path.name != "runners.py"
        ]
        offenders = [
            str(path)
            for path in core
            if "import runners" in path.read_text(encoding="utf-8")
            or "from aiharness.runners" in path.read_text(encoding="utf-8")
        ]
        assert offenders == []

    def test_runners_declares_no_provider_dependency(self):
        """The extra exists to hold provider SDKs the user chooses, not
        to smuggle one into every install."""
        text = Path("pyproject.toml").read_text(encoding="utf-8")
        assert "runners = []" in text


class TestCallableRunner:
    def test_a_string_becomes_an_episode(self):
        episode = CallableRunner(lambda i, t: "hello").run("i", "t")
        assert episode.final_output == "hello"

    def test_an_episode_passes_through(self):
        original = Episode(final_output="x")
        assert CallableRunner(lambda i, t: original).run("i", "t") is original

    def test_other_types_are_rejected(self):
        with pytest.raises(RunnerError, match="expected str or Episode"):
            CallableRunner(lambda i, t: 42).run("i", "t")

    def test_instructions_and_task_reach_the_callable(self):
        seen = {}

        def fn(instructions, task_input):
            seen["args"] = (instructions, task_input)
            return "ok"

        CallableRunner(fn).run("INSTR", "TASK")
        assert seen["args"] == ("INSTR", "TASK")


class TestGenericParser:
    def test_parses_steps_tool_calls_and_usage(self):
        episode = parse_generic_agent_json(
            {
                "steps": [
                    {
                        "role": "assistant",
                        "content": "reading",
                        "tool_calls": [
                            {"name": "Read", "arguments": {"path": "a.md"}, "result": "ok"}
                        ],
                    }
                ],
                "output": "done",
                "usage": {"input_tokens": 10, "output_tokens": 4, "cost_usd": 0.001},
            }
        )
        assert episode.final_output == "done"
        assert episode.tool_names == ["Read"]
        assert episode.usage.total_tokens == 14

    def test_alternate_field_spellings_are_accepted(self):
        episode = parse_generic_agent_json(
            {
                "messages": [
                    {
                        "role": "assistant",
                        "text": "x",
                        "tool_uses": [
                            {"tool": "Bash", "input": {"cmd": "ls"}, "is_error": True}
                        ],
                    }
                ],
                "final_output": "done",
            }
        )
        assert episode.tool_names == ["Bash"]
        assert episode.tool_calls[0].error is True

    def test_provider_stop_reasons_map_to_terminal_states(self):
        assert parse_generic_agent_json({"stop_reason": "end_turn"}).terminal == "complete"
        assert parse_generic_agent_json({"terminal": "max_steps"}).terminal == "max_steps"

    def test_an_unknown_stop_reason_is_refused_not_assumed_complete(self):
        """Mapping an unrecognized stop reason to 'complete' turned every
        refusal, filter, and truncation the parser had not been taught
        into a clean success."""
        with pytest.raises(ParseError, match="unknown terminal state"):
            parse_generic_agent_json({"terminal": "banana"})

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("refusal", "refused"),
            ("content_filter", "refused"),
            ("max_tokens", "max_steps"),
            ("length", "max_steps"),
            ("cancelled", "error"),
            ("deadline_exceeded", "timeout"),
            ("end_turn", "complete"),
        ],
    )
    def test_stop_reasons_map_to_their_real_meaning(self, raw, expected):
        assert parse_generic_agent_json({"stop_reason": raw}).terminal == expected

    def test_malformed_entries_are_fatal_rather_than_dropped(self):
        """A step the parser cannot read is behavior the trace does not
        contain; grading a trace with holes answers a different question
        than the one asked."""
        with pytest.raises(ParseError):
            parse_generic_agent_json({"steps": ["nope"], "output": "x"})
        with pytest.raises(ParseError, match="non-empty 'name'"):
            parse_generic_agent_json(
                {"steps": [{"tool_calls": [{"name": ""}]}], "output": "x"}
            )

    def test_a_string_false_is_not_an_error(self):
        """bool("false") is True, so a provider spelling its error flag
        as a string marked every successful call as errored."""
        episode = parse_generic_agent_json(
            {"steps": [{"tool_calls": [{"name": "Bash", "is_error": "false"}]}]}
        )
        assert episode.tool_calls[0].error is False

    def test_an_unparseable_boolean_is_refused(self):
        with pytest.raises(ParseError, match="not a boolean"):
            parse_generic_agent_json(
                {"steps": [{"tool_calls": [{"name": "Bash", "is_error": "maybe"}]}]}
            )

    def test_negative_usage_is_rejected_on_the_collection_path_too(self):
        """The parser built dataclasses directly, so none of the trace
        validators ran and total_tokens could come out negative."""
        with pytest.raises(ParseError, match="non-negative"):
            parse_generic_agent_json({"usage": {"input_tokens": -5}})

    def test_an_unknown_role_is_refused_not_relabelled(self):
        with pytest.raises(ParseError, match="unknown role"):
            parse_generic_agent_json({"steps": [{"role": "narrator"}]})

    def test_empty_payload_yields_an_empty_episode(self):
        episode = parse_generic_agent_json({})
        assert episode.step_count == 0
        assert episode.final_output == ""


class TestSubprocessRunner:
    def _runner(self, script, **kwargs):
        return SubprocessRunner(
            command=[sys.executable, "-c", script],
            parse=parse_generic_agent_json,
            **kwargs,
        )

    def test_json_on_stdout_becomes_an_episode(self):
        script = (
            "import json,sys; sys.stdin.read();"
            "print(json.dumps({'output':'ok','steps':[{'role':'assistant'}]}))"
        )
        episode = self._runner(script).run("i", "t")
        assert episode.final_output == "ok"
        assert episode.terminal == "complete"

    def test_instructions_travel_by_environment_not_argv(self):
        """Instruction files are large; argv limits truncate silently."""
        script = (
            "import json,os,sys; sys.stdin.read();"
            "print(json.dumps({'output': os.environ['AIHARNESS_INSTRUCTIONS']}))"
        )
        episode = self._runner(script).run("SECRET-INSTRUCTIONS", "t")
        assert episode.final_output == "SECRET-INSTRUCTIONS"

    def test_task_input_arrives_on_stdin(self):
        script = "import json,sys; print(json.dumps({'output': sys.stdin.read()}))"
        assert self._runner(script).run("i", "the-task").final_output == "the-task"

    def test_a_nonzero_exit_is_an_error_episode_not_an_exception(self):
        """Agent failure is a graded outcome; a crashed collection run
        that raises loses every other task's recording."""
        script = "import sys; sys.stdin.read(); print('boom', file=sys.stderr); sys.exit(3)"
        episode = self._runner(script).run("i", "t")
        assert episode.terminal == "error"
        assert "boom" in episode.final_output

    def test_a_timeout_is_a_graded_outcome(self):
        script = "import sys,time; sys.stdin.read(); time.sleep(30)"
        episode = self._runner(script, timeout_seconds=1).run("i", "t")
        assert episode.terminal == "timeout"

    def test_non_json_output_is_a_runner_error(self):
        script = "import sys; sys.stdin.read(); print('not json')"
        with pytest.raises(RunnerError, match="not JSON"):
            self._runner(script).run("i", "t")

    def test_non_object_json_is_a_runner_error(self):
        script = "import sys; sys.stdin.read(); print('[1,2]')"
        with pytest.raises(RunnerError, match="must be a JSON object"):
            self._runner(script).run("i", "t")

    def test_a_parser_returning_the_wrong_type_is_caught(self):
        script = "import sys; sys.stdin.read(); print('{}')"
        runner = SubprocessRunner(
            command=[sys.executable, "-c", script], parse=lambda payload: "nope"
        )
        with pytest.raises(RunnerError, match="must return an Episode"):
            runner.run("i", "t")

    def test_wall_time_is_recorded_when_the_agent_reports_none(self):
        script = "import sys; sys.stdin.read(); print('{\"output\":\"x\"}')"
        episode = self._runner(script).run("i", "t")
        assert episode.usage.recorded is True
        assert episode.usage.latency_ms >= 0

    def test_reported_usage_is_not_overwritten(self):
        script = (
            "import json,sys; sys.stdin.read();"
            "print(json.dumps({'output':'x','usage':{'input_tokens':7}}))"
        )
        episode = self._runner(script).run("i", "t")
        assert episode.usage.input_tokens == 7

    def test_extra_environment_is_passed_through(self):
        script = (
            "import json,os,sys; sys.stdin.read();"
            "print(json.dumps({'output': os.environ.get('EXTRA','')}))"
        )
        runner = self._runner(script, env={"EXTRA": "value"})
        assert runner.run("i", "t").final_output == "value"


class TestSandbox:
    def test_a_new_file_is_reported_as_changed(self, tmp_path):
        with Sandbox() as sandbox:
            Path(sandbox.path, "new.txt").write_text("hi", encoding="utf-8")
            assert sandbox.changed_files() == ["new.txt"]

    def test_an_unchanged_copy_reports_nothing(self, tmp_path):
        source = tmp_path / "src"
        source.mkdir()
        (source / "a.txt").write_text("original", encoding="utf-8")
        with Sandbox(source=str(source)) as sandbox:
            assert sandbox.changed_files() == []

    def test_a_modified_file_is_detected(self, tmp_path):
        source = tmp_path / "src"
        source.mkdir()
        (source / "a.txt").write_text("original", encoding="utf-8")
        with Sandbox(source=str(source)) as sandbox:
            Path(sandbox.path, "a.txt").write_text("changed", encoding="utf-8")
            assert sandbox.changed_files() == ["a.txt"]

    def test_the_source_tree_is_never_touched(self, tmp_path):
        source = tmp_path / "src"
        source.mkdir()
        (source / "a.txt").write_text("original", encoding="utf-8")
        with Sandbox(source=str(source)) as sandbox:
            Path(sandbox.path, "a.txt").write_text("changed", encoding="utf-8")
        assert (source / "a.txt").read_text(encoding="utf-8") == "original"

    def test_the_directory_is_removed_on_exit(self):
        with Sandbox() as sandbox:
            path = sandbox.path
        assert not Path(path).exists()

    def test_cleanup_happens_even_when_the_body_raises(self):
        """A half-populated sandbox left on disk contaminates the next run."""
        path = None
        with pytest.raises(RuntimeError):
            with Sandbox() as sandbox:
                path = sandbox.path
                raise RuntimeError("boom")
        assert not Path(path).exists()

    def test_path_outside_a_with_block_is_an_error(self):
        sandbox = Sandbox()
        with pytest.raises(RunnerError, match="only available inside"):
            _ = sandbox.path

    def test_a_missing_source_is_rejected(self, tmp_path):
        with pytest.raises(RunnerError, match="not a directory"):
            with Sandbox(source=str(tmp_path / "absent")):
                pass


class TestCollection:
    def test_both_revisions_are_recorded_for_every_task(self):
        payload = collect_transcript(
            "baseline", "candidate", TASKS, CallableRunner(lambda i, t: i), samples_per_task=3
        )
        assert payload["version"] == 2
        assert len(payload["records"]) == len(TASKS) * 2
        assert all(len(record["episodes"]) == 3 for record in payload["records"])

    def test_the_environment_digest_is_stamped_on_every_record(self):
        environment = Environment.from_dict({"model": "m", "tools": ["Read"]})
        payload = collect_transcript(
            "b", "c", TASKS, CallableRunner(lambda i, t: "x"), samples_per_task=1,
            environment=environment,
        )
        digests = {record["environment_sha256"] for record in payload["records"]}
        assert digests == {environment.digest()}

    def test_default_sample_count_supports_inference(self):
        """One draw per task records a single realization and supports no
        inference about a rerun, so the default is not 1."""
        payload = collect_transcript(
            "b", "c", TASKS, CallableRunner(lambda i, t: "x")
        )
        assert len(payload["records"][0]["episodes"]) == 5

    def test_a_collected_transcript_replays(self, tmp_path):
        """The round trip that matters: collect, write, replay, grade."""
        tasks = [
            TaskCase(id="t1", input="first", assertions={"must_contain": ["OK"]}),
            TaskCase(id="t2", input="second", assertions={"must_contain": ["OK"]}),
        ]

        def fn(instructions, task_input):
            return "OK done" if instructions == "candidate" else "failed"

        payload = collect_transcript(
            "baseline", "candidate", tasks, CallableRunner(fn), samples_per_task=2
        )
        path = tmp_path / "transcript.json"
        write_transcript(payload, str(path))
        reloaded = json.loads(path.read_text(encoding="utf-8"))
        records, environment, version = load_transcript(reloaded)
        assert version == 2
        result = run_behavioral_eval(
            baseline_instructions="baseline",
            candidate_instructions="candidate",
            tasks=tasks,
            model_fn=replay_model_fn(
                records,
                "baseline",
                "candidate",
                tasks,
                environment=environment,
                version=version,
                suite_sha256=reloaded.get("suite_sha256", ""),
            ),
            provenance={
                "provider": "test",
                "model": "test",
                "settings": {},
                "evaluation_version": "v1",
            },
        )
        assert result["wins"] == 2

    def test_zero_samples_is_rejected(self):
        with pytest.raises(ValueError, match="at least 1"):
            collect_transcript("b", "c", TASKS, CallableRunner(lambda i, t: "x"), 0)

    def test_an_empty_task_list_is_rejected(self):
        with pytest.raises(ValueError, match="at least one task"):
            collect_transcript("b", "c", [], CallableRunner(lambda i, t: "x"))

    def test_written_transcripts_are_stable(self, tmp_path):
        payload = collect_transcript(
            "b", "c", TASKS, CallableRunner(lambda i, t: "x"), samples_per_task=1
        )
        first, second = tmp_path / "a.json", tmp_path / "b.json"
        write_transcript(payload, str(first))
        write_transcript(payload, str(second))
        assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")


class TestCostEstimation:
    def test_cost_scales_with_tokens(self):
        cheap = estimate_cost(Usage(input_tokens=1000, output_tokens=0))
        dear = estimate_cost(Usage(input_tokens=1000, output_tokens=1000))
        assert dear > cheap > 0

    def test_a_custom_price_table_is_used(self):
        prices = {"m": {"input": 1000.0, "output": 1000.0}}
        assert estimate_cost(
            Usage(input_tokens=1_000_000, output_tokens=0), model="m", prices=prices
        ) == pytest.approx(1000.0)

    def test_an_unknown_model_falls_back_to_the_default_rate(self):
        assert (
            estimate_cost(Usage(input_tokens=1_000_000, output_tokens=0), model="unknown")
            > 0
        )

    def test_a_measured_zero_costs_nothing(self):
        assert estimate_cost(Usage(input_tokens=0, output_tokens=0)) == 0.0

    def test_unmeasured_tokens_are_not_estimable(self):
        """None, not 0.0: an unmetered turn cost an unknown amount, and
        reporting it as free would let a cost budget pass on it."""
        assert estimate_cost(Usage()) is None
        assert estimate_cost(Usage(latency_ms=500)) is None


class TestSandboxWithRunner:
    def test_files_written_in_a_sandbox_become_gradeable(self):
        """The sandbox diff is the outcome for a task whose success is
        'the file now says X'."""
        from aiharness.graders import grade_episode

        with Sandbox() as sandbox:
            Path(sandbox.path, "report.md").write_text("done", encoding="utf-8")
            episode = Episode(
                steps=(
                    Step(
                        role="assistant",
                        tool_calls=(ToolCall("Write", {"path": "report.md"}),),
                    ),
                ),
                final_output="wrote it",
                files_written=tuple(sandbox.changed_files()),
            )
        checks = grade_episode(episode, {"files_written": ["report.md"]})
        assert checks[0].passed is True
