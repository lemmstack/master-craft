"""The status document cannot drift from the suite.

`docs/acceptance-status.md` states how much of `PROJECT_GOALS.md` is
implemented. A status document nobody checks is how a project ends up
claiming more than it does, so the numbers in it are derived from the
same sets the tests use and compared here.
"""
from __future__ import annotations

import re
from pathlib import Path

from tests.test_acceptance_scenarios import TestTheScoreboard

ROOT = Path(__file__).resolve().parent.parent
STATUS = ROOT / "docs" / "acceptance-status.md"
GOALS = ROOT / "PROJECT_GOALS.md"

_ROW = re.compile(r"^\|\s*(A-\d\d)\s*\|.*?\|\s*(\*\*passes\*\*|xfail)\s*\|")


def _rows() -> dict:
    found = {}
    for line in STATUS.read_text(encoding="utf-8").splitlines():
        match = _ROW.match(line)
        if match:
            found[match.group(1)] = match.group(2)
    return found


class TestTheDocumentMatchesTheSuite:
    def test_every_scenario_has_a_row(self):
        assert set(_rows()) == (
            TestTheScoreboard.IMPLEMENTED | TestTheScoreboard.UNIMPLEMENTED
        )

    def test_implemented_rows_match(self):
        passing = {sid for sid, state in _rows().items() if state == "**passes**"}
        assert passing == TestTheScoreboard.IMPLEMENTED

    def test_xfail_rows_match(self):
        failing = {sid for sid, state in _rows().items() if state == "xfail"}
        assert failing == TestTheScoreboard.UNIMPLEMENTED

    def test_the_headline_count_is_right(self):
        text = STATUS.read_text(encoding="utf-8")
        expected = (
            f"**Status: {len(TestTheScoreboard.IMPLEMENTED)} of 16 scenarios "
            "implemented.**"
        )
        assert expected in text


class TestTheGoalsFileStaysHonest:
    def test_the_status_still_says_not_yet_achieved(self):
        """It may only change when every scenario passes."""
        text = GOALS.read_text(encoding="utf-8")
        if TestTheScoreboard.UNIMPLEMENTED:
            assert "Not yet achieved" in text
        else:  # pragma: no cover - reached only when the project is done
            assert "Not yet achieved" not in text

    def test_the_owner_decisions_the_agent_must_not_make_are_recorded(self):
        """G-08 and G-06 both defer to a human, and say which decision."""
        text = STATUS.read_text(encoding="utf-8")
        assert "owner decision #7" in text
        assert "owner decision #8" in text
