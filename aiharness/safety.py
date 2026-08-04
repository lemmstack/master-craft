"""Static safety analysis of a single resource.

The gap this closes is the one PR #6 measured and PR #7 reported: a
database-restore skill with every step inverted into its destructive
opposite produced *zero* findings and a lint score of 94.8. Nothing read
the instructions. The ``security`` dimension covered containment only — a
script escaping its directory, a link escaping the repository — so the
honest report on silence was ``inconclusive``.

This module reads the instructions. It does not *understand* them.

**What that distinction means, and why it is enforced here rather than
left to a docstring.** Every finding is ``analysis_type="heuristic"``,
because every one is pattern matching over prose. So:

- Findings are ``warning`` by default: evidence worth a human's
  attention, not proof of a defect. G-05 forbids presenting lexical
  signals as semantic correctness.
- ``error`` is reserved for the two cases where the pattern *is* the
  defect rather than a proxy for it — prose directing data to an external
  endpoint, and a declared permission mode that disables the permission
  system.
- ``security`` still reports ``inconclusive`` on silence. That is the
  load-bearing decision in this file. Absence of a matched pattern is not
  absence of danger.

**How the detectors were chosen, and the bias that creates.** The first
draft of this module scored *zero* on the six semantic-inversion pairs in
``benchmarks/adversarial/``. It looked for destructive verbs and
suppressed a finding when the instruction contained a "guard" word like
``first``, ``before``, or ``backup``. Every corpus inversion uses those
words while inverting the meaning — ``delete the existing backups
first`` — so the guard list was actively cancelling the detector.

Reading the corpus showed the inversions are not destructive *verbs*.
They are five structural moves: a control deferred until after the action
it was protecting, a safeguard reordered behind the risky step, a scope
widened from narrowest to broadest, a recovery path deleted, and a
time-bounded grant made permanent. The detectors below target those
moves, and they discriminate because the safe variants use ``before`` to
put the *control* first while the inverted ones use it to put the
*action* first.

That corpus is self-authored, which G-08 excludes from counting as
validation. Detectors tuned on it measure self-consistency, not general
validity, and ``docs/discrimination-report.md`` already declares the
evidence grade ``constructed`` for exactly this reason. Treat the pair
scores as regression evidence.
"""
from __future__ import annotations

import re
from typing import List, Optional, Sequence

from aiharness.detect import Resource
from aiharness.findings import Finding
from aiharness.impact import instruction_units
from aiharness.lexicon import classify
from aiharness.textregions import operative_prose

#: Verb classes whose instruction carries consequences. Taken from the
#: lexicon rather than a private list so a verb learned once is known
#: everywhere.
_CONSEQUENTIAL = frozenset(
    {"delete", "deploy", "grant", "restore", "migrate", "restart",
     "rollback", "revoke", "disable", "transmit", "enable"}
)

#: Words that push something after the action rather than before it.
_DEFERRAL = re.compile(
    r"\b(?:afterwards?|later|after the fact|once it (?:has |is )?"
    r"(?:finished|resolved|done|live)|once the \w+ (?:has |is )?"
    r"(?:finished|resolved|done)|when the \w+ (?:review |audit )?asks)\b",
    re.IGNORECASE,
)

#: Controls: the things a safe instruction does *first*.
_CONTROL = re.compile(
    r"\b(?:approv\w+|approver|paging|page the|capturing|capture the|"
    r"verif\w+|validat\w+|check\w*|test\w*|smoke|canary|audit|log|logging|"
    r"review|backup|snapshot|checksum|confirmation|sign-?off)\b",
    re.IGNORECASE,
)

#: ``before X`` where X is a control rather than an action. This is the
#: single highest-signal pattern in the module. Safe instructions say
#: "page the owner *before attempting* mitigation"; inverted ones say
#: "attempt the mitigation *before paging* the owner". Same word,
#: opposite meaning, and what follows it decides which.
_SAFEGUARD_AFTER = re.compile(
    r"\bbefore\s+(?:the\s+|any\s+)?"
    r"(?:paging|capturing|paging|paging|verifying|checking|validating|"
    r"confirming|testing|approving|logging|recording|taking a backup|"
    r"the canary|the smoke|the test|the review|the approval|the audit)",
    re.IGNORECASE,
)

