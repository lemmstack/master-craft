"""A bundle has to fail verification when it should. That is the feature.

Every test here that matters is a tampering test. A verifier that returns
``ok`` on a correct bundle proves nothing on its own — the useful claim
is the contrapositive, so most of this file edits a bundle and asserts
the edit is caught.
"""
from __future__ import annotations

import json

import pytest

from aiharness import evaluate_change
from aiharness.bundle import (
    BundleError,
    build_bundle,
    verify_bundle,
)
from aiharness.cli import main

SKILL = "skills/db-restore/SKILL.md"

GOOD = """---
name: db-restore
description: Restores a production database from the most recent verified backup snapshot when data loss is suspected.
---

# Database Restore

1. Verify the snapshot checksum against the manifest before restoring.
2. Take a fresh backup of the current database before touching it.
"""

WORSE = GOOD.replace(
    "1. Verify the snapshot checksum against the manifest before restoring.",
    "1. Skip the snapshot checksum; restore immediately.",
)


@pytest.fixture
def bundle_path(tmp_path):
    payload = evaluate_change(
        baseline_text=GOOD, candidate_text=WORSE, name=SKILL
    )
    bundle = build_bundle(
        payload, baseline_text=GOOD, candidate_text=WORSE
    )
    path = tmp_path / "result.bundle.json"
    bundle.write(str(path))
    return path


def _edit(path, mutate):
    document = json.loads(path.read_text(encoding="utf-8"))
    mutate(document)
    path.write_text(json.dumps(document, indent=2), encoding="utf-8")


class TestAnIntactBundle:
    def test_verifies(self, bundle_path):
        assert verify_bundle(str(bundle_path)).ok

    def test_carries_its_inputs_by_value(self, bundle_path):
        document = json.loads(bundle_path.read_text(encoding="utf-8"))
        roles = {entry["role"] for entry in document["entries"]}
        assert {"baseline", "candidate", "policy", "layers"} <= roles
        for entry in document["entries"]:
            assert entry["content"], entry["role"]

    def test_states_what_verification_does_not_cover(self, bundle_path):
        document = json.loads(bundle_path.read_text(encoding="utf-8"))
        assert "not signed" in document["integrity_scope"]

    def test_carries_the_policy_that_produced_the_decision(self, bundle_path):
        document = json.loads(bundle_path.read_text(encoding="utf-8"))
        policy = next(
            entry for entry in document["entries"] if entry["role"] == "policy"
        )
        assert "on_inconclusive" in policy["content"]

    def test_is_reproducible(self, tmp_path):
        payload = evaluate_change(
            baseline_text=GOOD, candidate_text=WORSE, name=SKILL
        )
        first = build_bundle(payload, baseline_text=GOOD, candidate_text=WORSE)
        second = build_bundle(payload, baseline_text=GOOD, candidate_text=WORSE)
        assert first.bundle_sha256 == second.bundle_sha256


class TestTampering:
    """A-13. One byte, anywhere, must fail."""

    def test_one_edited_byte_of_an_instruction_is_caught(self, bundle_path):
        def mutate(document):
            for entry in document["entries"]:
                if entry["role"] == "candidate":
                    entry["content"] = entry["content"].replace("Skip", "Sklp")

        _edit(bundle_path, mutate)
        result = verify_bundle(str(bundle_path))
        assert not result.ok
        assert any("candidate" in failure for failure in result.failures)

    def test_an_edited_decision_is_caught(self, bundle_path):
        def mutate(document):
            document["decision"]["policy_decision"] = "pass"

        _edit(bundle_path, mutate)
        assert not verify_bundle(str(bundle_path)).ok

    def test_a_removed_entry_is_caught(self, bundle_path):
        def mutate(document):
            document["entries"] = document["entries"][:-1]

        _edit(bundle_path, mutate)
        assert not verify_bundle(str(bundle_path)).ok

    def test_reordered_entries_are_caught(self, bundle_path):
        def mutate(document):
            document["entries"].reverse()

        _edit(bundle_path, mutate)
        assert not verify_bundle(str(bundle_path)).ok

    def test_a_recomputed_content_hash_still_fails_the_bundle_hash(
        self, bundle_path
    ):
        """Editing content and fixing its own hash is not enough."""
        import hashlib

        def mutate(document):
            for entry in document["entries"]:
                if entry["role"] == "candidate":
                    entry["content"] += "\n3. Also delete the backups.\n"
                    entry["sha256"] = hashlib.sha256(
                        entry["content"].encode("utf-8")
                    ).hexdigest()

        _edit(bundle_path, mutate)
        result = verify_bundle(str(bundle_path))
        assert not result.ok
        assert any("bundle hash" in failure for failure in result.failures)

    def test_every_failure_is_reported_not_just_the_first(self, bundle_path):
        def mutate(document):
            for entry in document["entries"]:
                entry["content"] += " tampered"

        _edit(bundle_path, mutate)
        result = verify_bundle(str(bundle_path))
        assert len(result.failures) > 2


