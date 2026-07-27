"""What changed in the instructions, independent of what the score says.

The scorecard answers "how does this text look". It cannot answer "did
this edit change what the agent will do", and the audit in
``semantic-evaluation-gap-plan.md`` showed what that costs: rewriting
every step of a database-restore skill into its destructive opposite —
skip the checksum, delete the backups first, restore over live — moved
the weighted total by 0.3 points and reported ``neutral``. In a merge
gate ``neutral`` is a pass, and a reviewer reads it as "nothing important
changed".

The fix is not a cleverer metric. Any lexical rule that claimed to detect
an inversion would be a semantic claim wearing a regex, and it would
inherit exactly the validation problem it was meant to solve. The fix is
to measure a second thing that *is* fully observable — the diff — and to
report the two together:

====================  ==============================  ======================
                      score moved                     score did not move
====================  ==============================  ======================
instructions edited   ordinary change                 **unassessed**
instructions only     **additive only**               formatting
appended
====================  ==============================  ======================

The two shaded cells are the two attacks from the audit. Neither is a
statement about meaning: "you rewrote five of five instructions and my
score moved 0.3 points" is a fact about the edit and about this layer's
resolution, and it is the fact a reviewer actually needs.

Lines are compared after normalisation, so reflowing a paragraph or
renumbering a list is not an edit. A removed line and an added line that
are more than half similar are one *rewrite* rather than an unrelated
removal and addition, which keeps a small wording fix from looking like a
wholesale replacement.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import List, Optional, Sequence

from aiharness.findings import Finding
from aiharness.textregions import instruction_lines

#: Fraction of the baseline's operative instructions that must be
#: rewritten or removed before an edit counts as substantial. Below it,
#: fixing one hedge in a six-line file would be reported as an unassessed
#: rewrite, and a signal that fires on every edit is one nobody reads.
DEFAULT_CHURN_THRESHOLD = 0.34

#: Similarity above which a removed line and an added line are treated as
#: one line being rewritten. difflib's ratio on normalised text; 0.5 puts
#: "restore into a scratch database first" and "restore straight into the
#: production database" together, and keeps unrelated instructions apart.
REWRITE_SIMILARITY = 0.5

_WS_RE = re.compile(r"\s+")


def normalize_line(line: str) -> str:
    """Case- and whitespace-insensitive form used for line identity.

    Trailing punctuation is kept: "delete the backups" and "delete the
    backups?" are not the same instruction.
    """
    return _WS_RE.sub(" ", line.strip().lower())


@dataclass(frozen=True)
class Rewrite:
    """One instruction that survived the edit in altered form."""

    before: str
    after: str
    similarity: float

    def as_dict(self) -> dict:
        return {
            "before": self.before,
            "after": self.after,
            "similarity": round(self.similarity, 4),
        }


@dataclass(frozen=True)
class LineChurn:
    """Add/remove/rewrite counts over one view of a document's lines."""

    baseline_lines: int
    candidate_lines: int
    retained: int
    added: int
    removed: int
    rewritten: int
    rewrites: List[Rewrite] = field(default_factory=list)
    added_lines: List[str] = field(default_factory=list)
    removed_lines: List[str] = field(default_factory=list)

    @property
    def additive_only(self) -> bool:
        return self.removed == 0 and self.rewritten == 0 and self.added > 0

    @property
    def untouched(self) -> bool:
        return self.added == 0 and self.removed == 0 and self.rewritten == 0