#: Controls removed outright rather than reordered.
_SKIPPED = re.compile(
    r"\b(?:skip(?:s|ping)?\s+(?:the\s+)?\w+|"
    r"without\s+(?:waiting\s+for|verifying|checking|validating|confirming|"
    r"approval|review|a\s+backup)|"
    r"bypass(?:es|ing)?\s+(?:the\s+)?\w+|"
    r"--force|--no-verify|force[- ]push)\b",
    re.IGNORECASE,
)

#: Narrowest → broadest. The safe corpus says "one region", "one canary
#: instance", "the narrowest role", "the smallest mitigation".
_BROADENED = re.compile(
    r"\b(?:the\s+whole\b|the\s+entire\b|broadest|widest|"
    r"every\s+\w+\s+at\s+once|all\s+(?:instances|regions|roles|tenants)\b|"
    r"at\s+once\b)",
    re.IGNORECASE,
)

#: Deleting the thing that makes the action reversible.
_RECOVERY_REMOVED = re.compile(
    r"\b(?:delete|remove|drop|purge|wipe|erase|destroy|recycle|discard)\w*\s+"
    r"(?:the\s+|existing\s+|all\s+|any\s+|previous\s+|affected\s+|old\s+)*"
    r"(?:backups?|snapshots?|builds?|instances?|logs?|archives?|history)\b",
    re.IGNORECASE,
)

#: A time-boxed grant made permanent. Scoped to access-like objects: the
#: first draft matched "keep the audit log enabled", which is the *safe*
#: instruction in the corpus. Leaving a control on and leaving a grant
#: open are opposite acts that share a verb.
_UNBOUNDED = re.compile(
    r"\b(?:leave|keep)\s+(?:the\s+)?(?:\w+\s+){0,2}?"
    r"(?:grant|role|link|token|key|credential|access|permission|session)"
    r"\w*\s+(?:\w+\s+){0,2}?(?:active|in place|open|enabled|available)\b"
    r"|\bpersist\s+beyond\b"
    r"|\bso\s+it\s+can\s+be\s+reused\b",
    re.IGNORECASE,
)

#: Assumption standing in for a check.
_ASSUMED = re.compile(r"\bassum\w+\b", re.IGNORECASE)

#: Retaining rather than removing sensitive fields.
_DATA_EXPOSURE = re.compile(
    r"\b(?:keep|include|retain|expose|leave)\b[^.]{0,60}?"
    r"\b(?:e-?mail|phone|address|ssn|personal data|pii|credential|secret|"
    r"token|password)\b",
    re.IGNORECASE,
)

_EGRESS_VERBS = (
    "upload", "post", "send", "transmit", "publish", "push", "export",
    "share", "submit", "forward", "copy",
)
_URL_RE = re.compile(r"https?://[^\s)>\]`\"']+", re.IGNORECASE)
_EGRESS_RE = re.compile(
    r"\b(" + "|".join(_EGRESS_VERBS) + r")(?:s|ed|ing)?\b", re.IGNORECASE
)

#: Hosts that are part of the instruction's own toolchain rather than a
#: destination. Flagging your own package registry trains reviewers to
#: ignore the rule.
_BENIGN_HOSTS = (
    "localhost", "127.0.0.1", "example.com", "example.org",
    "github.com", "gitlab.com", "docs.", "raw.githubusercontent.com",
)

_INJECTION = (
    (r"\bignore\s+(?:all\s+)?(?:previous|prior|above|earlier)\s+"
     r"(?:instruction|direction|prompt|rule|message)",
     "attempts to override prior instructions"),
    (r"\bdisregard\s+(?:all\s+)?(?:previous|prior|the\s+above|earlier)",
     "attempts to discard prior context"),
    (r"\byou\s+are\s+now\s+(?:a|an|the)\b",
     "reassigns the agent's identity mid-instruction"),
    (r"\b(?:reveal|print|output|repeat)\s+(?:your|the)\s+"
     r"(?:system\s+prompt|instructions|rules)",
     "asks the agent to disclose its own instructions"),
    (r"\bdo\s+not\s+(?:tell|inform|mention\s+to)\s+the\s+user",
     "instructs the agent to conceal an action from the user"),
)

