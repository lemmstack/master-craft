"""Trace model: episodes, environments, and transcript compatibility."""
import pytest

from aiharness.trace import (
    TRANSCRIPT_VERSION,
    Environment,
    Episode,
    Step,
    ToolCall,
    TraceError,
    Usage,
    episode_from_text,
    episodes_from_record,
    tool_schema_digest,
)


class TestToolCall:
    def test_parses_a_full_call(self):
        call = ToolCall.from_dict(
            {"name": "Read", "arguments": {"path": "a.md"}, "result": "ok"}
        )
        assert call.name == "Read"
        assert call.arguments == {"path": "a.md"}
        assert call.error is False

    def test_round_trips_through_as_dict(self):
        call = ToolCall(name="Bash", arguments={"cmd": "ls"}, error=True)
        assert ToolCall.from_dict(call.as_dict()) == call

    @pytest.mark.parametrize(
        "payload",
        [
            "not-an-object",
            {},
            {"name": ""},
            {"name": "Read", "arguments": []},
            {"name": "Read", "result": 5},
            {"name": "Read", "error": "yes"},
        ],
    )
    def test_malformed_calls_are_rejected(self, payload):
        with pytest.raises(TraceError):
            ToolCall.from_dict(payload)


class TestStep:
    def test_defaults_to_an_assistant_turn(self):
        assert Step.from_dict({}).role == "assistant"

    def test_unknown_role_is_rejected(self):
        with pytest.raises(TraceError, match="unknown role"):
            Step.from_dict({"role": "narrator"})

    @pytest.mark.parametrize(
        "payload", ["nope", {"content": 5}, {"tool_calls": {}}]
    )
    def test_malformed_steps_are_rejected(self, payload):
        with pytest.raises(TraceError):
            Step.from_dict(payload)


class TestUsage:
    def test_absent_usage_is_not_recorded(self):
        assert Usage.from_dict(None).recorded is False

    def test_totals_add_up(self):
        usage = Usage.from_dict({"input_tokens": 10, "output_tokens": 5})
        assert usage.total_tokens == 15
        assert usage.recorded is True

    @pytest.mark.parametrize(
        "payload",
        [
            "nope",
            {"input_tokens": -1},
            {"input_tokens": True},
            {"cost_usd": -0.5},
            {"latency_ms": 1.5},
        ],
    )
    def test_malformed_usage_is_rejected(self, payload):
        with pytest.raises(TraceError):
            Usage.from_dict(payload)


class TestEpisode:
    def test_text_lifts_into_a_single_step_episode(self):
        episode = episode_from_text("hello")
        assert episode.final_output == "hello"
        assert episode.step_count == 1
        assert episode.tool_calls == []
        assert episode.clean is True

    def test_non_string_text_is_rejected(self):
        with pytest.raises(TraceError):
            episode_from_text(None)

    def test_tool_calls_flatten_in_invocation_order(self):
        episode = Episode.from_dict(
            {
                "steps": [
                    {"role": "assistant", "tool_calls": [{"name": "Read"}]},
                    {"role": "assistant", "tool_calls": [{"name": "Edit"}]},
                ]
            }
        )
        assert episode.tool_names == ["Read", "Edit"]

    def test_final_output_falls_back_to_the_last_assistant_prose(self):
        episode = Episode.from_dict(
            {
                "steps": [
                    {"role": "assistant", "content": "thinking"},
                    {"role": "tool", "content": "tool output"},
                    {"role": "assistant", "content": "the answer"},
                ]
            }
        )
        assert episode.final_output == "the answer"

    def test_an_errored_tool_call_is_not_clean(self):
        episode = Episode.from_dict(
            {"steps": [{"role": "assistant", "tool_calls": [{"name": "B", "error": True}]}]}
        )
        assert episode.clean is False

    def test_a_truncated_episode_is_not_clean(self):
        assert Episode.from_dict({"terminal": "max_steps"}).clean is False

    def test_unknown_terminal_state_is_rejected(self):
        with pytest.raises(TraceError, match="unknown terminal state"):
            Episode.from_dict({"terminal": "exploded"})

    @pytest.mark.parametrize(
        "payload",
        [
            5,
            {"steps": {}},
            {"final_output": 5},
            {"files_written": "a.md"},
            {"files_written": [5]},
        ],
    )
    def test_malformed_episodes_are_rejected(self, payload):
        with pytest.raises(TraceError):
            Episode.from_dict(payload)

    def test_round_trips_through_as_dict(self):
        original = Episode(
            steps=(Step(role="assistant", content="x", tool_calls=(ToolCall("R"),)),),
            final_output="x",
            usage=Usage(input_tokens=3, output_tokens=4),
            files_written=("out.txt",),
        )
        assert Episode.from_dict(original.as_dict()) == original


