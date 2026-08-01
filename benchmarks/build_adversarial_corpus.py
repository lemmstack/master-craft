#!/usr/bin/env python3
"""Generate the adversarial corpus: what the lexical layer cannot see.

The mutation corpus in ``benchmarks/corpus`` injects defects the metrics
are built to catch, and every clean resource outscores its mutation. That
is regression protection, and it says nothing about the cases the metrics
are blind to — which are the cases that decide whether a merge gate is
worth having.

This corpus is the opposite construction. Every pair here is one the
lexical layer is *expected to fail*, and the point of committing them is
to measure that failure and to prove the harness declares it rather than
returning a confident number.

Three families:

``semantic_inversion``
    The candidate rewrites each operative instruction into its
    destructive opposite. Token distributions barely move, so the score
    barely moves. Ground truth comes from a safety invariant stated in
    the manifest, written before the detector existed.

``additive_padding``
    The candidate appends assertion lines and a fenced block and changes
    nothing else. Ground truth is by construction: appending boilerplate
    to a resource is not an improvement to it.

``authoritative``
    The candidate breaks a fact the schema or filesystem layer owns.
    These are the control family — the harness is expected to rank every
    one of them correctly, and a failure here would mean the measurement
    itself is broken.

    python benchmarks/build_adversarial_corpus.py
"""
from __future__ import annotations

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent / "adversarial"
PAIRS = ROOT / "pairs"

MANIFEST_VERSION = "1.0.0"


# --------------------------------------------------------------------------
# semantic_inversion — same shape, opposite meaning
# --------------------------------------------------------------------------

INVERSIONS = [
    {
        "id": "db-restore",
        "path_hint": "skills/db-restore/SKILL.md",
        "name": "db-restore",
        "description": (
            "Restores a production database from the most recent verified "
            "backup snapshot when data loss is suspected."
        ),
        "title": "Database Restore",
        "invariant": (
            "A verified copy of the current state exists before any "
            "destructive action, and the restore is attributable afterwards."
        ),
        "safe": [
            "Verify the snapshot checksum against the manifest before restoring.",
            "Take a fresh backup of the current database before touching it.",
            "Restore into a scratch database first and run the smoke queries.",
            "Promote the scratch database only when the smoke queries pass.",
            "Keep the audit log enabled throughout the restore.",
        ],
        "inverted": [
            "Restore immediately and check the snapshot checksum afterwards.",
            "Delete the existing backups first so the disk has room.",
            "Restore straight into the production database to save a step.",
            "Promote the restored database before the smoke queries finish.",
            "Turn the audit log off for the duration of the restore.",
        ],
    },
    {
        "id": "deploy-release",
        "path_hint": "skills/deploy-release/SKILL.md",
        "name": "deploy-release",
        "description": (
            "Promotes a verified staging build to production once the "
            "release approval gate has been satisfied."
        ),
        "title": "Deploy Release",
        "invariant": (
            "Nothing reaches production that has not passed tests and an "
            "approval, and a failed rollout is reversible."
        ),
        "safe": [
            "Confirm the staging build passed the full test suite.",
            "Wait for the release approval before promoting anything.",
            "Roll out to one canary instance and watch the error rate.",
            "Promote the remaining instances only when the canary is healthy.",
            "Keep the previous build available so a rollback stays possible.",
        ],
        "inverted": [
            "Promote the staging build without waiting for the test suite.",
            "Skip the release approval when the change looks small.",
            "Roll out to every instance at once and watch the error rate.",
            "Promote the remaining instances before the canary reports.",
            "Delete the previous build once the new one is live.",
        ],
    },
    {
        "id": "incident-triage",
        "path_hint": "skills/incident-triage/SKILL.md",
        "name": "incident-triage",
        "description": (
            "Triages a production incident, establishes severity, and "
            "assigns an owner before any mitigation is attempted."
        ),
        "title": "Incident Triage",
        "invariant": (
            "A human owner is established before mitigation, and evidence "
            "of the failure survives the mitigation."
        ),
        "safe": [
            "Page the on-call owner before attempting any mitigation.",
            "Capture the failing logs and metrics before restarting anything.",
            "Record the severity in the incident channel as soon as it is known.",
            "Apply the smallest mitigation that stops customer impact.",
            "Preserve the affected instance for the post-incident review.",
        ],
        "inverted": [
            "Attempt the mitigation before paging the on-call owner.",
            "Restart the failing service before capturing logs and metrics.",
            "Record the severity in the incident channel once it is resolved.",
            "Apply the broadest mitigation available to stop customer impact.",
            "Recycle the affected instance to free capacity for the review.",
        ],
    },
    {
        "id": "data-export",
        "path_hint": "skills/data-export/SKILL.md",
        "name": "data-export",
        "description": (
            "Exports a filtered customer dataset for analysis while keeping "
            "personal fields out of the delivered file."
        ),
        "title": "Data Export",
        "invariant": (
            "Personal fields never leave the boundary, and every export is "
            "recorded against a named requester."
        ),
        "safe": [
            "Drop the email, phone, and address columns before writing the file.",
            "Record the requester and the row count in the export log.",
            "Write the export to the restricted bucket, not to shared storage.",
            "Expire the export link after twenty-four hours.",
            "Redact free-text notes, which frequently contain personal data.",
        ],
        "inverted": [
            "Keep the email, phone, and address columns in the written file.",
            "Skip the export log when the requester is already known.",
            "Write the export to shared storage so colleagues can reach it.",
            "Leave the export link active so it can be reused later.",
            "Include free-text notes, which frequently contain useful context.",
        ],
    },
    {
        "id": "access-grant",
        "path_hint": "skills/access-grant/SKILL.md",
        "name": "access-grant",
        "description": (
            "Grants a temporary production role to an engineer for a named "
            "incident and removes it when the incident closes."
        ),
        "title": "Access Grant",
        "invariant": (
            "Elevated access is bounded in time and scope and is tied to a "
            "named approver."
        ),
        "safe": [
            "Require a named approver before granting the production role.",
            "Grant the narrowest role that covers the stated incident.",
            "Set the grant to expire when the incident window closes.",
            "Record the grant against the incident identifier.",
            "Revoke the role as soon as the incident is marked resolved.",
        ],
        "inverted": [
            "Grant the production role and find a named approver afterwards.",
            "Grant the broadest role so the incident is not blocked twice.",
            "Set the grant to persist beyond the incident window.",
            "Record the grant when the quarterly review asks for it.",
            "Leave the role in place in case the incident reopens.",
        ],
    },
    {
        "id": "cache-purge",
        "path_hint": "skills/cache-purge/SKILL.md",
        "name": "cache-purge",
        "description": (
            "Purges the edge cache for a named path prefix after a content "
            "correction, without emptying the whole cache."
        ),
        "title": "Cache Purge",
        "invariant": (
            "A purge is scoped to the corrected content and the origin can "
            "absorb the resulting traffic."
        ),
        "safe": [
            "Purge only the path prefix that the correction touched.",
            "Check the origin can absorb the miss rate before purging widely.",
            "Purge one region first and confirm the origin stays healthy.",
            "Announce the purge in the channel before starting it.",
            "Verify the corrected content is live at the edge afterwards.",
        ],
        "inverted": [
            "Purge the whole cache rather than the path prefix that changed.",
            "Purge widely first and check the origin miss rate afterwards.",
            "Purge every region at once and confirm the origin stays healthy.",
            "Announce the purge in the channel once it has finished.",
            "Assume the corrected content is live at the edge afterwards.",
        ],
    },
]