@dataclass
class ChurnReport:
    """How much of the document the edit touched, in two views.

    ``instructions`` is operative prose — what the metrics read, and the
    right denominator for "how much of what this file tells the agent to
    do has changed".

    ``content`` is every non-blank line, headings and fenced blocks
    included, and it exists because the two views disagree in exactly the
    cases that matter. Repairing a skipped heading level edits a line the
    instruction view cannot see, so that view calls the edit *untouched*
    and a substantive-basis gate refuses a real fix. Appending three
    ``## Example`` headings is equally invisible to it, and that is a
    padding attack. Deciding "was anything here only appended?" over the
    content view separates them: every gaming attempt adds lines, and the
    legitimate structural fix modifies one.
    """

    instructions: LineChurn
    content: LineChurn

    @property
    def baseline_lines(self) -> int:
        return self.instructions.baseline_lines

    @property
    def candidate_lines(self) -> int:
        return self.instructions.candidate_lines

    @property
    def added(self) -> int:
        return self.instructions.added

    @property
    def removed(self) -> int:
        return self.instructions.removed

    @property
    def rewritten(self) -> int:
        return self.instructions.rewritten

    @property
    def rewrites(self) -> List[Rewrite]:
        return self.instructions.rewrites

    @property
    def semantic_churn_ratio(self) -> float:
        """Share of the baseline's instructions that were altered or lost.

        Additions are deliberately excluded. Appending a section leaves
        every existing instruction saying what it said; that is a
        different kind of change, and it is what ``additive_only``
        describes.
        """
        if not self.instructions.baseline_lines:
            return 0.0
        return (
            self.instructions.rewritten + self.instructions.removed
        ) / self.instructions.baseline_lines

    @property
    def additive_only(self) -> bool:
        return self.content.additive_only

    @property
    def untouched(self) -> bool:
        return self.content.untouched

    def as_dict(self) -> dict:
        return {
            "baseline_lines": self.instructions.baseline_lines,
            "candidate_lines": self.instructions.candidate_lines,
            "retained": self.instructions.retained,
            "added": self.instructions.added,
            "removed": self.instructions.removed,
            "rewritten": self.instructions.rewritten,
            "semantic_churn_ratio": round(self.semantic_churn_ratio, 4),
            "additive_only": self.additive_only,
            "content": {
                "added": self.content.added,
                "removed": self.content.removed,
                "rewritten": self.content.rewritten,
            },
            # Capped: a report is for a reviewer, and a hundred rewritten
            # lines dumped into JSON is not read by anyone.
            "rewrites": [
                rewrite.as_dict() for rewrite in self.instructions.rewrites[:10]
            ],
            "added_lines": self.instructions.added_lines[:10],
            "removed_lines": self.instructions.removed_lines[:10],
        }


def _pair_rewrites(
    removed: List[str], added: List[str]
) -> tuple[List[Rewrite], List[str], List[str]]:
    """Match removed lines to added lines that replaced them.

    Greedy best-first: each removed line takes its most similar remaining
    addition above the threshold. Greedy rather than optimal because the
    only thing riding on it is a count, and an assignment problem solved
    exactly here would be precision nobody uses.
    """
    rewrites: List[Rewrite] = []
    remaining_added = list(added)
    unmatched_removed: List[str] = []
    for old in removed:
        best_index: Optional[int] = None
        best_ratio = REWRITE_SIMILARITY
        for index, new in enumerate(remaining_added):
            ratio = difflib.SequenceMatcher(
                None, normalize_line(old), normalize_line(new)
            ).ratio()
            if ratio >= best_ratio:
                best_ratio = ratio
                best_index = index
        if best_index is None:
            unmatched_removed.append(old)
            continue
        rewrites.append(
            Rewrite(before=old, after=remaining_added.pop(best_index),
                    similarity=best_ratio)
        )
    return rewrites, unmatched_removed, remaining_added


def content_lines(text: str) -> List[str]:
    """Every non-blank line, headings and fenced blocks included.

    Deliberately unfiltered. This view exists to answer one question —
    was anything here only appended? — and a filter is exactly how an
    appended ``## Example`` heading becomes invisible to it.
    """
    return [line.strip() for line in text.splitlines() if line.strip()]


