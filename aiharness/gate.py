"""One decision object, rendered many ways.

A command that computes its exit status in one place, its console text in
another, and its JUnit failures in a third will eventually disagree with
itself — and it did: a trigger run emitted failing JUnit cases for
error-severity catalog findings while exiting ``0``, and a behavioral run
could publish per-task failures under a suite that passed.

Whoever consumes the result — a reviewer reading a terminal, a merge
queue reading an exit code, a code-scanning dashboard reading SARIF —
has to be told the same thing. So the policy is evaluated once into a
:class:`GateDecision`, and every surface renders *that*.

The four states are distinct on purpose:

``pass``          the run demonstrated what it set out to
``fail``          the run demonstrated a problem, and the gate closes
``inconclusive``  the evidence does not decide; not a failure, and not a
                  pass either — this is what a small honest suite reports
``advisory``      findings worth reading that were never meant to gate
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

#: Process exit codes. Kept here so the renderers and the CLI cannot
#: drift apart on what "failed" means numerically.
EXIT_OK = 0
EXIT_GATE_FAILED = 1
EXIT_USAGE_ERROR = 2

STATUS_PASS = "pass"
STATUS_FAIL = "fail"
STATUS_INCONCLUSIVE = "inconclusive"
STATUS_ADVISORY = "advisory"
STATUSES = (STATUS_PASS, STATUS_FAIL, STATUS_INCONCLUSIVE, STATUS_ADVISORY)

#: Statuses that do not close the gate. Inconclusive is here deliberately:
#: failing on an absence of evidence would punish every suite too small
#: to reach significance, which is most of them at first.
_PASSING = (STATUS_PASS, STATUS_INCONCLUSIVE, STATUS_ADVISORY)


@dataclass(frozen=True)
class GateDecision:
    """The single verdict a run produces.

    ``reason`` is written for a human who sees only this line in a CI
    summary, so it says what happened and against which threshold rather
    than restating the status.
    """

    status: str
    reason: str
    gate: Optional[str] = None
    thresholds: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(
                f"unknown gate status {self.status!r}; known: {list(STATUSES)}"
            )
        if self.status == STATUS_FAIL and not self.gate:
            raise ValueError("a failing decision must name the gate that closed")

    @property
    def passed(self) -> bool:
        """Whether this decision lets the run through."""
        return self.status in _PASSING

    @property
    def exit_code(self) -> int:
        return EXIT_OK if self.passed else EXIT_GATE_FAILED

    @classmethod
    def ok(cls, reason: str, **thresholds: Any) -> "GateDecision":
        return cls(status=STATUS_PASS, reason=reason, thresholds=thresholds)

    @classmethod
    def failed(cls, gate: str, reason: str, **thresholds: Any) -> "GateDecision":
        return cls(
            status=STATUS_FAIL, reason=reason, gate=gate, thresholds=thresholds
        )

    @classmethod
    def inconclusive(cls, reason: str, **thresholds: Any) -> "GateDecision":
        return cls(
            status=STATUS_INCONCLUSIVE, reason=reason, thresholds=thresholds
        )

    @classmethod
    def advisory(cls, reason: str, **thresholds: Any) -> "GateDecision":
        return cls(status=STATUS_ADVISORY, reason=reason, thresholds=thresholds)

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "passed": self.passed,
            "gate": self.gate,
            "reason": self.reason,
            "thresholds": dict(self.thresholds),
            "exit_code": self.exit_code,
        }


def worst(*decisions: Optional["GateDecision"]) -> GateDecision:
    """Combine decisions, keeping the most severe.

    Severity order is fail > inconclusive > advisory > pass. A run that
    fails one gate and passes another has failed; a run that is
    inconclusive somewhere and passing elsewhere has not established its
    claim, and saying so is more useful than reporting the half that
    worked.
    """
    present = [decision for decision in decisions if decision is not None]
    if not present:
        return GateDecision.ok("nothing to evaluate")
    order = {
        STATUS_FAIL: 3,
        STATUS_INCONCLUSIVE: 2,
        STATUS_ADVISORY: 1,
        STATUS_PASS: 0,
    }
    return max(present, key=lambda decision: order[decision.status])