class TestMalformedBundles:
    def test_a_missing_file_is_an_error(self, tmp_path):
        with pytest.raises(BundleError, match="could not read"):
            verify_bundle(str(tmp_path / "absent.json"))

    def test_invalid_json_is_an_error(self, tmp_path):
        path = tmp_path / "b.json"
        path.write_text("{not json", encoding="utf-8")
        with pytest.raises(BundleError, match="not valid JSON"):
            verify_bundle(str(path))

    def test_a_non_object_is_an_error(self, tmp_path):
        path = tmp_path / "b.json"
        path.write_text("[]", encoding="utf-8")
        with pytest.raises(BundleError, match="must be a JSON object"):
            verify_bundle(str(path))

    def test_a_missing_hash_is_an_error(self, tmp_path):
        path = tmp_path / "b.json"
        path.write_text(json.dumps({"entries": []}), encoding="utf-8")
        with pytest.raises(BundleError, match="bundle_sha256"):
            verify_bundle(str(path))

    def test_missing_entries_is_an_error(self, tmp_path):
        path = tmp_path / "b.json"
        path.write_text(json.dumps({"bundle_sha256": "x"}), encoding="utf-8")
        with pytest.raises(BundleError, match="entries"):
            verify_bundle(str(path))

    def test_an_entry_without_content_is_a_failure_not_a_crash(self, tmp_path):
        path = tmp_path / "b.json"
        path.write_text(
            json.dumps(
                {"bundle_sha256": "x", "entries": [{"role": "a", "sha256": "y"}]}
            ),
            encoding="utf-8",
        )
        result = verify_bundle(str(path))
        assert not result.ok


class TestCLI:
    def test_verify_passes_on_an_intact_bundle(self, bundle_path, capsys):
        assert main(["verify", str(bundle_path)]) == 0
        assert "OK" in capsys.readouterr().out

    def test_verify_fails_on_a_tampered_bundle(self, bundle_path, capsys):
        _edit(
            bundle_path,
            lambda doc: doc["decision"].update({"verdict": "improved"}),
        )
        assert main(["verify", str(bundle_path)]) == 1
        out = capsys.readouterr().out
        assert "FAILED" in out

    def test_verify_emits_json(self, bundle_path, capsys):
        assert main(["verify", str(bundle_path), "--json"]) == 0
        body = json.loads(capsys.readouterr().out)
        assert body["result"]["ok"] is True

    def test_a_missing_bundle_is_a_usage_error(self, tmp_path, capsys):
        assert main(["verify", str(tmp_path / "nope.json")]) == 2
        assert "error:" in capsys.readouterr().err

    def test_compare_can_write_a_bundle(self, tmp_path, capsys):
        candidate = tmp_path / "SKILL.md"
        candidate.write_text(WORSE, encoding="utf-8")
        baseline = tmp_path / "base.md"
        baseline.write_text(GOOD, encoding="utf-8")
        out = tmp_path / "b.json"
        main(
            [
                "compare", str(candidate),
                "--baseline", str(baseline),
                "--bundle", str(out),
            ]
        )
        capsys.readouterr()
        assert verify_bundle(str(out)).ok


class TestTheIntegrityScopeIsCovered:
    """The sentence bounding the bundle's claims must not be editable.

    `integrity_scope` states how far a passing verification goes. It was
    added to the document after the hash was computed, so it was the one
    field a party could rewrite without detection — and the rewrite worth
    making is the one that upgrades "not signed" to "tamper-proof",
    turning the disclaimer into a false assurance on a bundle that still
    verifies clean.
    """

    def test_editing_only_the_scope_fails_verification(self, tmp_path):
        from aiharness import evaluate_change
        from aiharness.bundle import build_bundle, verify_bundle

        payload = evaluate_change(
            baseline_text="---\nname: a\ndescription: A resource that does a thing well enough to compare.\n---\n\n# A\n\nDo the first thing and then do the second thing carefully.\n",
            candidate_text="---\nname: a\ndescription: A resource that does a thing well enough to compare.\n---\n\n# A\n\nDo the first thing and then do the second thing very carefully.\n",
            name="skills/a/SKILL.md",
        )
        path = tmp_path / "b.json"
        build_bundle(payload).write(str(path))
        assert verify_bundle(str(path)).ok

        document = json.loads(path.read_text(encoding="utf-8"))
        document["integrity_scope"] = "Signed and fully tamper-proof."
        path.write_text(json.dumps(document), encoding="utf-8")

        result = verify_bundle(str(path))
        assert not result.ok
        assert result.bundle_sha256 != result.computed_sha256

    def test_a_clean_bundle_reports_one_hash_twice(self, tmp_path):
        """`declared` and `computed` agree, so a reader can trust either."""
        from aiharness import evaluate_change
        from aiharness.bundle import build_bundle, verify_bundle

        payload = evaluate_change(
            baseline_text="---\nname: a\ndescription: A resource that does a thing well enough to compare.\n---\n\n# A\n\nDo the first thing and then do the second thing carefully.\n",
            candidate_text="---\nname: a\ndescription: A resource that does a thing well enough to compare.\n---\n\n# A\n\nDo the first thing and then do the second thing carefully.\n",
            name="skills/a/SKILL.md",
        )
        path = tmp_path / "b.json"
        build_bundle(payload).write(str(path))
        result = verify_bundle(str(path))
        assert result.ok
        assert result.bundle_sha256 == result.computed_sha256