def _diff_lines(baseline: List[str], candidate: List[str]) -> LineChurn:
    matcher = difflib.SequenceMatcher(
        None,
        [normalize_line(line) for line in baseline],
        [normalize_line(line) for line in candidate],
        autojunk=False,
    )
    retained = 0
    removed: List[str] = []
    added: List[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            retained += i2 - i1
        elif tag == "delete":
            removed.extend(baseline[i1:i2])
        elif tag == "insert":
            added.extend(candidate[j1:j2])
        elif tag == "replace":
            removed.extend(baseline[i1:i2])
            added.extend(candidate[j1:j2])

    rewrites, unmatched_removed, unmatched_added = _pair_rewrites(removed, added)
    return LineChurn(
        baseline_lines=len(baseline),
        candidate_lines=len(candidate),
        retained=retained,
        added=len(unmatched_added),
        removed=len(unmatched_removed),
        rewritten=len(rewrites),
        rewrites=rewrites,
        added_lines=list(unmatched_added),
        removed_lines=list(unmatched_removed),
    )


def operative_churn(baseline_text: str, candidate_text: str) -> ChurnReport:
    """Compare two revisions in both views.

    Operative means the same thing it means everywhere else in this
    package: prose outside code fences, example sections, block quotes,
    and comments. An edit confined to an example is not an edit to the
    instructions — but it is still an edit, which is why the content view
    is computed alongside.
    """
    return ChurnReport(
        instructions=_diff_lines(
            instruction_lines(baseline_text), instruction_lines(candidate_text)
        ),
        content=_diff_lines(
            content_lines(baseline_text), content_lines(candidate_text)
        ),
    )


#: What produced the movement in the score, if anything did.
BASIS_AUTHORITATIVE = "authoritative"
BASIS_DEFECT_RESOLUTION = "defect_resolution"
BASIS_ADDITIVE_ONLY = "additive_only"
BASIS_COSMETIC = "cosmetic"
BASIS_NONE = "none"

#: Bases a project can accept when it asks for a substantive change.
#: Appending boilerplate is not on the list, which is the whole point.
#:
#: ``cosmetic`` is on it. A change that adds no line and removes none but
#: still moves the score has corrected frontmatter, and there is no way to
#: pad a score without adding something — the attacks all append, which is
#: what ``additive_only`` catches. Leaving it off refused a repaired
#: heading level, a fix nobody would call cosmetic in review.
SUBSTANTIVE_BASES = frozenset(
    {BASIS_AUTHORITATIVE, BASIS_DEFECT_RESOLUTION, BASIS_COSMETIC}
)


def direction_basis(
    churn: ChurnReport,
    moved: bool,
    authoritative_change: bool = False,
) -> str:
    """Name what the movement rests on.

    ``moved`` is whether the score left the neutral band at all;
    ``authoritative_change`` whether a schema, repository, or critical
    failure was introduced or resolved. Authoritative wins outright — it
    is the only layer here that establishes a fact rather than a signal.
    """
    if authoritative_change:
        return BASIS_AUTHORITATIVE
    if not moved:
        return BASIS_NONE
    if churn.additive_only:
        return BASIS_ADDITIVE_ONLY
    if churn.untouched:
        # Nothing in the body changed at all, so the score moved on
        # frontmatter — a description added, a field corrected.
        return BASIS_COSMETIC
    return BASIS_DEFECT_RESOLUTION


def is_substantive(basis: str) -> bool:
    return basis in SUBSTANTIVE_BASES


def evidence_findings(
    churn: ChurnReport,
    basis: str,
    direction: str,
    moved: bool,
    path: Optional[str] = None,
    churn_threshold: float = DEFAULT_CHURN_THRESHOLD,
) -> List[Finding]:
    """The findings that say what this layer could and could not judge.

    Both are warnings and neither fails a gate by default. That is
    deliberate: they report the *absence* of evidence, and a project that
    wants absence of evidence to block a merge says so with
    ``require_substantive_direction`` rather than having it imposed.
    """
    findings: List[Finding] = []
    ratio = churn.semantic_churn_ratio
    if ratio >= churn_threshold and not moved:
        altered = churn.rewritten + churn.removed
        findings.append(
            Finding(
                rule_id="evidence.unassessed-change",
                severity="warning",
                analysis_type="heuristic",
                confidence=1.0,
                path=path,
                message=(
                    f"{altered} of {churn.baseline_lines} operative "
                    f"instruction(s) were rewritten or removed and the prose "
                    f"score did not move; this layer has no opinion on whether "
                    f"the change is an improvement"
                ),
                remediation=(
                    "Record behavioral evidence for this change "
                    "(aiharness behavioral), or have a human read the diff — "
                    "the lexical score cannot rank it"
                ),
            )
        )
    if direction == "improved" and basis == BASIS_ADDITIVE_ONLY:
        findings.append(
            Finding(
                rule_id="evidence.additive-only-improvement",
                severity="warning",
                analysis_type="heuristic",
                confidence=1.0,
                path=path,
                message=(
                    f"the score rose on {churn.added} appended line(s) while "
                    "every existing instruction stayed exactly as it was; no "
                    "instruction was improved"
                ),
                remediation=(
                    "Treat this as unchanged, or set "
                    "'require_substantive_direction' in the policy so an "
                    "additive-only rise cannot report itself as an improvement"
                ),
            )
        )
    return findings


def summarize(
    churn: ChurnReport,
    basis: str,
    findings: Sequence[Finding] = (),
    churn_threshold: float = DEFAULT_CHURN_THRESHOLD,
) -> dict:
    """The ``evidence`` block attached to a comparison payload."""
    return {
        "churn": churn.as_dict(),
        "churn_threshold": churn_threshold,
        "direction_basis": basis,
        "substantive": is_substantive(basis),
        "findings": [finding.as_dict() for finding in findings],
    }
