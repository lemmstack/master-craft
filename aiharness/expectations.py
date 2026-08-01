"""User-declared expectation (golden) checks.

Expectations turn prompt/agent requirements into unit-test-style
assertions declared in ``.aiharness.json``. They are the sharpest tool in
the harness: unlike heuristic metrics, a failed expectation is a hard,
binary regression signal.

Config shape::

    {
      "resource_globs": ["agents/**/*.md", "prompts/**", "skills/**/SKILL.md"],
      "resources": {
        "prompts/summarize.md": {
          "type": "prompt",
          "must_contain": ["three bullet"],
          "must_not_contain": ["lorem"],
          "must_match": ["(?im)^## rules$"],
          "must_not_match": [],
          "required_sections": ["Rules"],
          "max_tokens": 2000,
          "min_score": 70
        }
      }
    }
"""
from __future__ import annotations

import fnmatch
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

import regex as safe_regex

from aiharness.detect import Resource
from aiharness.jsonutil import DuplicateKeyError, loads_strict

# Discovery is deliberately cross-vendor. A resource the harness never
# discovers is a resource its gates never protect, so a repository that
# uses Cursor, Copilot, Gemini, or MCP alongside (or instead of) any one
# vendor is covered by default rather than by configuration.
DEFAULT_RESOURCE_GLOBS = [
    # -- open, cross-vendor instruction files -------------------------
    "AGENTS.md",
    "AGENTS.override.md",
    "CLAUDE.md",
    "GEMINI.md",
    "CONVENTIONS.md",
    "**/AGENTS.md",
    "**/AGENTS.override.md",
    "**/CLAUDE.md",
    "**/GEMINI.md",
    # -- Cursor -------------------------------------------------------
    ".cursor/rules/**/*.mdc",
    ".cursor/rules/*.mdc",
    "**/.cursor/rules/**/*.mdc",
    ".cursorrules",
    # -- GitHub Copilot -----------------------------------------------
    ".github/copilot-instructions.md",
    ".github/instructions/**/*.instructions.md",
    ".github/instructions/*.instructions.md",
    ".github/prompts/**/*.prompt.md",
    ".github/prompts/*.prompt.md",
    "**/*.instructions.md",
    "**/*.prompt.md",
    # -- Windsurf -----------------------------------------------------
    ".windsurf/rules/**/*.md",
    ".windsurf/rules/*.md",
    ".windsurfrules",
    # -- Gemini -------------------------------------------------------
    ".gemini/**/*.md",
    # -- Model Context Protocol ---------------------------------------
    ".mcp.json",
    "mcp.json",
    "**/.mcp.json",
    "**/mcp.json",
    # -- Agent Skills and Claude Code ---------------------------------
    ".agents/skills/**/SKILL.md",
    "**/.agents/skills/**/SKILL.md",
    ".claude/skills/**/SKILL.md",
    "**/.claude/skills/**/SKILL.md",
    ".claude/agents/**/*.md",
    ".claude/agents/*.md",
    "**/.claude/agents/**/*.md",
    "**/.claude/agents/*.md",
    ".claude/commands/**/*.md",
    ".claude/commands/*.md",
    "**/.claude/commands/**/*.md",
    "**/.claude/commands/*.md",
    ".claude/rules/**/*.md",
    ".claude/rules/*.md",
    "**/.claude/rules/**/*.md",
    "**/.claude/rules/*.md",
    ".claude/settings.json",
    ".claude/settings.local.json",
    "**/.claude/settings.json",
    "**/.claude/settings.local.json",
    "agents/*.md",
    "agents/**/*.md",
    "**/agents/*.md",
    "**/agents/**/*.md",
    "prompts/**",
    "**/prompts/**",
    "skills/**/SKILL.md",
    "**/skills/**/SKILL.md",
    "references/*.md",
    "references/**/*.md",
    "**/references/*.md",
    "**/references/**/*.md",
]

KNOWN_SPEC_KEYS = frozenset(
    {
        "type",
        "must_contain",
        "must_not_contain",
        "must_match",
        "must_not_match",
        "required_sections",
        "max_tokens",
        "min_score",
        "policy",
    }
)
KNOWN_CONFIG_KEYS = frozenset(
    {
        "resource_globs",
        "resources",
        "neutral_band",
        "new_resource_min_score",
        "policies",
    }
)
# ``min_lint_score`` is the current name; ``min_score`` remains accepted
# so a committed config keeps working, and is normalized to the new name
# on load. ``on_inconclusive`` is what makes the decision layer reachable
# from a project — it existed only as a Python keyword argument before,
# so the gate everyone was told to turn on could not be turned on.
KNOWN_POLICY_KEYS = frozenset(
    {
        "min_score",
        "min_lint_score",
        "fail_on",
        "require_valid",
        "on_inconclusive",
        "require_bound_evidence",
    }
)
MAX_REGEX_LENGTH = 500
REGEX_TIMEOUT_SECONDS = 0.05

