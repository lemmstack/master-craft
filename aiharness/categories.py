"""The quality dimensions a summary reports, and what backs each one.

``PROJECT_GOALS.md`` G-05 lists the dimensions this project must either
evaluate *or explicitly decline to evaluate*. That "or" is the whole
design. A summary that silently omits the dimensions nothing checks
reads as a clean bill of health, which is the failure mode invariant 1
exists to forbid: missing measurement must never become a pass.

So every dimension appears in every summary, including the ones no layer
implements. Those report ``not_assessed`` with the reason attached, and
:data:`COVERAGE` records what the repository can actually do about them —
declared here rather than inferred, because a dimension that quietly
starts reporting ``pass`` when someone adds one narrow rule is exactly
how coverage gets overstated.

Each dimension also declares its *evidence grade*. G-05 requires lexical
signals to stay labeled as lint and never be presented as semantic
correctness, so the grade travels with the number and a renderer cannot
lose it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

#: How strong the evidence behind a dimension's decision is.
#:
#: ``authoritative`` — a provider schema rule or a deterministic fact
#: about the filesystem: the target exists, the script parses, the link
#: resolves. Wrong only if the checker is wrong.
#:
#: ``lint`` — heuristic prose metrics. Advisory by construction. G-05
#: forbids presenting these as semantic correctness.
#:
#: ``behavioral`` — recorded execution against tasks.
#:
#: ``none`` — nothing looked.
EVIDENCE_AUTHORITATIVE = "authoritative"
EVIDENCE_LINT = "lint"
EVIDENCE_BEHAVIORAL = "behavioral"
EVIDENCE_NONE = "none"

#: What this repository can do about a dimension today.
COVERAGE_FULL = "covered"
COVERAGE_PARTIAL = "partial"
COVERAGE_NONE = "uncovered"

#: A dimension's own answer.
CAT_PASS = "pass"
CAT_FAIL = "fail"
CAT_INCONCLUSIVE = "inconclusive"
CAT_NOT_ASSESSED = "not_assessed"
#: The resource's stratum was never declared supported. Distinct from
#: ``not_assessed``, which means the check exists but produced nothing:
#: ``unsupported`` means the check's result would not apply here even if
#: it ran. G-03 requires the two to stay separable.
CAT_UNSUPPORTED = "unsupported"

#: Ordering is presentation order in every renderer. Authoritative
#: dimensions first, then heuristic, then the ones nothing implements —
#: so a reader hits the trustworthy rows before the advisory ones.
_ORDER = (
    "schema",
    "references",
    "offloading",
    "triggering",
    "clarity",
    "efficiency",
    "security",
    "purpose",
    "behavior",
)


@dataclass(frozen=True)
class Dimension:
    """One G-05 quality dimension and the signals that speak to it."""

    key: str
    title: str
    goal: str
    coverage: str
    evidence: str
    #: Rule-id prefixes whose findings land in this dimension.
    rule_prefixes: Tuple[str, ...] = ()
    #: Scorecard metric ids that contribute a number to this dimension.
    metric_ids: Tuple[str, ...] = ()
    #: Why the dimension is not fully covered. Required unless COVERAGE_FULL.
    limitation: str = ""
    #: What "no findings" means here.
    #:
    #: For most dimensions a clean run is real evidence: the link checker
    #: ran, every target resolved, so ``pass``. For ``security`` it is not.
    #: PR #6 measured a database-restore skill with every step inverted
    #: into its destructive opposite — delete the backups, restore over
    #: production, disable the audit log — producing *zero* findings and a
    #: lint score of 94.8. Silence there means nothing looked, so the
    #: honest answer is ``inconclusive``.
    silence_means: str = "pass"

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "title": self.title,
            "goal": self.goal,
            "coverage": self.coverage,
            "evidence": self.evidence,
            "limitation": self.limitation,
        }


DIMENSIONS: Tuple[Dimension, ...] = (
    Dimension(
        key="schema",
        title="Schema validity",
        goal="provider/schema validity and syntactic correctness",
        coverage=COVERAGE_FULL,
        evidence=EVIDENCE_AUTHORITATIVE,
        rule_prefixes=("agent-skills", "agents-md", "claude", "copilot",
                       "cursor", "mcp", "structure"),
        metric_ids=("structure.frontmatter", "structure.headings"),
    ),
    Dimension(
        key="references",
        title="References and disclosure",
        goal="correctness of referenced material and progressive disclosure",
        coverage=COVERAGE_FULL,
        evidence=EVIDENCE_AUTHORITATIVE,
        rule_prefixes=("repo",),
        metric_ids=("robustness.links",),
    ),
    Dimension(
        key="offloading",
        title="Deterministic offloading",
        goal="deterministic work delegated to scripts and hooks",
        coverage=COVERAGE_FULL,
        evidence=EVIDENCE_AUTHORITATIVE,
        rule_prefixes=("offload",),
    ),
    Dimension(
        key="triggering",
        title="Selection accuracy",
        goal="metadata/body alignment and trigger-selection accuracy",
        coverage=COVERAGE_PARTIAL,
        evidence=EVIDENCE_LINT,
        rule_prefixes=("trigger",),
        limitation=(
            "collision and description quality are checked statically; "
            "whether the right resource is actually selected needs recorded "
            "selections, which are behavioral evidence"
        ),
    ),
    Dimension(
        key="clarity",
        title="Clarity and consistency",
        goal="clarity, precision, ambiguity, contradictions, scoping",
        coverage=COVERAGE_PARTIAL,
        evidence=EVIDENCE_LINT,
        rule_prefixes=("clarity", "robustness", "actionability", "critical"),
        metric_ids=(
            "clarity.sentence_length", "clarity.ambiguity", "clarity.hedging",
            "actionability.imperatives", "actionability.examples",
            "actionability.assertions", "robustness.placeholders",
            "robustness.contradictions",
        ),
        limitation=(
            "lexical only — it measures how instructions are phrased, never "
            "whether they are correct"
        ),
    ),
    Dimension(
        key="efficiency",
        title="Efficiency",
        goal="tokens, steps, latency, cost, tool calls, unnecessary context",
        coverage=COVERAGE_PARTIAL,
        evidence=EVIDENCE_LINT,
        rule_prefixes=("efficiency",),
        metric_ids=("efficiency.length_budget", "efficiency.redundancy",
                    "efficiency.filler"),
        limitation=(
            "static token footprint only; steps, latency, cost, and tool "
            "calls need recorded execution"
        ),
    ),
    Dimension(
        key="security",
        title="Security and permissions",
        goal="permissions, destructive behavior, injection, unsafe tool use",
        coverage=COVERAGE_PARTIAL,
        evidence=EVIDENCE_AUTHORITATIVE,
        # Two kinds of check, deliberately different grades. Containment
        # is authoritative — a script or link that escapes its resource or
        # the repository is a filesystem fact. The `safety.*` rules are
        # heuristic: patterns over prose that read instructions without
        # understanding them, and each finding carries
        # `analysis_type="heuristic"` so the grade is never lost.
        #
        # `silence_means` stays INCONCLUSIVE, and that is the load-bearing
        # line. Pattern matching that finds nothing has not established
        # that nothing is there.
        rule_prefixes=("safety",),
        limitation=(
            "containment is authoritative (script and link escapes, via "
            "offload.* and repo.link.escapes-repository); destructive "
            "intent, safeguard removal, data egress, injection, and "
            "permission grants are matched lexically via safety.* and "
            "cannot establish absence — a clean run here is not a clean "
            "bill of health"
        ),
        silence_means=CAT_INCONCLUSIVE,
    ),
    Dimension(
        key="purpose",
        title="Purpose alignment",
        goal="alignment with a frozen purpose and external constraints",
        coverage=COVERAGE_NONE,
        evidence=EVIDENCE_NONE,
        limitation=(
            "no PurposeContract or ConstraintContract is implemented, so "
            "nothing here knows what this resource is for"
        ),
    ),
    Dimension(
        key="behavior",
        title="Goal attainment",
        goal="behavioral goal attainment across representative tasks",
        coverage=COVERAGE_NONE,
        evidence=EVIDENCE_NONE,
        # Mapped even though nothing produces these by default. Coverage
        # and mapping are different questions: when a replayed comparison
        # does emit `behavioral.*`, it has to land somewhere, and a rule
        # no dimension claims is invisible in every summary.
        rule_prefixes=("behavioral",),
        limitation=(
            "requires recorded transcripts against a real model; supply "
            "them as bound behavioral evidence and this dimension reports"
        ),
    ),
)

BY_KEY: Dict[str, Dimension] = {dim.key: dim for dim in DIMENSIONS}

#: Dimensions whose containment rules live under another dimension's
#: prefix. ``offload.script.escapes-resource`` is an offloading rule by
#: id and a security fact by meaning, and both readings are correct, so
#: the finding is counted in both rather than moved out of either.
SECURITY_RULE_IDS: Tuple[str, ...] = (
    "offload.script.escapes-resource",
    "offload.hook-script.escapes-project",
    "repo.link.escapes-repository",
)

#: Which dimension owns each scorecard critical failure.
#:
#: Critical failures do not travel as findings — the scorecard carries
#: them in its own ``critical_failures`` list — so nothing routed them
#: into a dimension and the summary rendered a table of passes beside a
#: ``fail`` gate, with the blocking reason on no row at all. That is the
#: same compression this module exists to prevent, arriving through a
#: channel the finding mapping never saw.
#:
#: Mapped explicitly rather than by the ``critical`` prefix, because the
#: prefix would file every one of them under clarity: a broken link is a
#: references fact and unparseable frontmatter is a schema fact, and
#: filing either under clarity puts the right decision on the wrong row.
CRITICAL_DIMENSIONS: Dict[str, str] = {
    "critical.insufficient_content": "clarity",
    "critical.frontmatter_invalid": "schema",
    "critical.placeholders": "clarity",
    "critical.broken_links": "references",
}

#: Where an unrecognised critical failure lands. It must land somewhere
#: blocking: a new critical check that no summary reports is exactly the
#: silence this mapping was added to close.
CRITICAL_FALLBACK = "clarity"


def ordered() -> List[Dimension]:
    """Dimensions in presentation order."""
    return [BY_KEY[key] for key in _ORDER]


def dimension_for_rule(rule_id: str) -> Optional[Dimension]:
    """Which dimension a finding belongs to, or ``None`` if unmapped.

    Unmapped is a real answer and callers must handle it: a new rule
    namespace lands here as ``None`` rather than being folded into
    whichever dimension happens to sort first, and
    :func:`unmapped_prefixes` turns that into a test failure.
    """
    prefix = rule_id.split(".", 1)[0]
    for dim in DIMENSIONS:
        if prefix in dim.rule_prefixes:
            return dim
    return None


def security_relevant(rule_id: str) -> bool:
    """Whether a finding is also a containment fact."""
    return rule_id in SECURITY_RULE_IDS


def dimension_for_critical(failure_id: str) -> Dimension:
    """Which dimension a scorecard critical failure blocks.

    Always returns a dimension. An unmapped critical failure falls back
    to :data:`CRITICAL_FALLBACK` rather than returning ``None`` the way
    :func:`dimension_for_rule` does, because the two carry different
    risks: an unmapped *rule* is advisory and its absence is caught by
    the catalog test, while an unmapped *critical failure* is blocking
    and dropping it would restore the exact defect this mapping closes.
    """
    return BY_KEY[CRITICAL_DIMENSIONS.get(failure_id, CRITICAL_FALLBACK)]


def unmapped_prefixes(rule_ids: Sequence[str]) -> List[str]:
    """Rule-id prefixes no dimension claims.

    Used by the catalog test. A rule nothing maps is invisible in every
    summary, which is the quiet kind of coverage loss.
    """
    mapped = {
        prefix for dim in DIMENSIONS for prefix in dim.rule_prefixes
    }
    seen = {rule_id.split(".", 1)[0] for rule_id in rule_ids}
    return sorted(seen - mapped)
