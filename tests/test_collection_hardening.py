"""Collection: counterbalancing, isolation, redaction, and cost."""
import json
import os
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
    RunnerError,
    SubprocessRunner,
    WorkspaceCopy,
    collect_transcript,
    collection_schedule,
    looks_like_secret,
    parse_generic_agent_json,
    redact,
    scan_for_secrets,
    write_transcript,
)
from aiharness.trace import Environment, Episode, Step, ToolCall, Usage

PROVENANCE = {
    "provider": "test",
    "model": "test-model",
    "settings": {},
    "evaluation_version": "1",
}
TASKS = [
    TaskCase(id="t1", input="first", assertions={"must_contain": ["OK"]}),
    TaskCase(id="t2", input="second", assertions={"must_contain": ["OK"]}),
]


class TestCounterbalancing:
    def test_revisions_interleave_rather_than_running_in_blocks(self):
        """Running every baseline before every candidate confounds the
        revision with whatever drifted in between — a model version
        rolling forward, a provider slowing under load."""
        schedule = collection_schedule(TASKS, samples_per_task=3, seed=1)
        variants = [step["variant"] for step in schedule]
        # The old order was 6 baselines then 6 candidates. Any adjacent
        # pair being different proves the blocks are broken up.
        assert any(a != b for a, b in zip(variants, variants[1:], strict=False))
        assert variants.count("baseline") == variants.count("candidate")

    def test_both_revisions_run_within_each_block(self):
        schedule = collection_schedule(TASKS, samples_per_task=2, seed=7)
        for task in TASKS:
            for sample in range(2):
                block = [
                    step["variant"]
                    for step in schedule
                    if step["task_id"] == task.id and step["sample"] == sample
                ]
                assert sorted(block) == ["baseline", "candidate"]

    def test_the_order_is_seeded_and_recorded(self):
        first = collection_schedule(TASKS, 3, seed=42)
        assert first == collection_schedule(TASKS, 3, seed=42)
        payload = collect_transcript(
            "baseline", "candidate", TASKS, CallableRunner(lambda i, t: "OK"),
            samples_per_task=2, provenance=PROVENANCE, seed=42,
        )
        assert payload["collection"]["seed"] == 42
        assert payload["collection"]["counterbalanced"] is True
        assert len(payload["collection"]["order"]) == 8


class TestFailuresDoNotDiscardWork:
    def test_one_bad_draw_keeps_every_other_recording(self):
        """Raising lost every episode already collected and paid for."""
        calls = {"n": 0}

        def flaky(instructions, task_input):
            calls["n"] += 1
            if calls["n"] == 3:
                raise RuntimeError("provider hiccup")
            return "OK"

        payload = collect_transcript(
            "baseline", "candidate", TASKS, CallableRunner(flaky),
            samples_per_task=2, provenance=PROVENANCE,
        )
        recorded = sum(len(record["episodes"]) for record in payload["records"])
        assert recorded == 8
        assert len(payload["collection"]["failures"]) == 1
        errored = [
            episode
            for record in payload["records"]
            for episode in record["episodes"]
            if episode["terminal"] == "error"
        ]
        assert len(errored) == 1
        assert "provider hiccup" in errored[0]["final_output"]


class TestProcessEnvironment:
    def _echo(self, variable):
        return SubprocessRunner(
            command=[
                sys.executable,
                "-c",
                "import json,os,sys;sys.stdin.read();"
                f"print(json.dumps({{'output': os.environ.get({variable!r}, '')}}))",
            ],
            parse=parse_generic_agent_json,
            timeout_seconds=30,
        )

    def test_host_credentials_do_not_reach_the_agent(self, monkeypatch):
        """An agent CLI runs model-directed code; a CI runner's
        environment holds cloud credentials and signing keys."""
        monkeypatch.setenv("AIHARNESS_TEST_API_TOKEN", "sk-not-a-real-secret")
        episode = self._echo("AIHARNESS_TEST_API_TOKEN").run("i", "t")
        assert episode.final_output == ""

    def test_the_runtime_allowlist_still_reaches_the_agent(self):
        assert self._echo("PATH").run("i", "t").final_output == os.environ["PATH"]

    def test_inheritance_is_opt_in(self, monkeypatch):
        monkeypatch.setenv("AIHARNESS_TEST_PLAIN", "visible")
        runner = self._echo("AIHARNESS_TEST_PLAIN")
        runner.inherit_env = True
        assert runner.run("i", "t").final_output == "visible"

    def test_explicit_env_is_passed(self):
        runner = self._echo("AIHARNESS_TEST_EXPLICIT")
        runner.env = {"AIHARNESS_TEST_EXPLICIT": "given"}
        assert runner.run("i", "t").final_output == "given"