# Named policy profiles: different resource classes deserve different
# gates. "advisory" reports without ever failing; "strict" also fails on
# mixed verdicts. Projects can add their own under config "policies".
BUILTIN_POLICIES = {
    # ``on_inconclusive`` defaults to reporting rather than failing. The
    # semantic layer that would resolve an inconclusive does not exist
    # yet, so failing every material edit would block work nobody can
    # unblock. What keeps that honest is the gap ledger: each one is
    # recorded with a stable id and what would close it, so the backlog
    # is countable instead of scrolling past in a log.
    "default": {
        "min_lint_score": 70.0,
        "fail_on": "degraded",
        "require_valid": True,
        "on_inconclusive": "report",
        "require_bound_evidence": False,
    },
    "strict": {
        "min_lint_score": 85.0,
        "fail_on": "mixed",
        "require_valid": True,
        "on_inconclusive": "fail",
        "require_bound_evidence": True,
    },
    "advisory": {
        "min_lint_score": 0.0,
        "fail_on": "never",
        "require_valid": False,
        "on_inconclusive": "report",
        "require_bound_evidence": False,
    },
}


def validate_spec(spec: dict, context: str = "spec") -> None:
    """Reject unknown expectation keys — a silently ignored typo in a
    hard gate is a security hole, not a convenience."""
    if not isinstance(spec, dict):
        raise ValueError(f"{context}: expectation must be an object")
    unknown = sorted(set(spec) - KNOWN_SPEC_KEYS)
    if unknown:
        raise ValueError(
            f"{context}: unknown expectation key(s) {unknown}; "
            f"known keys: {sorted(KNOWN_SPEC_KEYS)}"
        )
    list_fields = (
        "must_contain",
        "must_not_contain",
        "must_match",
        "must_not_match",
        "required_sections",
    )
    for field_name in list_fields:
        value = spec.get(field_name)
        if value is not None and (
            not isinstance(value, list)
            or not all(isinstance(item, str) for item in value)
        ):
            raise ValueError(
                f"{context}: {field_name} must be a list of strings"
            )
    if "type" in spec and spec["type"] not in {
        "agent",
        "skill",
        "prompt",
        "reference",
        "config",
    }:
        raise ValueError(
            f"{context}: type must be agent, skill, prompt, reference, or config"
        )
    if "policy" in spec and (
        not isinstance(spec["policy"], str) or not spec["policy"]
    ):
        raise ValueError(f"{context}: policy must be a non-empty string")
    if "max_tokens" in spec and (
        isinstance(spec["max_tokens"], bool)
        or not isinstance(spec["max_tokens"], int)
        or spec["max_tokens"] < 1
    ):
        raise ValueError(f"{context}: max_tokens must be a positive integer")
    if "min_score" in spec:
        _validate_score(spec["min_score"], f"{context}: min_score")


def _validate_score(value, context: str) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or not 0 <= float(value) <= 100
    ):
        raise ValueError(f"{context} must be a finite number from 0 through 100")


