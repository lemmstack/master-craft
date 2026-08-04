"""Portable result bundles, and the check that they were not edited.

G-10 asks for something an independent reviewer can verify offline: the
evidence a decision rests on, travelling with the decision, such that
changing one byte of any of it makes verification fail.

The design constraint that shapes everything here is *offline*. A
reviewer who has to fetch the repository at the right commit to check a
bundle cannot verify it on a plane, and a bundle that names its inputs by
path rather than carrying them verifies nothing once the paths move. So
contents are embedded, not referenced, and every entry carries the hash
of what is embedded.

Two hashes, doing different jobs. Each entry's ``sha256`` covers its own
content, so a single edited instruction is localised to the entry that
changed. ``bundle_sha256`` covers the canonical form of the whole entry
list plus the decision, so removing an entry, reordering them, or editing
a decision after the fact is caught even though no individual content
hash moved.

**What this does not do.** The bundle is not signed. Someone who edits a
content, recomputes its entry hash, and recomputes ``bundle_sha256``
produces a bundle that verifies — this detects drift, accident, and
casual tampering, not a determined forger. Signing needs a key, a
distribution story, and a decision about who holds it, none of which are
this module's to make. The limitation is stated in the bundle itself so a
reviewer cannot mistake a passing verification for a stronger claim than
it is.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

BUNDLE_VERSION = "1.0.0"

#: Stated in every bundle so a reviewer reads it at the same moment they
#: read a passing result.
INTEGRITY_SCOPE = (
    "Hashes detect drift and accidental or casual modification. The bundle "
    "is not signed, so a party who recomputes every hash after editing can "
    "produce one that verifies."
)


class BundleError(Exception):
    """A bundle could not be read or is structurally invalid."""


def _sha256(data: str) -> str:
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def canonical(value: Any) -> str:
    """Stable JSON used for every hash in this module.

    ``sort_keys`` and fixed separators, because a hash over a
    dict-ordering-dependent serialisation is a hash over the Python
    version that produced it.
    """
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


@dataclass(frozen=True)
class BundleEntry:
    """One piece of bound evidence, carried by value."""

    role: str
    path: str
    content: str
    sha256: str = ""

    def with_hash(self) -> "BundleEntry":
        return BundleEntry(
            role=self.role,
            path=self.path,
            content=self.content,
            sha256=_sha256(self.content),
        )

    def as_dict(self) -> dict:
        return {
            "role": self.role,
            "path": self.path,
            "sha256": self.sha256,
            "bytes": len(self.content.encode("utf-8")),
            "content": self.content,
        }


@dataclass
class Bundle:
    """A decision plus everything it was computed from."""

    kind: str
    decision: Dict[str, Any]
    entries: List[BundleEntry] = field(default_factory=list)
    harness_version: str = ""
    schema_version: str = BUNDLE_VERSION

    def _payload(self) -> dict:
        """The part ``bundle_sha256`` covers.

        Deliberately excludes the hash field itself — a hash cannot cover
        its own value — and includes the decision, so editing a verdict
        after the fact is caught.
        """
        return {
            "schema_version": self.schema_version,
            "harness_version": self.harness_version,
            "kind": self.kind,
            "decision": self.decision,
            # Covered rather than merely carried. This is the sentence
            # telling a reviewer how far a passing verification goes; if
            # it sits outside the hash, the one field that bounds the
            # bundle's claims is the one field editable without detection.
            "integrity_scope": INTEGRITY_SCOPE,
            "entries": [entry.as_dict() for entry in self.entries],
        }

    @property
    def bundle_sha256(self) -> str:
        return _sha256(canonical(self._payload()))

    def as_dict(self) -> dict:
        payload = self._payload()
        payload["bundle_sha256"] = self.bundle_sha256
        return payload

    def write(self, path: str) -> None:
        Path(path).write_text(
            json.dumps(self.as_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )


def build_bundle(
    payload: dict,
    kind: str = "change",
    baseline_text: Optional[str] = None,
    candidate_text: Optional[str] = None,
    extra: Sequence[BundleEntry] = (),
) -> Bundle:
    """Collect a result and its inputs into a verifiable bundle.

    The decision recorded is the *whole* decision object rather than a
    verdict string: G-10 requires the policy, thresholds, and decision
    rules to travel with the result, because a reviewer who cannot see
    which policy ran cannot check whether the gate was applied correctly.
    """
    from aiharness import __version__

    entries: List[BundleEntry] = []
    if baseline_text is not None:
        entries.append(
            BundleEntry("baseline", _path_of(payload, "baseline"),
                        baseline_text).with_hash()
        )
    if candidate_text is not None:
        entries.append(
            BundleEntry("candidate", _path_of(payload, "candidate"),
                        candidate_text).with_hash()
        )
    entries.append(
        BundleEntry(
            "policy", "policy.json", canonical(payload.get("policy") or {})
        ).with_hash()
    )
    entries.append(
        BundleEntry(
            "layers", "layers.json", canonical(payload.get("layers") or [])
        ).with_hash()
    )
    # The results themselves. Without these a reviewer can prove the
    # bundle was not edited but cannot check whether the decision follows
    # from the evidence — which is the question they opened it to answer.
    # G-10 asks for the evidence graph, and a decision with its inputs but
    # not its observations is only half of one.
    entries.append(
        BundleEntry(
            "findings", "findings.json", canonical(payload.get("findings") or [])
        ).with_hash()
    )
    scorecard = payload.get("scorecard") or payload.get("candidate") or {}
    if scorecard:
        entries.append(
            BundleEntry("scorecard", "scorecard.json", canonical(scorecard)).with_hash()
        )
    if payload.get("gaps"):
        entries.append(
            BundleEntry(
                "gaps", "gaps.json", canonical(payload["gaps"])
            ).with_hash()
        )
    # G-06 binding. Recorded even when empty, and *especially* then: an
    # absent environment block reads as "not applicable", while an
    # explicit one showing no model, no settings and no tool schemas says
    # plainly that this decision rests on static analysis alone and
    # generalises to no model.
    entries.append(
        BundleEntry(
            "environment", "environment.json", canonical(_environment(payload))
        ).with_hash()
    )
    entries.extend(entry.with_hash() for entry in extra)

    decision = {
        key: payload.get(key)
        for key in (
            "quality_decision",
            "workmanship_decision",
            "goal_attainment_decision",
            "quality_direction",
            "policy_decision",
            "claim_scope",
            "verdict",
            "gate",
        )
        if key in payload
    }
    if payload.get("summary"):
        decision["summary"] = payload["summary"]

    return Bundle(
        kind=kind,
        decision=decision,
        entries=entries,
        harness_version=__version__,
    )


def _environment(payload: dict) -> dict:
    """What the decision was computed against, per G-06.

    ``bound`` is the field that matters and it is deliberately blunt:
    false whenever no model, settings, or tool schemas were recorded,
    which is every static run today. A reviewer reading a bundle needs to
    know at a glance whether a behavioural claim is scoped to a resolved
    model or to nothing at all, and an omitted block would leave them to
    infer it.
    """
    import platform
    import sys

    from aiharness import __version__

    evidence = payload.get("behavioral_evidence") or {}
    env = evidence.get("environment") or {}
    return {
        "harness_version": __version__,
        "python": sys.version.split()[0],
        "platform": platform.system().lower(),
        "model": env.get("model", ""),
        "provider": env.get("provider", ""),
        "settings": env.get("settings", {}),
        "tool_schema_digest": env.get("tool_schema_digest", ""),
        "collected_at": evidence.get("collected_at", ""),
        "samples": evidence.get("samples"),
        "bound": bool(env.get("model") or env.get("tool_schema_digest")),
    }


def _path_of(payload: dict, side: str) -> str:
    section = payload.get(side)
    if isinstance(section, dict) and section.get("path"):
        return str(section["path"])
    return f"{side}.md"


@dataclass
class VerifyResult:
    """What verification found. ``ok`` is the only field a gate reads."""

    ok: bool
    failures: List[str] = field(default_factory=list)
    entries_checked: int = 0
    #: What the bundle says its hash is.
    bundle_sha256: str = ""
    #: What the contents actually hash to. Equal to the above on a bundle
    #: that verifies, and reported separately on one that does not —
    #: printing only the recomputed value under the label "bundle sha256"
    #: showed a reviewer the *tampered* content's hash and called it the
    #: bundle's identity.
    computed_sha256: str = ""

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "failures": list(self.failures),
            "entries_checked": self.entries_checked,
            "bundle_sha256": self.bundle_sha256,
            "computed_sha256": self.computed_sha256,
            "integrity_scope": INTEGRITY_SCOPE,
        }


def verify_bundle(path: str) -> VerifyResult:
    """Recompute every hash in a bundle and report the first divergence.

    Every failure is collected rather than raised on the first one: a
    reviewer looking at a tampered bundle wants to know how much of it
    moved, and a verifier that stops at the first mismatch hides that.
    """
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise BundleError(f"could not read bundle at {path!r}: {exc}") from exc
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BundleError(f"bundle at {path!r} is not valid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise BundleError(f"bundle at {path!r} must be a JSON object")

    declared = document.get("bundle_sha256")
    if not isinstance(declared, str):
        raise BundleError("bundle is missing 'bundle_sha256'")
    raw_entries = document.get("entries")
    if not isinstance(raw_entries, list):
        raise BundleError("bundle is missing 'entries'")

    failures: List[str] = []
    for index, entry in enumerate(raw_entries):
        if not isinstance(entry, dict):
            failures.append(f"entry {index} is not an object")
            continue
        content = entry.get("content")
        if not isinstance(content, str):
            failures.append(f"entry {index} ({entry.get('role')}) has no content")
            continue
        actual = _sha256(content)
        if actual != entry.get("sha256"):
            failures.append(
                f"{entry.get('role', '?')} ({entry.get('path', '?')}): content "
                f"hash {actual[:12]} does not match declared "
                f"{str(entry.get('sha256'))[:12]}"
            )

    # Recomputed over the same projection `Bundle._payload` hashes, so an
    # entry added, removed, reordered, or a decision edited after the fact
    # diverges here even when every content hash still matches.
    recomputed = _sha256(
        canonical(
            {
                "schema_version": document.get("schema_version"),
                "harness_version": document.get("harness_version"),
                "kind": document.get("kind"),
                "decision": document.get("decision"),
                "integrity_scope": document.get("integrity_scope"),
                "entries": [
                    {
                        key: entry.get(key)
                        for key in ("role", "path", "sha256", "bytes", "content")
                    }
                    for entry in raw_entries
                    if isinstance(entry, dict)
                ],
            }
        )
    )
    if recomputed != declared:
        failures.append(
            f"bundle hash {recomputed[:12]} does not match declared "
            f"{declared[:12]}; an entry or the decision was changed"
        )

    return VerifyResult(
        ok=not failures,
        failures=failures,
        entries_checked=len(raw_entries),
        bundle_sha256=declared,
        computed_sha256=recomputed,
    )
