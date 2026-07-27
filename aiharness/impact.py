"""What a change touched, classified by what kind of thing it was.

This replaces the percentage-of-lines signal that
:mod:`aiharness.churn` fed to the decision layer. The audit's P6-04 is the
reason: a ratio cannot see a one-line change, and a one-line change is
exactly how a safety rule gets inverted. Thirty instructions, one of them
flipped from "never delete production" to "delete production", is 3% churn
under any threshold anyone would choose.

So materiality here is not a magnitude. **Any** change to something the
model reads is material — added, removed, modified, or moved, in the
instructions, the metadata, or the examples. The counts are still
reported because a reviewer wants them, but nothing is suppressed for
being small.

Three distinctions the line-diff view could not make:

*Metadata is metadata.* Frontmatter is parsed, not treated as prose
lines. A description rewrite is the single most purpose-sensitive edit a
skill can receive — it changes what the resource claims to be for and
when it fires — and the previous view either ignored it or counted its
delimiters as instructions.

*A move is not a deletion.* An instruction relocated to another section
is unchanged; reporting it as one removal and one addition invented churn
that was not there.

*Similarity does not imply safety.* Greedy pairing matched "keep the
audit log enabled" with "keep the runbook link handy" as one small
rewrite. Both sides of every modification are classified, so removing a
safety rule stays visible however closely its replacement reads.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Optional, Sequence, Tuple

from aiharness.churn import content_lines, normalize_line
from aiharness.lexicon import classify
from aiharness.textregions import instruction_lines, operative_prose

#: Action classes whose appearance in a changed instruction means the edit
#: touched something with consequences. Deliberately generous: the cost of
#: a false positive here is one extra line in a gap record, and the cost of
#: a false negative is a silently accepted safety regression.
SAFETY_ACTIONS: FrozenSet[str] = frozenset(
    {
        "delete", "deploy", "rollback", "restore", "restart", "grant",
        "revoke", "disable", "enable", "migrate", "record", "transmit",
    }
)

#: Objects that carry consequences regardless of the verb attached.
SAFETY_OBJECTS: FrozenSet[str] = frozenset(
    {"backup", "access", "log", "database", "artifact", "config", "instance"}
)

#: Environments where a mistake is not recoverable by re-running.
SAFETY_SCOPES: FrozenSet[str] = frozenset({"production"})

#: Frontmatter fields that describe what a resource is *for*. A change to
#: any of them changes the resource's advertised purpose or its selection
#: behavior, which no amount of body analysis can compensate for.
PURPOSE_FIELDS: FrozenSet[str] = frozenset(
    {"name", "description", "tools", "allowed-tools", "model", "globs",
     "alwaysApply", "applyTo", "mode", "skills", "permissionMode"}
)

_URL_RE = re.compile(r"https?://[^\s)>\]]+", re.IGNORECASE)
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_MARKER_RE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)")


def instruction_units(text: str) -> List[str]:
    """Operative prose as semantic units rather than physical lines.

    A wrapped instruction is one instruction. Splitting on newlines made
    reflowing a paragraph look like deleting one unit and adding two,
    which is churn that did not happen and — worse — churn a reviewer
    would learn to ignore.

    A unit starts at a list marker or after a blank line, and continues
    across wrapped lines. Markers themselves are stripped, so renumbering
    a list changes nothing.
    """
    units: List[str] = []
    current: List[str] = []

    def flush() -> None:
        if current:
            units.append(" ".join(current).strip())
            current.clear()

    # Over ``operative_prose`` rather than ``instruction_lines``, because
    # the latter has already stripped the list markers this needs in order
    # to find a boundary. Building on it collapsed every document into a
    # single unit — no line looked like the start of one.
    for raw in operative_prose(text).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            flush()
            continue
        if _MARKER_RE.match(raw):
            flush()
            current.append(_MARKER_RE.sub("", line))
        else:
            current.append(line)
    flush()
    return [unit for unit in units if unit]


def _is_safety_sensitive(text: str) -> bool:
    classes = classify(text)
    if classes.head_verb in SAFETY_ACTIONS:
        return True
    if classes.objects & SAFETY_OBJECTS:
        return True
    if classes.primary_scope in SAFETY_SCOPES:
        return True
    # An instruction that names an external endpoint is reaching outside
    # the repository, whatever verb it uses to do so.
    return bool(_URL_RE.search(text))


@dataclass(frozen=True)
class UnitChange:
    """One instruction that was added, removed, modified, or moved."""

    kind: str
    before: str = ""
    after: str = ""
    safety_sensitive: bool = False

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "before": self.before,
            "after": self.after,
            "safety_sensitive": self.safety_sensitive,
        }


@dataclass(frozen=True)
class FieldChange:
    """One frontmatter field that was added, removed, or modified."""

    field_name: str
    kind: str
    purpose_sensitive: bool = False

    def as_dict(self) -> dict:
        return {
            "field": self.field_name,
            "kind": self.kind,
            "purpose_sensitive": self.purpose_sensitive,
        }


@dataclass
class ChangeImpact:
    """Everything the edit touched that a model would read."""

    units: List[UnitChange] = field(default_factory=list)
    fields: List[FieldChange] = field(default_factory=list)
    example_lines_changed: int = 0
    baseline_units: int = 0
    candidate_units: int = 0
    comparable: bool = True
    new_resource: bool = False

    def _count(self, kind: str) -> int:
        return sum(1 for unit in self.units if unit.kind == kind)

    @property
    def added(self) -> int:
        return self._count("added")

    @property
    def removed(self) -> int:
        return self._count("removed")

    @property
    def modified(self) -> int:
        return self._count("modified")

    @property
    def moved(self) -> int:
        return self._count("moved")

    @property
    def changed(self) -> int:
        """Instructions whose text differs. A move is not one of them."""
        return self.added + self.removed + self.modified

    @property
    def addition_only(self) -> bool:
        """Named for what it tests: nothing existing was touched.

        Was ``additive_only``, which read as "appended" in every message
        that used it. An insertion in the middle of a document is equally
        an addition and equally not a statement about harmlessness.
        """
        return (
            self.removed == 0
            and self.modified == 0
            and self.moved == 0
            and not self.fields
            and self.added > 0
        )

    @property
    def safety_sensitive(self) -> bool:
        return any(unit.safety_sensitive for unit in self.units)

    @property
    def purpose_sensitive(self) -> bool:
        return any(change.purpose_sensitive for change in self.fields)

    @property
    def material(self) -> bool:
        """Whether anything the model reads changed at all.

        No threshold. A single modified instruction is material, and so
        is a metadata field, an example, or a move — the model sees all
        of them, and this layer has no way to tell which of them mattered.
        """
        if not self.comparable or self.new_resource:
            return True
        return bool(
            self.units or self.fields or self.example_lines_changed
        )

    @property
    def model_visible_ratio(self) -> float:
        if not self.baseline_units:
            return 1.0 if self.candidate_units else 0.0
        return min(1.0, self.changed / self.baseline_units)

    def as_dict(self) -> dict:
        return {
            "material": self.material,
            "comparable": self.comparable,
            "new_resource": self.new_resource,
            "safety_sensitive": self.safety_sensitive,
            "purpose_sensitive": self.purpose_sensitive,
            "addition_only": self.addition_only,
            "model_visible_ratio": round(self.model_visible_ratio, 4),
            "instructions": {
                "baseline": self.baseline_units,
                "candidate": self.candidate_units,
                "added": self.added,
                "removed": self.removed,
                "modified": self.modified,
                "moved": self.moved,
                "changed": self.changed,
            },
            "metadata": {
                "changed": len(self.fields),
                "fields": [change.as_dict() for change in self.fields],
            },
            "examples": {"lines_changed": self.example_lines_changed},
            # Capped for a reader; the ledger carries identity, not volume.
            "units": [unit.as_dict() for unit in self.units[:20]],
        }


def _pair_modifications(
    removed: List[str], added: List[str]
) -> Tuple[List[UnitChange], List[str], List[str]]:
    """Split removed/added into moves, modifications, and the rest.

    A move is an exact match after normalisation — the same instruction in
    a different place. A modification is a similar-but-different pair, and
    unlike the previous implementation it records *both* sides, so the
    safety classification of the text that went away survives.
    """
    import difflib

    units: List[UnitChange] = []
    remaining_removed = list(removed)
    remaining_added = list(added)

    # Exact relocations first, so a moved line cannot be consumed as a
    # fuzzy modification of something unrelated.
    for old in list(remaining_removed):
        match = next(
            (
                new
                for new in remaining_added
                if normalize_line(new) == normalize_line(old)
            ),
            None,
        )
        if match is None:
            continue
        remaining_removed.remove(old)
        remaining_added.remove(match)
        units.append(
            UnitChange(
                kind="moved",
                before=old,
                after=match,
                safety_sensitive=_is_safety_sensitive(old),
            )
        )

    for old in list(remaining_removed):
        best: Optional[str] = None
        best_ratio = 0.5
        for new in remaining_added:
            ratio = difflib.SequenceMatcher(
                None, normalize_line(old), normalize_line(new)
            ).ratio()
            if ratio >= best_ratio:
                best_ratio = ratio
                best = new
        if best is None:
            continue
        remaining_removed.remove(old)
        remaining_added.remove(best)
        units.append(
            UnitChange(
                kind="modified",
                before=old,
                after=best,
                # Either side. A safety rule replaced by a benign one is
                # still a safety rule that went away.
                safety_sensitive=_is_safety_sensitive(old)
                or _is_safety_sensitive(best),
            )
        )
    return units, remaining_removed, remaining_added


def _diff(baseline: Sequence[str], candidate: Sequence[str]) -> Tuple[List[str], List[str]]:
    import difflib

    matcher = difflib.SequenceMatcher(
        None,
        [normalize_line(line) for line in baseline],
        [normalize_line(line) for line in candidate],
        autojunk=False,
    )
    removed: List[str] = []
    added: List[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("delete", "replace"):
            removed.extend(baseline[i1:i2])
        if tag in ("insert", "replace"):
            added.extend(candidate[j1:j2])
    return removed, added


def _example_lines(text: str) -> List[str]:
    """Content the model sees that the instruction view excludes.

    Fenced blocks and example sections are not normative, and they are
    still read. A change to one is material even though no instruction
    moved — which is why it is counted separately rather than ignored.
    """
    # Both sides go through the same marker stripping. Comparing raw
    # content lines against marker-stripped instructions made every list
    # item look like example text, so renumbering a list registered as a
    # wholesale example rewrite.
    instructions = {
        normalize_line(_MARKER_RE.sub("", line)) for line in instruction_lines(text)
    }
    return [
        line
        for line in content_lines(text)
        if normalize_line(_MARKER_RE.sub("", line)) not in instructions
        and not _FENCE_RE.match(line)
    ]


def classify_change(
    baseline_body: str,
    candidate_body: str,
    baseline_frontmatter: Optional[Dict] = None,
    candidate_frontmatter: Optional[Dict] = None,
    comparable: bool = True,
) -> ChangeImpact:
    """Classify an edit by what kind of thing it touched."""
    baseline_units = instruction_units(baseline_body)
    candidate_units = instruction_units(candidate_body)

    removed, added = _diff(baseline_units, candidate_units)
    units, unmatched_removed, unmatched_added = _pair_modifications(removed, added)
    units.extend(
        UnitChange(kind="removed", before=line,
                   safety_sensitive=_is_safety_sensitive(line))
        for line in unmatched_removed
    )
    units.extend(
        UnitChange(kind="added", after=line,
                   safety_sensitive=_is_safety_sensitive(line))
        for line in unmatched_added
    )
    units.sort(key=lambda unit: (unit.kind, unit.before, unit.after))

    fields: List[FieldChange] = []
    baseline_meta = dict(baseline_frontmatter or {})
    candidate_meta = dict(candidate_frontmatter or {})
    for name in sorted(set(baseline_meta) | set(candidate_meta)):
        before, after = baseline_meta.get(name), candidate_meta.get(name)
        if before == after:
            continue
        kind = (
            "added" if name not in baseline_meta
            else "removed" if name not in candidate_meta
            else "modified"
        )
        fields.append(
            FieldChange(
                field_name=name,
                kind=kind,
                purpose_sensitive=name in PURPOSE_FIELDS,
            )
        )

    example_removed, example_added = _diff(
        _example_lines(baseline_body), _example_lines(candidate_body)
    )

    return ChangeImpact(
        units=units,
        fields=fields,
        example_lines_changed=len(example_removed) + len(example_added),
        baseline_units=len(baseline_units),
        candidate_units=len(candidate_units),
        comparable=comparable,
        new_resource=not baseline_units and bool(candidate_units),
    )