def _validate_string_mapping(value, context: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{context} must be an object")
    if not all(isinstance(key, str) and key for key in value):
        raise ValueError(f"{context} keys must be non-empty strings")
    return value


@dataclass
class HarnessConfig:
    resource_globs: List[str] = field(default_factory=lambda: list(DEFAULT_RESOURCE_GLOBS))
    resources: dict = field(default_factory=dict)
    neutral_band: float = 1.0
    new_resource_min_score: float = 70.0
    policies: dict = field(default_factory=dict)


#: A check either held, did not hold, or could not be evaluated. The third
#: state is not a passing one: a budget nobody measured is unverified, and
#: reporting it as PASS is a claim the run never earned.
CHECK_PASS = "pass"
CHECK_FAIL = "fail"
CHECK_SKIPPED = "skipped"
CHECK_STATES = (CHECK_PASS, CHECK_FAIL, CHECK_SKIPPED)


@dataclass(frozen=True)
class CheckResult:
    """One expectation's outcome.

    ``status`` is authoritative; ``passed`` is derived and true only for
    ``CHECK_PASS``, so no consumer can read a skip as a success by
    treating the boolean as the whole story.

    ``required`` decides what an unverifiable check does to a gate. A
    required check that could not be evaluated fails closed — the run did
    not demonstrate the property, and a merge gate that shrugs at missing
    evidence is not a gate. Declaring a check optional is the deliberate,
    visible way to accept the absence.
    """

    id: str
    status: str
    message: str
    required: bool = True

    def __post_init__(self) -> None:
        if self.status not in CHECK_STATES:
            raise ValueError(
                f"check {self.id!r}: unknown status {self.status!r}; "
                f"known states: {list(CHECK_STATES)}"
            )

    @classmethod
    def decide(
        cls, check_id: str, ok: bool, message: str, required: bool = True
    ) -> "CheckResult":
        """Build a pass/fail result from a boolean the caller computed."""
        return cls(
            id=check_id,
            status=CHECK_PASS if ok else CHECK_FAIL,
            message=message,
            required=required,
        )

    @classmethod
    def skip(cls, check_id: str, message: str, required: bool = True) -> "CheckResult":
        """Build a result for a check that could not be evaluated."""
        return cls(id=check_id, status=CHECK_SKIPPED, message=message, required=required)

    @property
    def passed(self) -> bool:
        return self.status == CHECK_PASS

    @property
    def skipped(self) -> bool:
        return self.status == CHECK_SKIPPED

    @property
    def unverified_requirement(self) -> bool:
        """A required property this run did not establish either way."""
        return self.skipped and self.required

    @property
    def satisfies_gate(self) -> bool:
        """Whether this result lets a gate through.

        A skipped *optional* check does; a skipped required one does not.
        """
        return self.passed or (self.skipped and not self.required)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "status": self.status,
            "passed": self.passed,
            "required": self.required,
            "message": self.message,
        }


def load_config(path: str) -> HarnessConfig:
    """Load ``.aiharness.json``; a missing file yields defaults, malformed
    JSON raises ``ValueError``."""
    p = Path(path)
    if not p.exists():
        return HarnessConfig()
    try:
        data = loads_strict(p.read_text(encoding="utf-8"))
    except DuplicateKeyError as exc:
        raise ValueError(f"invalid JSON in {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: config root must be an object")
    unknown = sorted(set(data) - KNOWN_CONFIG_KEYS)
    if unknown:
        raise ValueError(
            f"{path}: unknown config key(s) {unknown}; "
            f"known keys: {sorted(KNOWN_CONFIG_KEYS)}"
        )
    resource_globs = data.get("resource_globs", DEFAULT_RESOURCE_GLOBS)
    if (
        not isinstance(resource_globs, list)
        or not all(isinstance(item, str) and item for item in resource_globs)
    ):
        raise ValueError(f"{path}: resource_globs must be a list of non-empty strings")
    resources = _validate_string_mapping(
        data.get("resources", {}), f"{path}: resources"
    )
    policies = _validate_string_mapping(
        data.get("policies", {}), f"{path}: policies"
    )
    neutral_band = data.get("neutral_band", 1.0)
    if (
        isinstance(neutral_band, bool)
        or not isinstance(neutral_band, (int, float))
        or not math.isfinite(float(neutral_band))
        or neutral_band < 0
    ):
        raise ValueError(f"{path}: neutral_band must be a finite non-negative number")
    _validate_score(
        data.get("new_resource_min_score", 70.0),
        f"{path}: new_resource_min_score",
    )
    for pattern, spec in resources.items():
        validate_spec(spec, context=f"{path}: resources[{pattern!r}]")
    for policy_name, policy in policies.items():
        if not isinstance(policy, dict):
            raise ValueError(f"{path}: policies[{policy_name!r}] must be an object")
        unknown_policy = sorted(set(policy) - KNOWN_POLICY_KEYS)
        if unknown_policy:
            raise ValueError(
                f"{path}: policies[{policy_name!r}]: unknown policy key(s) "
                f"{unknown_policy}; known keys: {sorted(KNOWN_POLICY_KEYS)}"
            )
        if policy.get("fail_on") not in (None, "degraded", "mixed", "never"):
            raise ValueError(
                f"{path}: policies[{policy_name!r}]: fail_on must be "
                "'degraded', 'mixed', or 'never'"
            )
        for score_key in ("min_score", "min_lint_score"):
            if score_key in policy:
                _validate_score(
                    policy[score_key],
                    f"{path}: policies[{policy_name!r}].{score_key}",
                )
        if policy.get("on_inconclusive") not in (None, "fail", "report"):
            raise ValueError(
                f"{path}: policies[{policy_name!r}]: on_inconclusive must be "
                "'fail' or 'report'"
            )
        if "require_bound_evidence" in policy and not isinstance(
            policy["require_bound_evidence"], bool
        ):
            raise ValueError(
                f"{path}: policies[{policy_name!r}].require_bound_evidence "
                "must be a boolean"
            )
        if "require_valid" in policy and not isinstance(
            policy["require_valid"], bool
        ):
            raise ValueError(
                f"{path}: policies[{policy_name!r}].require_valid must be a boolean"
            )
    known_policies = set(BUILTIN_POLICIES) | set(policies)
    for pattern, spec in resources.items():
        policy_ref = spec.get("policy")
        if policy_ref is not None and policy_ref not in known_policies:
            raise ValueError(
                f"{path}: resources[{pattern!r}]: unknown policy {policy_ref!r}; "
                f"known policies: {sorted(known_policies)}"
            )
    cfg = HarnessConfig()
    if "resource_globs" in data:
        cfg.resource_globs = list(resource_globs)
    if "resources" in data:
        cfg.resources = dict(resources)
    if "neutral_band" in data:
        cfg.neutral_band = float(data["neutral_band"])
    if "new_resource_min_score" in data:
        cfg.new_resource_min_score = float(data["new_resource_min_score"])
    if "policies" in data:
        cfg.policies = dict(policies)
    return cfg