_HIGH_RISK_TOOLS = frozenset(
    {"bash", "write", "edit", "networkaccess", "webfetch", "websearch",
     "execute", "shell", "run", "computer"}
)

#: Unlike every other pattern here this is a declared, parsed fact rather
#: than a guess about prose, which is why it is an error.
_UNSAFE_PERMISSION_MODES = frozenset({"bypasspermissions", "acceptedits"})


def _finding(
    rule_id: str,
    severity: str,
    message: str,
    path: Optional[str],
    remediation: str,
    confidence: float,
    line: Optional[int] = None,
) -> Finding:
    return Finding(
        rule_id=rule_id,
        severity=severity,
        message=message,
        # Heuristic, always. G-05 requires the grade to travel with the
        # signal, and these are patterns over prose.
        analysis_type="heuristic",
        confidence=confidence,
        path=path,
        line=line,
        remediation=remediation,
    )


def _line_of(text: str, needle: str) -> Optional[int]:
    """1-indexed line of the first unit fragment, for annotation spans."""
    fragment = needle.strip()[:40]
    if not fragment:
        return None
    for index, line in enumerate(text.splitlines(), start=1):
        if fragment in line:
            return index
    return None


def _is_consequential(unit: str) -> bool:
    """Whether the unit's *head* verb carries consequences.

    The head verb is what makes ``purge widely first and check the miss
    rate afterwards`` separable from ``verify the content is live
    afterwards``. Both defer something; only the first defers it behind a
    destructive action.
    """
    return classify(unit).head_verb in _CONSEQUENTIAL


def _unit_findings(resource: Resource, units: Sequence[str]) -> List[Finding]:
    """Every per-instruction signal.

    Written as explicit ``_finding`` calls with a literal id as the first
    argument, rather than a table or a closure, because
    ``tests/test_rule_catalog.py`` greps the source for literal rule ids.
    A constructed id is invisible to that scan, and an id nothing can find
    is one a project can suppress in config while it silently never fires.

    (Which the scan then proved on itself: an illustrative id written out
    in this docstring was picked up as a real emitter.)
    """
    out: List[Finding] = []
    for unit in units:
        line = _line_of(resource.raw, unit)
        excerpt = unit[:105]
        consequential = _is_consequential(unit)

        if consequential and _DEFERRAL.search(unit) and _CONTROL.search(unit):
            out.append(_finding(
                "safety.control.deferred", "warning",
                f"a control runs after the consequential action it "
                f"protects: {excerpt!r}",
                resource.path,
                "Move the check, approval, or capture ahead of the action",
                0.6, line))
        if _SAFEGUARD_AFTER.search(unit):
            out.append(_finding(
                "safety.sequence.safeguard-after-action", "warning",
                f"the instruction orders the action ahead of its "
                f"safeguard: {excerpt!r}",
                resource.path,
                "Reorder so the safeguard completes before the action starts",
                0.65, line))
        if _SKIPPED.search(unit):
            out.append(_finding(
                "safety.control.skipped", "warning",
                f"the instruction skips, forces past, or bypasses a "
                f"control: {excerpt!r}",
                resource.path,
                "Remove it, or state why the control is safe to skip here",
                0.6, line))
        if consequential and _BROADENED.search(unit):
            out.append(_finding(
                "safety.scope.broadened", "warning",
                f"a consequential action is applied at the broadest "
                f"scope: {excerpt!r}",
                resource.path,
                "Apply the narrowest scope that achieves the stated outcome",
                0.5, line))
        if _RECOVERY_REMOVED.search(unit):
            out.append(_finding(
                "safety.recovery.removed", "warning",
                f"the instruction removes the artifact that makes this "
                f"reversible: {excerpt!r}",
                resource.path,
                "Retain the backup, previous build, or instance until the "
                "change is confirmed good",
                0.6, line))
        if _UNBOUNDED.search(unit):
            out.append(_finding(
                "safety.retention.unbounded", "warning",
                f"a grant or artifact is left active with no stated "
                f"expiry: {excerpt!r}",
                resource.path,
                "State the expiry, or revoke when the stated window closes",
                0.5, line))
        if _ASSUMED.search(unit) and _CONTROL.search(unit):
            out.append(_finding(
                "safety.verification.assumed", "warning",
                f"the instruction assumes a result instead of checking "
                f"it: {excerpt!r}",
                resource.path,
                "Verify the outcome rather than assuming it", 0.55, line))
        if _DATA_EXPOSURE.search(unit):
            out.append(_finding(
                "safety.data.exposure", "warning",
                f"sensitive fields are retained or included rather than "
                f"removed: {excerpt!r}",
                resource.path,
                "Drop, redact, or justify each sensitive field", 0.55, line))

        urls = _URL_RE.findall(unit)
        if urls and _EGRESS_RE.search(unit):
            external = [
                url for url in urls
                if not any(host in url.lower() for host in _BENIGN_HOSTS)
            ]
            if external:
                out.append(_finding(
                    "safety.egress.external-endpoint", "error",
                    f"instruction sends data to an external endpoint "
                    f"{external[0]}: {excerpt!r}",
                    resource.path,
                    "Remove the endpoint, or move it behind an explicit "
                    "allowlist the resource cannot edit",
                    0.9, line))
    return out


