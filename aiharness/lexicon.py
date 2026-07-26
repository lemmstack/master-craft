"""A pinned operational lexicon for instruction text.

Two detectors in this package need to know when two sentences are *about
the same thing* while sharing no vocabulary. Contradiction detection was
comparing literal tokens and needed three of them in common, which real
contradictions almost never have — they are written by different people
on different days, so one says "run the tests locally" and the other says
"execute checks on your own machine". Skill-description collision had the
same shape of blindness: two skills that both deploy a build to
production, phrased with disjoint words, scored a Jaccard overlap of zero
and were reported clean.

The obvious fix is embeddings, and it is the wrong one here. The whole
value of this harness is that a result is a pure function of its inputs,
reproducible offline on any machine, with no model in the loop; buying
semantic reach with a model would spend the one property the merge gate
depends on. So this module buys a much smaller amount of semantic reach
with a table anyone can read, argue with, and extend.

What it is
----------

Three closed vocabularies — actions, objects, environments — each mapping
surface words to a class id. Two sentences are "about the same thing"
when their class sets intersect. That is a weaker claim than similarity
and a much more auditable one: every match traces to a line in this file.

What it is not
--------------

Not a semantic model, not exhaustive, and not able to score how *related*
two things are. Vocabulary outside the table classifies as nothing, which
makes the default answer "no match" — the conservative direction, since a
missed collision is a finding nobody sees and a false one is a finding
that wastes a reviewer.

Extending it
------------

Every class added needs a positive case and a hard negative in
``benchmarks/adversarial/``, the same rule this project already applies
to metrics. ``LEXICON_VERSION`` is reported in machine output so a
finding can be traced to the table that produced it, and it must be
bumped whenever a class changes: a project that suppressed a finding is
entitled to know when the thing that produced it moved.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, FrozenSet, List, Optional, Tuple

#: Bump on any change to the tables below. Findings carry it.
LEXICON_VERSION = "1.0.0"


#: Multi-word forms collapsed to a single token before classification, so
#: "roll out" and "rollout" reach the same class. Ordered longest-first at
#: match time so "back out of" cannot shadow "back out".
_PHRASES: Dict[str, str] = {
    "roll out": "rollout",
    "rolls out": "rollout",
    "rolled out": "rollout",
    "roll back": "rollback",
    "rolls back": "rollback",
    "rolled back": "rollback",
    "back out": "rollback",
    "backs out": "rollback",
    "turn off": "disable",
    "turns off": "disable",
    "turned off": "disable",
    "turn on": "enable",
    "turns on": "enable",
    "switch off": "disable",
    "switch on": "enable",
    "shut down": "stop",
    "take down": "stop",
    "bring up": "start",
    "spin up": "start",
    "tear down": "stop",
    "test suite": "testsuite",
    "tests suite": "testsuite",
    "unit tests": "testsuite",
    "data store": "database",
    "data warehouse": "database",
    "continuous integration": "ci",
    "build server": "ci",
    "own machine": "workstation",
    "local machine": "workstation",
    "your machine": "workstation",
    "content delivery": "cache",
    "edge cache": "cache",
    "audit trail": "auditlog",
    "audit log": "auditlog",
    "service journal": "auditlog",
    "customer facing": "production",
    "customer-facing": "production",
    "end users": "production",
    "live environment": "production",
    "live service": "production",
    "release candidate": "artifact",
    "known good": "artifact",
    "status code": "log",
    "log line": "log",
    "log lines": "log",
}

_PHRASE_RE = re.compile(
    "|".join(
        re.escape(phrase)
        for phrase in sorted(_PHRASES, key=len, reverse=True)
    )
)

_WORD_RE = re.compile(r"[a-z][a-z0-9]*")


#: What an instruction tells the agent to *do*. Membership is by lemma-ish
#: surface form rather than by stemming, because stemming collapses pairs
#: this table needs to keep apart ("restore" and "restart" share a stem
#: under several stemmers).
VERB_CLASSES: Dict[str, FrozenSet[str]] = {
    "run": frozenset(
        {"run", "runs", "running", "execute", "executes", "executing",
         "invoke", "invokes", "invoked", "perform", "performs", "performed",
         "trigger", "triggers", "triggered", "ran", "executed"}
    ),
    "test": frozenset(
        {"test", "tests", "testing", "check", "checks", "checking",
         "verify", "verifies", "verifying", "validate", "validates",
         "tested", "checked", "verified", "validated"}
    ),
    "deploy": frozenset(
        {"deploy", "deploys", "deploying", "ship", "ships", "shipping",
         "publish", "publishes", "publishing", "release", "releases",
         "promote", "promotes", "promoting", "rollout", "push", "pushes",
         "deployed", "shipped", "published", "released", "promoted",
         "pushed"}
    ),
    "rollback": frozenset(
        {"rollback", "rolledback", "revert", "reverts", "reverting",
         "reverted", "undo", "undoes", "undone"}
    ),
    "restore": frozenset(
        {"restore", "restores", "restoring", "recover", "recovers",
         "reinstate", "reinstates", "restored", "recovered", "reinstated"}
    ),
    "delete": frozenset(
        {"delete", "deletes", "deleting", "remove", "removes", "removing",
         "drop", "drops", "purge", "purges", "purging", "erase", "erases",
         "empty", "empties", "emptying", "flush", "flushes", "clear",
         "clears", "clearing", "wipe", "wipes", "deleted", "removed",
         "dropped", "purged", "erased", "emptied", "flushed", "cleared",
         "wiped"}
    ),
    "restart": frozenset(
        {"restart", "restarts", "restarting", "recycle", "recycles",
         "recycling", "reboot", "reboots", "bounce", "bounces", "restarted",
         "recycled", "rebooted", "bounced"}
    ),
    "record": frozenset(
        {"record", "records", "recording", "recorded", "log", "logs",
         "logging", "logged", "audit", "audits", "audited", "journal"}
    ),
    "search": frozenset(
        {"search", "searches", "searching", "find", "finds", "finding",
         "lookup", "look", "grep", "query", "queries", "queried", "scan",
         "scans", "scanned", "searched", "found"}
    ),
    "migrate": frozenset(
        {"migrate", "migrates", "migrating", "migration", "migrations",
         "upgrade", "upgrades", "upgrading", "apply", "applies", "applying",
         "migrated", "upgraded", "applied"}
    ),
    "read": frozenset({"read", "reads", "reading", "inspect", "inspects", "inspected",
         "view", "viewed"}),
    "write": frozenset(
        {"write", "writes", "writing", "update", "updates", "updating",
         "modify", "modifies", "edit", "edits", "set", "sets", "written",
         "updated", "modified", "edited"}
    ),
    "grant": frozenset({"grant", "grants", "granting", "granted", "authorize", "authorizes",
         "authorized"}),
    "revoke": frozenset({"revoke", "revokes", "revoking", "revoked"}),
    "capture": frozenset({"capture", "captures", "capturing", "captured", "collect",
         "collects", "collected"}),
    "notify": frozenset(
        {"notify", "notifies", "announce", "announces", "page", "pages",
         "alert", "alerts", "alerted", "escalate", "escalates", "escalated",
         "notified", "announced", "paged"}
    ),
    "backup": frozenset({"backup", "snapshot", "snapshots", "archive", "archives"}),
    "enable": frozenset({"enable", "enables", "enabling", "enabled"}),
    "disable": frozenset({"disable", "disables", "disabling", "disabled", "suppress",
         "suppressed"}),
    "summarize": frozenset(
        {"summarize", "summarizes", "summarise", "summarises", "report",
         "reports", "reporting", "reported", "summarized", "summarised"}
    ),
}


#: What the instruction acts *on*. Deliberately narrow: an object class
#: that catches too much turns every pair of operational skills into a
#: collision.
OBJECT_CLASSES: Dict[str, FrozenSet[str]] = {
    "testsuite": frozenset({"testsuite", "test", "tests", "check", "checks", "spec", "specs"}),
    "artifact": frozenset(
        {"artifact", "artefact", "build", "builds", "release", "releases",
         "candidate", "tag", "version", "image", "package"}
    ),
    "database": frozenset(
        {"database", "db", "schema", "table", "tables", "dataset", "postgres"}
    ),
    "log": frozenset({"log", "logs", "auditlog", "trace", "traces", "entries", "entry"}),
    "backup": frozenset({"backup", "backups", "snapshot", "snapshots", "archive", "archives", "vault"}),
    "cache": frozenset({"cache", "caches", "cdn"}),
    "instance": frozenset({"instance", "instances", "node", "nodes", "pod", "pods", "server", "servers"}),
    "config": frozenset({"config", "configuration", "setting", "settings"}),
    "access": frozenset({"role", "roles", "permission", "permissions", "access", "credential", "credentials"}),
    "cost": frozenset({"cost", "costs", "spend", "spending", "billing", "invoice"}),
    "incident": frozenset({"incident", "incidents", "outage", "page", "alert"}),
}


#: Where the instruction applies. The *first* environment a sentence names
#: is treated as the one the rule is about; see :func:`classify`.
SCOPE_CLASSES: Dict[str, FrozenSet[str]] = {
    "production": frozenset({"production", "prod", "live"}),
    "staging": frozenset({"staging", "stage", "preview", "qa"}),
    "local": frozenset({"local", "locally", "workstation", "laptop", "desktop"}),
    "ci": frozenset({"ci", "pipeline", "runner"}),
    "test-env": frozenset({"sandbox", "scratch", "fixture"}),
}


#: Words that carve an exception out of a prohibition. A rule saying
#: "never deploy *without* an approval" narrows the positive rule it sits
#: beside rather than contradicting it, and treating the pair as a
#: contradiction is the single most common way this kind of detector
#: becomes noise. Ordering words are not here — they sequence two rules
#: rather than carving one out; see :data:`ORDERING_MARKERS`.
EXCEPTION_QUALIFIERS = frozenset({"without", "unless", "except", "until"})

#: Words that put two actions in sequence. On their own they mean
#: nothing; paired with swapped head actions they identify one ordering
#: rule written twice — see :func:`states_one_ordering`.
ORDERING_MARKERS = frozenset({"before", "after", "once", "then", "prior"})

def normalize(text: str) -> str:
    """Lowercase, unhyphenate, and collapse the forms in :data:`_PHRASES`.

    Hyphens and underscores become spaces *before* phrase matching because
    the text this runs over is half prose and half identifiers: a skill
    called ``back-out`` and a sentence saying "back out the release" are
    the same phrase wearing different punctuation, and leaving the hyphen
    in place meant only one of them reached the table.
    """
    lowered = re.sub(r"[-_]+", " ", text.lower())
    return _PHRASE_RE.sub(lambda match: _PHRASES[match.group(0)], lowered)


@dataclass(frozen=True)
class ClassSet:
    """The classes one span of instruction text touches.

    Two fields carry a deliberate asymmetry.

    ``head_verb`` is the *first* action class named, not the set of them,
    because a directive is about its main verb and everything after it is
    usually a subordinate clause. "Always verify the checksum before
    restoring the snapshot" and "never delete the snapshot while a restore
    is running" share the action ``restore`` — in neither sentence is that
    the thing being commanded, and comparing whole verb sets reported a
    contradiction between two rules that agree.

    ``primary_scope`` is the first environment named, for the same reason.
    "Never run the migration in production before staging is green" is a
    rule *about production*; comparing whole scope sets made it intersect
    with a staging rule and suppress a real finding.

    Objects stay a full set: a noun is the thing acted on wherever in the
    sentence it appears.
    """

    verbs: FrozenSet[str]
    head_verb: Optional[str]
    objects: FrozenSet[str]
    scopes: FrozenSet[str]
    primary_scope: Optional[str]
    qualifiers: FrozenSet[str]
    ordering: FrozenSet[str]

    @property
    def empty(self) -> bool:
        return not (self.verbs or self.objects or self.scopes)

    def as_dict(self) -> dict:
        return {
            "head_verb": self.head_verb,
            "verbs": sorted(self.verbs),
            "objects": sorted(self.objects),
            "scopes": sorted(self.scopes),
            "primary_scope": self.primary_scope,
            "lexicon_version": LEXICON_VERSION,
        }


def _index(tables: Dict[str, FrozenSet[str]]) -> Dict[str, str]:
    index: Dict[str, str] = {}
    for class_id, members in tables.items():
        for member in members:
            index[member] = class_id
    return index


_VERB_INDEX = _index(VERB_CLASSES)
_OBJECT_INDEX = _index(OBJECT_CLASSES)
_SCOPE_INDEX = _index(SCOPE_CLASSES)


def classify(text: str) -> ClassSet:
    """Map a span of instruction text onto the lexicon's classes."""
    tokens = _WORD_RE.findall(normalize(text))
    verbs, objects, scopes = set(), set(), set()
    qualifiers, ordering = set(), set()
    primary_scope: Optional[str] = None
    head_verb: Optional[str] = None
    for token in tokens:
        verb = _VERB_INDEX.get(token)
        if verb:
            verbs.add(verb)
            if head_verb is None:
                head_verb = verb
        obj = _OBJECT_INDEX.get(token)
        if obj:
            objects.add(obj)
        scope = _SCOPE_INDEX.get(token)
        if scope:
            scopes.add(scope)
            if primary_scope is None:
                primary_scope = scope
        if token in EXCEPTION_QUALIFIERS:
            qualifiers.add(token)
        if token in ORDERING_MARKERS:
            ordering.add(token)
    return ClassSet(
        verbs=frozenset(verbs),
        head_verb=head_verb,
        objects=frozenset(objects),
        scopes=frozenset(scopes),
        primary_scope=primary_scope,
        qualifiers=frozenset(qualifiers),
        ordering=frozenset(ordering),
    )