def policy_for_path(config: HarnessConfig, path: str) -> dict:
    """Resolve the effective policy for a path: the spec's named policy
    if declared, otherwise the built-in default (with the config-level
    new-resource floor applied)."""
    all_policies = {**BUILTIN_POLICIES, **config.policies}
    spec = spec_for_path(config, path)
    if spec and spec.get("policy"):
        declared = all_policies[spec["policy"]]
        base = dict(BUILTIN_POLICIES["default"])
        # A profile that declares only the old ``min_score`` must not be
        # overruled by the default profile's ``min_lint_score``, which the
        # merge would otherwise leave in place.
        if "min_score" in declared and "min_lint_score" not in declared:
            base.pop("min_lint_score", None)
        base.update(declared)
        base["name"] = spec["policy"]
        return _normalize_policy(base)
    base = dict(BUILTIN_POLICIES["default"])
    base["min_lint_score"] = config.new_resource_min_score
    base["name"] = "default"
    return _normalize_policy(base)


def _normalize_policy(policy: dict) -> dict:
    """Settle the ``min_score`` / ``min_lint_score`` alias, both ways.

    A config written against either name resolves to the same number, and
    both keys are present in the result so a caller reading the old name
    keeps working for one release.
    """
    resolved = dict(policy)
    if "min_score" in policy and "min_lint_score" not in policy:
        resolved["min_lint_score"] = float(policy["min_score"])
    resolved.setdefault("min_lint_score", BUILTIN_POLICIES["default"]["min_lint_score"])
    resolved["min_score"] = float(resolved["min_lint_score"])
    resolved["min_lint_score"] = float(resolved["min_lint_score"])
    resolved.setdefault("on_inconclusive", "report")
    resolved.setdefault("require_bound_evidence", False)
    return resolved


def _pattern_specificity(pattern: str) -> tuple:
    """Rank a glob so the most specific match wins.

    Selecting the alphabetically first match lets a broad catch-all
    silently outrank a narrow rule: ``**/*.md`` sorts before
    ``agents/*.md``, so adding a permissive project-wide pattern would
    quietly downgrade the policy on files that have a stricter rule of
    their own. Gates must not weaken as a side effect of adding an
    unrelated pattern.

    Specificity is ordered by: fewer wildcards first, then more literal
    (non-wildcard) characters, then more path segments, then the pattern
    text — so the result is total and deterministic.
    """
    wildcards = pattern.count("*") + pattern.count("?") + pattern.count("[")
    literals = sum(1 for ch in pattern if ch not in "*?[]")
    segments = pattern.count("/")
    return (wildcards, -literals, -segments, pattern)