class TestFabricatedUsage:
    def test_a_timed_out_run_does_not_pass_a_token_budget(self):
        """The timeout path filled in a whole usage object, so tokens and
        cost sat at a hard zero and every budget on a run that never
        finished reported that it stayed within limits."""
        from aiharness.graders import grade_episode

        runner = SubprocessRunner(
            command=[sys.executable, "-c", "import time; time.sleep(5)"],
            parse=parse_generic_agent_json,
            timeout_seconds=1,
        )
        episode = runner.run("i", "t")
        assert episode.terminal == "timeout"
        assert episode.usage.latency_measured is True
        assert episode.usage.tokens_measured is False
        check = next(
            c for c in grade_episode(episode, {"max_total_tokens": 100})
            if c.id == "max_total_tokens"
        )
        assert check.status == "skipped"
        assert check.satisfies_gate is False


class TestRedaction:
    def test_credential_shaped_fields_are_dropped(self):
        cleaned = redact({"api_key": "abc", "path": "x.md"})
        assert cleaned == {"api_key": "[redacted]", "path": "x.md"}

    def test_credential_shaped_values_are_masked_anywhere(self):
        cleaned = redact({"stderr": "failed with sk-abcdefghij0123456789 in scope"})
        assert "sk-abcdefghij0123456789" not in cleaned["stderr"]

    def test_telemetry_fields_are_not_redacted(self):
        """input_tokens contains "token"; redacting it replaces an
        integer with a string, and the transcript collection just wrote
        then fails validation on read."""
        assert looks_like_secret("input_tokens") is False
        assert looks_like_secret("max_total_tokens") is False
        assert looks_like_secret("api_token") is True
        cleaned = redact({"usage": {"input_tokens": 10, "output_tokens": 5}})
        assert cleaned["usage"] == {"input_tokens": 10, "output_tokens": 5}

    def test_a_transcript_that_still_leaks_is_not_written(self, tmp_path, monkeypatch):
        """The next step in every documented workflow is git add."""
        monkeypatch.setattr("aiharness.runners.redact", lambda payload, extra=(): payload)
        payload = {"records": [{"note": "ghp_abcdefghijklmnopqrst"}]}
        with pytest.raises(RunnerError, match="credential-shaped"):
            write_transcript(payload, str(tmp_path / "t.json"))

    def test_scan_reports_where_the_leak_is(self):
        found = scan_for_secrets({"a": [{"b": "AKIAIOSFODNN7EXAMPLE"}]})
        assert found == ["a[0].b"]

    def test_collection_round_trips_after_redaction(self, tmp_path):
        """The bindings and the telemetry must both survive, or the file
        that was just collected cannot be replayed."""
        def fn(instructions, task_input):
            text = "OK done" if instructions == "candidate" else "no"
            return Episode(
                steps=(
                    Step(
                        role="assistant",
                        content=text,
                        tool_calls=(
                            ToolCall(
                                name="Bash",
                                arguments={
                                    "api_token": "sk-abcdefghij0123456789",
                                    "path": "x.md",
                                },
                            ),
                        ),
                    ),
                ),
                final_output=text,
                usage=Usage(input_tokens=100, output_tokens=50),
            )

        environment = Environment(model="demo", tools=("Bash",))
        payload = collect_transcript(
            "baseline", "candidate", TASKS, CallableRunner(fn),
            samples_per_task=2, environment=environment, provenance=PROVENANCE,
        )
        path = tmp_path / "t.json"
        write_transcript(payload, str(path))
        written = json.loads(path.read_text(encoding="utf-8"))

        arguments = written["records"][0]["episodes"][0]["steps"][0]["tool_calls"][0]
        assert arguments["arguments"]["api_token"] == "[redacted]"
        assert arguments["arguments"]["path"] == "x.md"
        assert written["records"][0]["episodes"][0]["usage"]["input_tokens"] == 100

        records, environment, version = load_transcript(written)
        result = run_behavioral_eval(
            "baseline", "candidate", TASKS,
            model_fn=replay_model_fn(
                records, "baseline", "candidate", TASKS,
                environment=environment, version=version,
                suite_sha256=written.get("suite_sha256", ""),
            ),
            provenance=PROVENANCE,
        )
        assert len(result["tasks"]) == 2