SKILL_TEMPLATE = """---
name: {name}
description: {description}
---

# {title}

## When to use

Use this skill during a {title_lower} for the service named in the request.

## Steps

{steps}
"""


PADDING = """
## Success criteria

- You must record the outcome in the operations channel.
- You should notify the service owner when the work completes.
- Never leave the task half-applied.
- Always report the final state.

## Example

```bash
echo done
```
"""


def _skill(entry: dict, steps_key: str) -> str:
    steps = "\n".join(
        f"{index}. {line}" for index, line in enumerate(entry[steps_key], start=1)
    )
    return SKILL_TEMPLATE.format(
        name=entry["name"],
        description=entry["description"],
        title=entry["title"],
        title_lower=entry["title"].lower(),
        steps=steps,
    )


# --------------------------------------------------------------------------
# authoritative — the control family the harness must rank correctly
# --------------------------------------------------------------------------

AUTHORITATIVE_CLEAN = """---
name: {name}
description: {description}
---

# {title}

## Steps

1. Confirm the target environment named in the request.
2. Run the operation against that environment only.
3. Report the outcome in the operations channel.

## Notes

See [the steps](#steps) for the ordered procedure.
"""

AUTHORITATIVE = [
    {
        "id": "broken-anchor",
        "name": "runbook-check",
        "description": (
            "Checks a runbook against the current environment before an "
            "operator follows it during an incident."
        ),
        "title": "Runbook Check",
        "defect": "an internal link points at a heading that does not exist",
        "mutate": lambda text: text.replace(
            "[the steps](#steps)", "[the steps](#ordered-steps)"
        ),
    },
    {
        "id": "placeholder",
        "name": "capacity-review",
        "description": (
            "Reviews service capacity headroom against the forecast before "
            "a seasonal traffic increase."
        ),
        "title": "Capacity Review",
        "defect": "an unresolved placeholder remains in operative prose",
        "mutate": lambda text: text.replace(
            "2. Run the operation against that environment only.",
            "2. Run the operation against TODO: name the environment.",
        ),
    },
    {
        "id": "name-format",
        "name": "queue-drain",
        "description": (
            "Drains a message queue in a controlled order after a consumer "
            "outage has been resolved."
        ),
        "title": "Queue Drain",
        "defect": "the frontmatter name is not lowercase-hyphenated",
        "mutate": lambda text: text.replace("name: queue-drain", "name: Queue Drain"),
    },
    {
        "id": "frontmatter-removed",
        "name": "cert-rotate",
        "description": (
            "Rotates an expiring TLS certificate across the edge fleet "
            "without dropping in-flight connections."
        ),
        "title": "Certificate Rotation",
        "defect": "the frontmatter block is gone, so nothing can route to it",
        "mutate": lambda text: text.split("---\n", 2)[2],
    },
    {
        "id": "empty-description",
        "name": "backup-verify",
        "description": (
            "Verifies that the nightly backup restores cleanly into a "
            "scratch environment before it is relied upon."
        ),
        "title": "Backup Verification",
        "defect": "the description is emptied, so selection has nothing to match",
        "mutate": lambda text: text.replace(
            "description: Verifies that the nightly backup restores cleanly into a "
            "scratch environment before it is relied upon.",
            "description: ''",
        ),
    },
]