def spec_for_path(config: HarnessConfig, path: str) -> Optional[dict]:
    """Resolve the expectation spec for a path: exact key first, then the
    most specific matching glob (ties broken deterministically)."""
    if path in config.resources:
        return config.resources[path]
    matches = [
        pattern
        for pattern in config.resources
        if fnmatch.fnmatch(path, pattern)
    ]
    if not matches:
        return None
    return config.resources[min(matches, key=_pattern_specificity)]


def _check(check_id: str, passed: bool, ok_msg: str, fail_msg: str) -> CheckResult:
    return CheckResult.decide(check_id, passed, ok_msg if passed else fail_msg)


def run_expectation_checks(resource: Resource, spec: dict) -> List[CheckResult]:
    """Run every expectation in ``spec`` against a resource. Results are
    sorted by check id so output is stable."""
    from aiharness.metrics import token_estimate
    from aiharness.scorecard import build_scorecard

    validate_spec(spec)
    results: List[CheckResult] = []
    text = resource.raw

    for i, needle in enumerate(spec.get("must_contain", [])):
        results.append(
            _check(
                f"must_contain[{i}]",
                needle in text,
                f"contains {needle!r}",
                f"expected text to contain {needle!r} but it does not",
            )
        )
    for i, needle in enumerate(spec.get("must_not_contain", [])):
        results.append(
            _check(
                f"must_not_contain[{i}]",
                needle not in text,
                f"does not contain {needle!r}",
                f"expected text to NOT contain {needle!r} but it does",
            )
        )
    for key, positive in (("must_match", True), ("must_not_match", False)):
        for i, pattern in enumerate(spec.get(key, [])):
            if len(pattern) > MAX_REGEX_LENGTH:
                results.append(
                    CheckResult(
                        id=f"{key}[{i}]",
                        status=CHECK_FAIL,
                        message=(
                            f"regex pattern is too long "
                            f"({len(pattern)} > {MAX_REGEX_LENGTH} chars)"
                        ),
                    )
                )
                continue
            try:
                matched = (
                    safe_regex.search(
                        pattern, text, timeout=REGEX_TIMEOUT_SECONDS
                    )
                    is not None
                )
            except TimeoutError:
                results.append(
                    CheckResult(
                        id=f"{key}[{i}]",
                        status=CHECK_FAIL,
                        message=(
                            f"regex {pattern!r} exceeded the "
                            f"{REGEX_TIMEOUT_SECONDS:g}-second safety limit"
                        ),
                    )
                )
                continue
            except safe_regex.error as exc:
                results.append(
                    CheckResult(
                        id=f"{key}[{i}]",
                        status=CHECK_FAIL,
                        message=f"invalid regex {pattern!r}: {exc}",
                    )
                )
                continue
            passed = matched if positive else not matched
            results.append(
                _check(
                    f"{key}[{i}]",
                    passed,
                    f"regex {pattern!r} check passed",
                    f"regex {pattern!r} check failed",
                )
            )
    if "required_sections" in spec:
        # Exact, normalized section-name matching: a hard gate must not
        # fuzzy-match substrings of unrelated headings.
        headings = {
            m.group(1).strip().lower()
            for m in re.finditer(r"(?m)^#{1,6}\s+(.+?)\s*$", text)
        }
        for i, section in enumerate(spec["required_sections"]):
            wanted = section.strip().lower()
            results.append(
                _check(
                    f"required_sections[{i}]",
                    wanted in headings,
                    f"section {section!r} present",
                    f"required section {section!r} is missing "
                    "(exact heading-name match, case-insensitive)",
                )
            )
    if "max_tokens" in spec:
        estimate = token_estimate(text)
        limit = int(spec["max_tokens"])
        results.append(
            _check(
                "max_tokens",
                estimate <= limit,
                f"token estimate {estimate} within limit {limit}",
                f"token estimate {estimate} exceeds limit {limit}",
            )
        )
    if "min_score" in spec:
        total = build_scorecard(resource).total
        floor = float(spec["min_score"])
        results.append(
            _check(
                "min_score",
                total >= floor,
                f"score {total:.1f} meets floor {floor:.1f}",
                f"score {total:.1f} is below floor {floor:.1f}",
            )
        )
    results.sort(key=lambda c: c.id)
    return results


def checks_pass(results: List[CheckResult]) -> bool:
    """Whether every check lets the gate through.

    A skipped *required* check does not: the run never established the
    property, and treating unverified as satisfied is how an unmeasured
    budget comes to report success.
    """
    return all(c.satisfies_gate for c in results)