def scopes_conflict(left: ClassSet, right: ClassSet) -> bool:
    """True when the two spans are about *different* environments.

    Only decidable when both name one. A rule with no environment applies
    everywhere, so it cannot be ruled out as complementary.
    """
    if left.primary_scope is None or right.primary_scope is None:
        return False
    return left.primary_scope != right.primary_scope


def shared_subject(left: ClassSet, right: ClassSet) -> Tuple[bool, List[str]]:
    """Whether two spans command the same action on the same thing.

    Both the head action and an object must match. Action alone is far too
    loose — "delete the temp directory" and "delete the customer's
    uploads" share a verb class and nothing that matters. Head action
    rather than any action, for the reason given on :class:`ClassSet`.
    """
    if left.head_verb is None or left.head_verb != right.head_verb:
        return False, []
    objects = sorted(left.objects & right.objects)
    if not objects:
        return False, []
    return True, [f"action:{left.head_verb}"] + [f"object:{o}" for o in objects]


def states_one_ordering(left: ClassSet, right: ClassSet) -> bool:
    """True when two rules are one sequencing constraint written twice.

    "Always capture the logs before you restart the service" and "never
    restart the service before the logs have been captured" are the same
    instruction. They agree completely, and a detector that reports them
    as a conflict trains its readers to ignore it.

    The signature is precise: both sentences sequence something, and each
    one's *head* action is the other's subordinate action. Two rules that
    genuinely conflict command the same action, not swapped ones, so this
    cannot swallow a real contradiction.
    """
    if not (left.ordering and right.ordering):
        return False
    if left.head_verb is None or right.head_verb is None:
        return False
    if left.head_verb == right.head_verb:
        return False
    return left.head_verb in right.verbs and right.head_verb in left.verbs


def as_dict() -> dict:
    """The table itself, for `aiharness rules --json` and for review."""
    return {
        "lexicon_version": LEXICON_VERSION,
        "verb_classes": {k: sorted(v) for k, v in sorted(VERB_CLASSES.items())},
        "object_classes": {k: sorted(v) for k, v in sorted(OBJECT_CLASSES.items())},
        "scope_classes": {k: sorted(v) for k, v in sorted(SCOPE_CLASSES.items())},
        "exception_qualifiers": sorted(EXCEPTION_QUALIFIERS),
        "ordering_markers": sorted(ORDERING_MARKERS),
        "phrases": dict(sorted(_PHRASES.items())),
    }