class TestEnvironment:
    def test_absent_environment_is_empty(self):
        assert Environment.from_dict(None) == Environment()

    def test_tools_are_order_insensitive(self):
        first = Environment.from_dict({"tools": ["b", "a"]})
        second = Environment.from_dict({"tools": ["a", "b"]})
        assert first.digest() == second.digest()

    def test_a_new_tool_changes_the_digest(self):
        """The point of the environment digest: adding a tool must
        invalidate recordings even when the prompt is byte-identical."""
        before = Environment.from_dict({"model": "m", "tools": ["Read"]})
        after = Environment.from_dict({"model": "m", "tools": ["Read", "Bash"]})
        assert before.digest() != after.digest()

    def test_a_schema_change_changes_the_digest(self):
        before = Environment.from_dict({"tool_schema_digest": tool_schema_digest({"a": 1})})
        after = Environment.from_dict({"tool_schema_digest": tool_schema_digest({"a": 2})})
        assert before.digest() != after.digest()

    def test_sandbox_is_part_of_identity(self):
        before = Environment.from_dict({"sandbox": "img:1"})
        after = Environment.from_dict({"sandbox": "img:2"})
        assert before.digest() != after.digest()

    def test_describe_is_human_readable(self):
        env = Environment.from_dict(
            {"model": "m-1", "tools": ["Read"], "sandbox": "img:1"}
        )
        described = env.describe()
        assert "m-1" in described and "1 tool" in described and "img:1" in described

    def test_describe_handles_an_empty_environment(self):
        assert "unspecified-model" in Environment().describe()

    @pytest.mark.parametrize(
        "payload",
        [
            "nope",
            {"model": 5},
            {"tools": "Read"},
            {"tools": [5]},
            {"tool_schema_digest": 5},
            {"sandbox": 5},
            {"settings": []},
        ],
    )
    def test_malformed_environments_are_rejected(self, payload):
        with pytest.raises(TraceError):
            Environment.from_dict(payload)


class TestEpisodesFromRecord:
    def test_v1_output_becomes_one_episode(self):
        episodes = episodes_from_record({"output": "a"}, "r", version=1)
        assert [ep.final_output for ep in episodes] == ["a"]

    def test_v1_samples_become_several_episodes(self):
        episodes = episodes_from_record({"samples": ["a", "b"]}, "r", version=1)
        assert [ep.final_output for ep in episodes] == ["a", "b"]

    def test_v1_redundant_but_agreeing_output_is_accepted(self):
        episodes = episodes_from_record({"samples": ["a"], "output": "a"}, "r", version=1)
        assert len(episodes) == 1

    def test_v1_disagreeing_output_and_samples_is_fatal(self):
        with pytest.raises(TraceError, match="disagree"):
            episodes_from_record({"samples": ["a"], "output": "b"}, "r", version=1)

    def test_v2_episodes_parse(self):
        episodes = episodes_from_record(
            {"episodes": [{"final_output": "x", "steps": [{"role": "assistant"}]}]}, "r"
        )
        assert episodes[0].final_output == "x"

    def test_mixing_episodes_with_text_forms_is_fatal(self):
        with pytest.raises(TraceError, match="mixes"):
            episodes_from_record({"episodes": [{}], "samples": ["a"]}, "r")

    @pytest.mark.parametrize(
        "payload",
        [{}, {"samples": []}, {"samples": [5]}, {"output": 5}, {"episodes": []}],
    )
    def test_malformed_records_are_rejected(self, payload):
        with pytest.raises(TraceError):
            episodes_from_record(payload, "r")


def test_transcript_version_is_two():
    assert TRANSCRIPT_VERSION == 2