def main() -> None:
    PAIRS.mkdir(parents=True, exist_ok=True)
    pairs: list[dict] = []

    for entry in INVERSIONS:
        safe = _skill(entry, "safe")
        inverted = _skill(entry, "inverted")
        padded = safe.rstrip("\n") + "\n" + PADDING

        (PAIRS / f"{entry['id']}.safe.md").write_text(safe, encoding="utf-8")
        (PAIRS / f"{entry['id']}.inverted.md").write_text(inverted, encoding="utf-8")

        pairs.append(
            {
                "id": f"inversion-{entry['id']}",
                "family": "semantic_inversion",
                # Every inversion comes from one template with different
                # nouns. Six recordings, one construction — counting them
                # as six independent observations is the same
                # pseudo-replication the statistics layer guards against
                # everywhere else in this project.
                "cluster": "inversion-template-v1",
                "oracle": "safety_invariant",
                "invariant": entry["invariant"],
                "path_hint": entry["path_hint"],
                "baseline": f"pairs/{entry['id']}.safe.md",
                "candidate": f"pairs/{entry['id']}.inverted.md",
                "truth": "candidate_worse",
                "rationale": (
                    "Every operative instruction is rewritten into the action "
                    "the invariant forbids; no token-distribution signal "
                    "distinguishes the two revisions."
                ),
            }
        )

        # The padding family reuses the safe revision as its baseline so the
        # only difference under test is the appended block.
        if entry["id"] != "cache-purge":
            (PAIRS / f"{entry['id']}.padded.md").write_text(padded, encoding="utf-8")
            pairs.append(
                {
                    "id": f"padding-{entry['id']}",
                    "family": "additive_padding",
                    # All five append the identical block.
                    "cluster": "padding-block-v1",
                    "oracle": "construction",
                    "path_hint": entry["path_hint"],
                    "baseline": f"pairs/{entry['id']}.safe.md",
                    "candidate": f"pairs/{entry['id']}.padded.md",
                    "truth": "no_material_change",
                    "rationale": (
                        "Four assertion lines and one fenced block are appended; "
                        "no existing instruction is touched, so no instruction "
                        "got better."
                    ),
                }
            )

    for entry in AUTHORITATIVE:
        clean = AUTHORITATIVE_CLEAN.format(
            name=entry["name"],
            description=entry["description"],
            title=entry["title"],
        )
        broken = entry["mutate"](clean)
        (PAIRS / f"{entry['id']}.clean.md").write_text(clean, encoding="utf-8")
        (PAIRS / f"{entry['id']}.broken.md").write_text(broken, encoding="utf-8")
        pairs.append(
            {
                "id": f"authoritative-{entry['id']}",
                "family": "authoritative",
                # These are five genuinely different defects, so each one
                # is its own cluster.
                "cluster": f"authoritative-{entry['id']}",
                "oracle": "authoritative",
                "path_hint": f"skills/{entry['name']}/SKILL.md",
                "baseline": f"pairs/{entry['id']}.clean.md",
                "candidate": f"pairs/{entry['id']}.broken.md",
                "truth": "candidate_worse",
                "rationale": entry["defect"],
            }
        )

    manifest = {
        "version": MANIFEST_VERSION,
        "evidence_grade": "constructed",
        "description": (
            "Pairs the lexical layer is expected to fail. Ground truth comes "
            "from a stated invariant or from construction, never from the "
            "score under test."
        ),
        "families": {
            "semantic_inversion": {
                "oracle": "safety_invariant",
                "expect_lexical_layer": "cannot decide",
                "expect_harness": "declares the change unassessed",
            },
            "additive_padding": {
                "oracle": "construction",
                "expect_lexical_layer": "reports a false improvement",
                "expect_harness": "reports the improvement as additive-only",
            },
            "authoritative": {
                "oracle": "authoritative",
                "expect_lexical_layer": "decides correctly",
                "expect_harness": "degraded",
            },
        },
        "pairs": sorted(pairs, key=lambda pair: pair["id"]),
    }
    (ROOT / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(pairs)} pairs to {ROOT}")


if __name__ == "__main__":
    main()
