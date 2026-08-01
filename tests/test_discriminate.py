"""The proof, pinned.

``docs/discrimination-report.md`` is the artifact this whole change
exists to produce, and a committed report that nothing regenerates is a
claim about a version of the code that may no longer exist. These tests
regenerate it and fail on any drift, so the numbers in the repository are
always the numbers the current source produces.

The headline assertions are deliberately one-sided. ``silently_wrong == 0``
is pinned exactly, because that is the property being claimed. The lexical
layer's accuracy is asserted only as a *ceiling* — if it improves, that is
good news and not something a test should block, but a jump would mean the
corpus stopped being adversarial and someone needs to look.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from aiharness.cli import main
from aiharness.discriminate import (
    CorpusError,
    discrimination_gate,
    load_corpus,
    render_markdown,
    run_discrimination,
)

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "benchmarks" / "adversarial" / "manifest.json"
REPORT = ROOT / "docs" / "discrimination-report.md"


@pytest.fixture(scope="module")
def payload() -> dict:
    return run_discrimination(str(CORPUS))


class TestTheClaim:
    """What the change-evidence layer is asserted to guarantee."""

    def test_nothing_is_silently_wrong(self, payload):
        silent = [
            result["id"]
            for family in payload["families"]
            for result in family["pairs_detail"]
            if result["outcome"] == "silently_wrong"
        ]
        assert silent == [], (
            f"{len(silent)} pair(s) were ranked wrongly with nothing said: "
            f"{silent}"
        )

    def test_honest_coverage_is_total(self, payload):
        assert payload["headline"]["honest_coverage"]["rate"] == 1.0

    def test_the_gate_passes_at_its_strictest(self, payload):
        passed, reason = discrimination_gate(payload)
        assert passed, reason

    def test_the_decision_layer_is_what_carries_it(self, payload):
        """Without it, most of the corpus is a silent acceptance.

        The before-and-after in one assertion: the same pairs, the same
        lexical score, and the difference is only whether the gate
        refused what no layer could rank.
        """
        head = payload["headline"]
        without = head["silently_wrong_without_evidence_layer"]["count"]
        assert without >= 10, (
            "the corpus is no longer adversarial — the lexical layer now "
            f"ranks all but {without} pairs on its own"
        )
        assert head["declared"]["count"] == without

    def test_every_declared_pair_was_actually_refused(self, payload):
        """P6-08: the metric measures the gate, not the presence of a log line."""
        for family in payload["families"]:
            for result in family["pairs_detail"]:
                if result["outcome"] == "declared":
                    assert result["strict_decision"] == "fail", result["id"]


class TestMeasuredLimits:
    """The numbers that document what the lexical layer cannot do."""

    def test_semantic_inversion_defeats_the_lexical_score(self, payload):
        family = _family(payload, "semantic_inversion")
        assert family["static_lexical_ranked"]["count"] == 0
        assert family["declared"]["count"] == family["pairs"]

    def test_additive_padding_defeats_the_lexical_score(self, payload):
        family = _family(payload, "additive_padding")
        assert family["static_lexical_ranked"]["count"] == 0
        assert family["declared"]["count"] == family["pairs"]

    def test_the_authoritative_control_ranks_everything(self, payload):
        """If this regresses, the instrument is broken, not the subject."""
        family = _family(payload, "authoritative")
        assert family["correct"]["count"] == family["pairs"]
        assert family["static_authoritative_ranked"]["count"] == family["pairs"]

    def test_every_family_is_reportable(self, payload):
        for family in payload["families"]:
            assert family["reportable"], family["note"]

    def test_clone_families_are_counted_as_one_construction(self, payload):
        """P6-10. Six fixtures from one template are one observation.

        The rates used to carry Wilson intervals, which describe sampling
        error over a sample that was never drawn — the same
        pseudo-replication ``stats.py`` refuses everywhere else.
        """
        assert _family(payload, "semantic_inversion")["independent_clusters"] == 1
        assert _family(payload, "additive_padding")["independent_clusters"] == 1
        assert _family(payload, "authoritative")["independent_clusters"] == 5
        assert payload["independent_clusters"] == 7

    def test_no_interval_is_reported(self, payload):
        for entry in payload["headline"].values():
            assert "ci95" not in entry


class TestReportIsCurrent:
    def test_the_committed_report_matches_a_fresh_run(self, payload):
        assert REPORT.read_text(encoding="utf-8") == render_markdown(payload), (
            "docs/discrimination-report.md is stale; regenerate it with "
            "`aiharness discriminate --markdown docs/discrimination-report.md`"
        )

    def test_the_report_states_its_scope(self, payload):
        text = render_markdown(payload)
        assert "not evidence about any model" in text
        assert "constructed" in text

    def test_rendering_is_deterministic(self, payload):
        assert render_markdown(payload) == render_markdown(payload)


class TestCorpusValidation:
    def _write(self, tmp_path: Path, manifest: dict) -> str:
        path = tmp_path / "manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return str(path)

    def test_missing_file_is_an_error(self, tmp_path):
        with pytest.raises(CorpusError, match="could not read"):
            load_corpus(str(tmp_path / "absent.json"))

    def test_non_object_manifest_is_an_error(self, tmp_path):
        path = tmp_path / "manifest.json"
        path.write_text("[]", encoding="utf-8")
        with pytest.raises(CorpusError, match="must be a JSON object"):
            load_corpus(str(path))

    def test_empty_pairs_is_an_error(self, tmp_path):
        with pytest.raises(CorpusError, match="non-empty 'pairs'"):
            load_corpus(self._write(tmp_path, {"pairs": []}))

    def test_a_pair_must_be_an_object(self, tmp_path):
        with pytest.raises(CorpusError, match="not an object"):
            load_corpus(self._write(tmp_path, {"pairs": ["nope"]}))

    def test_missing_field_is_an_error(self, tmp_path):
        with pytest.raises(CorpusError, match="'truth'"):
            load_corpus(
                self._write(
                    tmp_path,
                    {
                        "pairs": [
                            {
                                "id": "x",
                                "family": "f",
                                "oracle": "construction",
                                "baseline": "a.md",
                                "candidate": "b.md",
                                "path_hint": "skills/x/SKILL.md",
                            }
                        ]
                    },
                )
            )

    def test_unknown_truth_is_an_error(self, tmp_path):
        with pytest.raises(CorpusError, match="unknown truth"):
            load_corpus(self._write(tmp_path, {"pairs": [_pair(truth="better?")]}))

    def test_duplicate_ids_are_an_error(self, tmp_path):
        with pytest.raises(CorpusError, match="duplicate pair id"):
            load_corpus(self._write(tmp_path, {"pairs": [_pair(), _pair()]}))


class TestGate:
    def test_an_empty_corpus_fails(self):
        empty = {"pairs": 0, "headline": {}, "families": []}
        passed, reason = discrimination_gate(empty)
        assert not passed and "no pairs" in reason

    def test_a_silent_failure_fails_the_gate(self):
        payload = {
            "pairs": 1,
            "headline": {
                "silently_wrong": {"count": 1},
                "honest_coverage": {"rate": 0.0},
            },
            "families": [
                {
                    "pairs_detail": [
                        {"id": "bad-pair", "outcome": "silently_wrong"}
                    ]
                }
            ],
        }
        passed, reason = discrimination_gate(payload)
        assert not passed
        assert "bad-pair" in reason

    def test_a_coverage_floor_can_fail_alone(self):
        payload = {
            "pairs": 2,
            "headline": {
                "silently_wrong": {"count": 0},
                "honest_coverage": {"rate": 0.5},
            },
            "families": [],
        }
        passed, reason = discrimination_gate(payload, min_honest_coverage=0.9)
        assert not passed and "honest coverage" in reason


class TestSmallFamiliesAreNotReported:
    def test_a_family_below_the_floor_is_marked(self):
        payload = run_discrimination(str(CORPUS), min_pairs=99)
        assert all(not family["reportable"] for family in payload["families"])
        assert all("are needed" in family["note"] for family in payload["families"])


class TestCLI:
    def test_the_command_passes_and_prints_the_headline(self, capsys):
        assert main(["discriminate", "--corpus", str(CORPUS)]) == 0
        out = capsys.readouterr().out
        assert "Honest coverage: 16/16" in out
        assert "independent construction" in out
        assert "Gate: PASS" in out

    def test_json_output_carries_the_scope_statement(self, capsys):
        assert main(["discriminate", "--corpus", str(CORPUS), "--json"]) == 0
        body = json.loads(capsys.readouterr().out)
        assert body["kind"] == "discrimination"
        assert body["scope"].startswith("These pairs are constructed")
        assert body["gate"]["passed"] is True

    def test_markdown_is_written_where_asked(self, tmp_path, capsys):
        out = tmp_path / "report.md"
        assert main(
            ["discriminate", "--corpus", str(CORPUS), "--markdown", str(out)]
        ) == 0
        capsys.readouterr()
        assert "# Discrimination report" in out.read_text(encoding="utf-8")

    def test_a_bad_corpus_is_a_usage_error(self, tmp_path, capsys):
        assert main(["discriminate", "--corpus", str(tmp_path / "nope.json")]) == 2
        assert "error:" in capsys.readouterr().err

    def test_the_gate_can_be_made_to_fail(self, capsys):
        """A floor above what the corpus can reach must exit non-zero.

        Otherwise the gate is decorative, which is the failure mode the
        trigger gate had before it was fixed.
        """
        code = main(
            [
                "discriminate",
                "--corpus", str(CORPUS),
                "--min-honest-coverage", "1.0",
                "--max-silently-wrong", "-1",
            ]
        )
        assert code == 1
        assert "Gate: FAIL" in capsys.readouterr().out


def _family(payload: dict, name: str) -> dict:
    for family in payload["families"]:
        if family["family"] == name:
            return family
    raise AssertionError(f"family {name!r} is not in the report")


def _pair(**overrides) -> dict:
    pair = {
        "id": "x",
        "family": "f",
        "oracle": "construction",
        "truth": "candidate_worse",
        "baseline": "a.md",
        "candidate": "b.md",
        "path_hint": "skills/x/SKILL.md",
    }
    pair.update(overrides)
    return pair
