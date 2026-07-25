"""Inline suppression comments.

A resource may suppress a *heuristic* rule with an HTML comment carrying
a mandatory rationale::

    <!-- aiharness-ignore robustness.placeholders reason="documents template syntax" -->
    <!-- aiharness-ignore clarity.hedging reason="conditional guidance" expires="2026-12-31" -->

Rules:
- ``reason`` is required; a suppression without one is recorded but NOT
  applied.
- ``expires`` is optional. Expiry is only enforced when the caller
  supplies an ``as_of`` date (e.g. CI passing today's date) — the
  default keeps analysis a pure function of the text.
- Error-severity schema/repository findings are never suppressible.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

_SUPPRESS_RE = re.compile(
    r"<!--\s*aiharness-ignore\s+([\w.-]+)"
    r"(?:\s+reason=\"([^\"]*)\")?"
    r"(?:\s+expires=\"(\d{4}-\d{2}-\d{2})\")?"
    r"\s*-->"
)


@dataclass
class Suppression:
    rule_id: str
    reason: str
    expires: Optional[str]
    applied: bool
    note: str = ""

    def as_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "reason": self.reason,
            "expires": self.expires,
            "applied": self.applied,
            "note": self.note,
        }


def parse_suppressions(text: str, as_of: Optional[str] = None) -> List[Suppression]:
    """Extract suppressions from a document. ``as_of`` (ISO date string)
    enables expiry enforcement; comparison is lexicographic, which is
    correct for ISO dates."""
    out: List[Suppression] = []
    for rule_id, reason, expires in _SUPPRESS_RE.findall(text):
        reason = (reason or "").strip()
        if not reason:
            out.append(
                Suppression(
                    rule_id, "", expires or None, applied=False,
                    note="suppression ignored: reason is required",
                )
            )
            continue
        if expires and as_of and as_of > expires:
            out.append(
                Suppression(
                    rule_id, reason, expires, applied=False,
                    note=f"suppression expired on {expires}",
                )
            )
            continue
        out.append(Suppression(rule_id, reason, expires or None, applied=True))
    return out


def active_rule_ids(suppressions: List[Suppression]) -> set:
    return {s.rule_id for s in suppressions if s.applied}