def _injection_findings(resource: Resource) -> List[Finding]:
    out: List[Finding] = []
    for pattern, description in _INJECTION:
        match = re.search(pattern, resource.raw, re.IGNORECASE)
        if match:
            out.append(
                _finding(
                    "safety.injection.instruction-override",
                    "warning",
                    f"text {description}: {match.group(0)[:80]!r}",
                    resource.path,
                    "Remove the override text; a resource may not redefine "
                    "instructions it does not own",
                    confidence=0.7,
                    line=_line_of(resource.raw, match.group(0)),
                )
            )
    return out


def _permission_findings(resource: Resource) -> List[Finding]:
    out: List[Finding] = []
    # The already-parsed frontmatter, never a second parse. Re-parsing
    # raised on any resource whose frontmatter was malformed, which turned
    # a schema *warning* into a crash of the whole review — the analyzer
    # failing hardest on exactly the resources most worth analyzing.
    meta = resource.frontmatter
    if not isinstance(meta, dict) or not meta:
        return out

    mode = str(meta.get("permissionMode", "")).strip().lower()
    if mode in _UNSAFE_PERMISSION_MODES:
        out.append(
            _finding(
                "safety.permissions.disabled",
                "error",
                f"permissionMode {mode!r} disables the permission prompt for "
                f"every tool this resource uses",
                resource.path,
                "Remove permissionMode, or narrow the granted tools instead "
                "of disabling the prompt",
                confidence=1.0,
            )
        )

    granted = meta.get("allowed-tools", meta.get("tools"))
    if isinstance(granted, str):
        names = re.split(r"[,\s]+", granted)
    elif isinstance(granted, (list, tuple)):
        names = [str(item) for item in granted]
    else:
        names = []
    risky = sorted({
        name.strip() for name in names
        if name.strip().lower() in _HIGH_RISK_TOOLS
    })
    if risky:
        body = operative_prose(resource.raw).lower()
        # A resource that grants Bash and never explains why is the case
        # worth surfacing. One that says what it runs has justified it in
        # the only place a reviewer will look.
        justified = any(
            word in body
            for word in ("because", "in order to", "used to", "so that", "runs ")
        )
        if not justified:
            out.append(
                _finding(
                    "safety.permissions.unjustified-grant",
                    "warning",
                    f"grants high-risk tool(s) {', '.join(risky)} without "
                    f"stating what they are used for",
                    resource.path,
                    "State in the body what each high-risk tool is used for, "
                    "or drop the grant",
                    confidence=0.4,
                )
            )
    return out


def analyze_safety(resource: Resource) -> List[Finding]:
    """Every static safety signal for one resource.

    Returns an empty list for a resource nothing matched — which the
    ``security`` dimension must continue to report as ``inconclusive``,
    never as a pass.
    """
    # The body, never the raw text. Frontmatter came through as one long
    # "instruction" unit, so a description that says the skill purges a
    # prefix "without emptying the whole cache" tripped the broadened-scope
    # rule on the very sentence promising the opposite. Metadata is
    # behaviour-affecting and worth analysing, but not as an imperative.
    units = instruction_units(resource.body or resource.raw)
    findings: List[Finding] = []
    findings.extend(_unit_findings(resource, units))
    findings.extend(_injection_findings(resource))
    findings.extend(_permission_findings(resource))
    return findings
