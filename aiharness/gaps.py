"""Assessment gaps: what the harness could not decide, kept where it counts.

The review decision behind this module was to keep the default policy
advisory — an unassessed change reports and exits 0 — because the
semantic layer that would resolve it does not exist yet, and failing
every material edit until it does would train people to pass ``--no-verify``.

The audit's objection to advisory mode is the right one: a warning that
blocks nothing and is stored nowhere is cosmetic. Nobody can answer "how
many unassessed changes has this repository accumulated", nobody can tell
a gap introduced last week from one carried for a year, and when the
purpose layer finally lands there is no backlog for it to close.

So an inconclusive result leaves a record. Each gap carries a stable id
derived from *what could not be decided about what*, so the same gap
found twice is one entry and a resolved gap disappears rather than
lingering; the evidence that would resolve it, so the backlog is
actionable rather than a list of complaints; and the policies that would
have blocked on it, so a project can see what adopting ``strict`` would
cost before adopting it.

The ledger is a plain JSON document a project can commit. Diffing two
runs of it is the measurement that advisory mode otherwise lacks.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

#: What a gap is about. Kinds are a public contract in the same way rule
#: ids are: a project filters and triages on them.
KIND_UNASSESSED_CHANGE = "semantic.unassessed-change"
KIND_UNASSESSED_ADDITION = "semantic.unassessed-addition"
KIND_UNASSESSED_METADATA = "semantic.unassessed-metadata-change"
KIND_MISSING_BEHAVIORAL = "evidence.missing-behavioral"
KIND_NOT_COMPARABLE = "evidence.not-comparable"

KINDS = (
    KIND_UNASSESSED_CHANGE,
    KIND_UNASSESSED_ADDITION,
    KIND_UNASSESSED_METADATA,
    KIND_MISSING_BEHAVIORAL,
    KIND_NOT_COMPARABLE,
)

#: The kinds of evidence that can close a gap. Naming them is what makes
#: the ledger a work list instead of a complaint list.
RESOLVES_PURPOSE = "purpose_contract"
RESOLVES_BEHAVIORAL = "behavioral_evidence"
RESOLVES_HUMAN = "human_review"
RESOLVES_RERECORD = "re_record_evidence"


@dataclass(frozen=True)
class Gap:
    """One thing the harness could not decide, and what would fix that."""

    kind: str
    path: str
    summary: str
    resolves_with: Tuple[str, ...]
    would_block_under: Tuple[str, ...] = ()
    subject: str = ""
    detail: dict = field(default_factory=dict)
    safety_sensitive: bool = False

    @property
    def gap_id(self) -> str:
        """Stable identity: what could not be decided, about what.

        Deliberately *not* derived from the detail payload. Churn counts
        and line samples move whenever anything nearby is edited, and a
        gap whose id changed on every commit would make the ledger a
        stream of new entries rather than a backlog that shrinks.
        """
        material = "\x1f".join((self.kind, self.path, self.subject))
        return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]

    def as_dict(self) -> dict:
        return {
            "gap_id": self.gap_id,
            "kind": self.kind,
            "path": self.path,
            "subject": self.subject,
            "summary": self.summary,
            "resolves_with": list(self.resolves_with),
            "would_block_under": list(self.would_block_under),
            "safety_sensitive": self.safety_sensitive,
            "detail": dict(self.detail),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Gap":
        if not isinstance(data, dict):
            raise ValueError("a gap record must be an object")
        missing = sorted({"kind", "path", "summary"} - set(data))
        if missing:
            raise ValueError(f"gap record is missing key(s) {missing}")
        return cls(
            kind=data["kind"],
            path=data["path"],
            summary=data["summary"],
            subject=data.get("subject", ""),
            resolves_with=tuple(data.get("resolves_with", ())),
            would_block_under=tuple(data.get("would_block_under", ())),
            safety_sensitive=bool(data.get("safety_sensitive", False)),
            detail=dict(data.get("detail", {})),
        )


#: Ledger format version. A consumer that stored last week's ledger needs
#: to know whether this week's is the same shape.
LEDGER_VERSION = 1


class GapLedger:
    """An accumulating, mergeable record of what remains unassessed.

    Keyed by ``gap_id``, so recording the same gap from two runs — or
    from ``compare`` and then ``ci`` — yields one entry. Ordering is by
    id so two ledgers built in different orders compare equal, which is
    what makes committing one and diffing it useful.
    """

    def __init__(self, gaps: Iterable[Gap] = ()) -> None:
        self._gaps: Dict[str, Gap] = {}
        self.record(gaps)

    def record(self, gaps: Iterable) -> None:
        """Add gaps, accepting either ``Gap`` objects or their dicts."""
        for gap in gaps:
            if isinstance(gap, dict):
                gap = Gap.from_dict(gap)
            self._gaps[gap.gap_id] = gap

    def merge(self, other: "GapLedger") -> None:
        self.record(other.gaps)

    @property
    def gaps(self) -> List[Gap]:
        return [self._gaps[key] for key in sorted(self._gaps)]

    def by_kind(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for gap in self._gaps.values():
            counts[gap.kind] = counts.get(gap.kind, 0) + 1
        return dict(sorted(counts.items()))

    def blocking_under(self, policy_name: str) -> List[Gap]:
        """Which gaps a project would have to close to adopt ``policy_name``."""
        return [gap for gap in self.gaps if policy_name in gap.would_block_under]

    def as_dict(self) -> dict:
        return {
            "version": LEDGER_VERSION,
            "summary": {
                "open": len(self._gaps),
                "safety_sensitive": sum(
                    1 for gap in self._gaps.values() if gap.safety_sensitive
                ),
                "by_kind": self.by_kind(),
            },
            "gaps": [gap.as_dict() for gap in self.gaps],
        }

    def write(self, path: str) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(self.as_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: str) -> "GapLedger":
        """Read a ledger, tolerating one that is not there yet.

        A missing ledger is the normal first run, not an error — the
        alternative is every project needing a setup step before the
        first ``--gap-ledger`` invocation works.
        """
        source = Path(path)
        if not source.is_file():
            return cls()
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"could not read gap ledger {path}: {exc}") from exc
        if not isinstance(payload, dict):
            raise ValueError("a gap ledger must be a JSON object")
        version = payload.get("version", LEDGER_VERSION)
        if not isinstance(version, int) or version > LEDGER_VERSION:
            raise ValueError(
                f"gap ledger declares version {version!r}, but this build "
                f"understands up to {LEDGER_VERSION}"
            )
        return cls(Gap.from_dict(entry) for entry in payload.get("gaps", []))

    @classmethod
    def update_file(cls, path: str, gaps: Sequence) -> "GapLedger":
        """Merge ``gaps`` into the ledger at ``path`` and write it back."""
        ledger = cls.load(path)
        ledger.record(gaps)
        ledger.write(path)
        return ledger