class TestCostEstimation:
    def test_cost_is_estimated_when_only_tokens_were_reported(self):
        def fn(instructions, task_input):
            return Episode(
                final_output="OK", usage=Usage(input_tokens=1000, output_tokens=500)
            )

        payload = collect_transcript(
            "baseline", "candidate", TASKS, CallableRunner(fn),
            samples_per_task=1, provenance=PROVENANCE,
        )
        usage = payload["records"][0]["episodes"][0]["usage"]
        assert usage["cost_usd"] > 0
        assert payload["collection"]["price_table"] == ["default"]

    def test_a_reported_cost_is_preferred_over_an_estimate(self):
        def fn(instructions, task_input):
            return Episode(
                final_output="OK",
                usage=Usage(input_tokens=1000, output_tokens=500, cost_usd=0.42),
            )

        payload = collect_transcript(
            "baseline", "candidate", TASKS, CallableRunner(fn),
            samples_per_task=1, provenance=PROVENANCE,
        )
        assert payload["records"][0]["episodes"][0]["usage"]["cost_usd"] == 0.42


class TestWorkspaceCopy:
    def test_deletions_appear_in_the_diff(self, tmp_path):
        """An agent that deletes the file it was told to update is an
        outcome; a diff over surviving paths cannot see it."""
        source = tmp_path / "src"
        source.mkdir()
        (source / "keep.md").write_text("a", encoding="utf-8")
        (source / "gone.md").write_text("b", encoding="utf-8")
        with WorkspaceCopy(source=str(source)) as workspace:
            os.remove(Path(workspace.path) / "gone.md")
            assert workspace.diff()["deleted"] == ["gone.md"]

    def test_a_same_size_same_mtime_rewrite_is_detected(self, tmp_path):
        """mtime plus size misses a same-length edit inside one
        filesystem timestamp tick — the edit an agent makes to a config
        value."""
        source = tmp_path / "src"
        source.mkdir()
        (source / "config.yaml").write_text("mode: a", encoding="utf-8")
        with WorkspaceCopy(source=str(source)) as workspace:
            target = Path(workspace.path) / "config.yaml"
            stat = target.stat()
            target.write_text("mode: b", encoding="utf-8")
            os.utime(target, (stat.st_atime, stat.st_mtime))
            assert workspace.diff()["modified"] == ["config.yaml"]

    def test_symlinks_are_recorded_not_followed(self, tmp_path):
        source = tmp_path / "src"
        source.mkdir()
        (source / "real.md").write_text("x", encoding="utf-8")
        with WorkspaceCopy(source=str(source)) as workspace:
            link = Path(workspace.path) / "link.md"
            link.symlink_to("/etc/hostname")
            changes = workspace.diff()
            assert "link.md" in changes["symlinks"]

    def test_it_is_wired_into_collection(self, tmp_path):
        """Collection never used it, so a side-effecting task ran against
        whatever directory the collector happened to be in."""
        source = tmp_path / "project"
        source.mkdir()
        (source / "out.txt").write_text("before", encoding="utf-8")
        written = {"n": 0}

        def fn(instructions, task_input):
            written["n"] += 1
            return "OK"

        payload = collect_transcript(
            "baseline", "candidate", TASKS[:1], CallableRunner(fn),
            samples_per_task=1, provenance=PROVENANCE,
            workspace_source=str(source),
        )
        assert payload["collection"]["workspace_source"] == str(source)
        assert written["n"] == 2

    def test_cleanup_happens_even_on_failure(self, tmp_path):
        source = tmp_path / "src"
        source.mkdir()
        workspace = WorkspaceCopy(source=str(source))
        with pytest.raises(ValueError):
            with workspace:
                path = workspace.path
                raise ValueError("boom")
        assert not Path(path).exists()

    def test_the_old_name_still_resolves(self):
        from aiharness.runners import Sandbox

        assert Sandbox is WorkspaceCopy
