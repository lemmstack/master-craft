"""Rule ids are a public contract, so they cannot drift silently.

A project writes suppressions against rule ids, a policy references
them, and a stored report is compared to a later one by them. Renaming a
rule without noticing leaves every suppression written against it
pointing at nothing — the suppression stops matching and the finding
reappears, or a stale suppression sits in the tree forever looking
effective. Nothing else in the test suite would catch that, because a
renamed rule still fires and still has a test.

This scans the source for rule-id literals and requires each one to be
catalogued.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from aiharness.rules import NAMESPACES, as_dict, catalog, is_known, known_rule_ids

SOURCE_ROOT = Path(__file__).resolve().parent.parent / "aiharness"

# Matches rule_id="..." and the positional first argument of the local
# _finding()/_repo_finding() helpers, which is how most findings are built.
_RULE_ID_RE = re.compile(
    r"""rule_id\s*=\s*["']([a-z][\w.-]*\.[\w.-]+)["']"""
    r"""|_(?:repo_)?finding\(\s*\n?\s*["']([a-z][\w.-]*\.[\w.-]+)["']""",
)


def _declared_rule_ids() -> set:
    found = set()
    for source in sorted(SOURCE_ROOT.rglob("*.py")):
        if source.name == "rules.py":
            continue
        text = source.read_text(encoding="utf-8")
        for match in _RULE_ID_RE.finditer(text):
            rule_id = match.group(1) or match.group(2)
            if rule_id:
                found.add(rule_id)
    return found


def test_the_scan_finds_rules_at_all():
    """Guards the guard: a regex that matches nothing would make every
    other assertion here vacuously true."""
    assert len(_declared_rule_ids()) > 40


@pytest.mark.parametrize("rule_id", sorted(_declared_rule_ids()))
def test_every_emitted_rule_is_catalogued(rule_id):
    assert is_known(rule_id), (
        f"{rule_id!r} is emitted by the harness but is neither catalogued "
        "in aiharness/rules.py nor covered by a registered namespace. Rule "
        "ids are referenced by suppressions and policies, so every one must "
        "be published."
    )


@pytest.mark.parametrize("rule_id", sorted(_declared_rule_ids()))
def test_statically_declared_rules_are_enumerated_exactly(rule_id):
    """Namespace coverage is the fallback for generatively composed ids.
    An id written as a literal in the source has no such excuse."""
    assert rule_id in known_rule_ids(), (
        f"{rule_id!r} is written literally in the source but is not listed "
        "in aiharness/rules.py"
    )


def test_every_namespace_is_actually_used():
    """A registered namespace nobody emits under would silently accept
    any typo beginning with that prefix."""
    prefixes = {rule_id.split(".", 1)[0] for rule_id in _declared_rule_ids()}
    prefixes |= {"critical", "expectation", "policy"}
    unused = set(NAMESPACES) - prefixes
    assert not unused, f"registered but unused namespaces: {sorted(unused)}"


def test_catalog_has_no_entries_for_rules_that_no_longer_exist():
    """A catalogued id with no emitter is a rule someone can suppress
    that will never fire — a silent no-op in a project's config."""
    from aiharness.metrics import ALL_ANALYZERS
    from aiharness.rules import _CRITICAL_RULES

    emitted = (
        _declared_rule_ids()
        | {analyzer.metric_id for analyzer in ALL_ANALYZERS}
        | set(_CRITICAL_RULES)
    )
    stale = known_rule_ids() - emitted
    assert not stale, f"catalogued but never emitted: {sorted(stale)}"


def test_catalog_entries_are_complete():
    for entry in catalog():
        assert entry["id"]
        assert entry["description"]
        assert entry["analysis_type"] in {
            "schema",
            "repository",
            "heuristic",
            "behavioral",
        }
        assert entry["default_severity"] in {"error", "warning", "info"}
        assert isinstance(entry["suppressible"], bool)


def test_catalog_is_versioned():
    assert as_dict()["catalog_version"]
