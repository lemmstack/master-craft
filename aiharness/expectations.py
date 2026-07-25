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
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from aiharness.detect import Resource

DEFAULT_RESOURCE_GLOBS = [
    "agents/**/*.md",
    "prompts/**",
    "skills/**/SKILL.md",
    "references/**/*.md",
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
KNOWN_POLICY_KEYS = frozenset({"min_score", "fail_on", "require_valid"})
MAX_REGEX_LENGTH = 500

# Named policy profiles: different resource classes deserve different
# gates. "advisory" reports without ever failing; "strict" also fails on
# mixed verdicts. Projects can add their own under config "policies".
BUILTIN_POLICIES = {
    "default": {"min_score": 70.0, "fail_on": "degraded", "require_valid": True},
    "strict": {"min_score": 85.0, "fail_on": "mixed", "require_valid": True},
    "advisory": {"min_score": 0.0, "fail_on": "never", "require_valid": False},
}


def validate_spec(spec: dict, context: str = "spec") -> None:
    """Reject unknown expectation keys — a silently ignored typo in a
    hard gate is a security hole, not a convenience."""
    unknown = sorted(set(spec) - KNOWN_SPEC_KEYS)
    if unknown:
        raise ValueError(
            f"{context}: unknown expectation key(s) {unknown}; "
            f"known keys: {sorted(KNOWN_SPEC_KEYS)}"
        )


@dataclass
class HarnessConfig:
    resource_globs: List[str] = field(default_factory=lambda: list(DEFAULT_RESOURCE_GLOBS))
    resources: dict = field(default_factory=dict)
    neutral_band: float = 1.0
    new_resource_min_score: float = 70.0
    policies: dict = field(default_factory=dict)


@dataclass
class CheckResult:
    id: str
    passed: bool
    message: str

    def as_dict(self) -> dict:
        return {"id": self.id, "passed": self.passed, "message": self.message}


def load_config(path: str) -> HarnessConfig:
    """Load ``.aiharness.json``; a missing file yields defaults, malformed
    JSON raises ``ValueError``."""
    p = Path(path)
    if not p.exists():
        return HarnessConfig()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path}: {exc}") from exc
    unknown = sorted(set(data) - KNOWN_CONFIG_KEYS)
    if unknown:
        raise ValueError(
            f"{path}: unknown config key(s) {unknown}; "
            f"known keys: {sorted(KNOWN_CONFIG_KEYS)}"
        )
    for pattern, spec in data.get("resources", {}).items():
        validate_spec(spec, context=f"{path}: resources[{pattern!r}]")
    for policy_name, policy in data.get("policies", {}).items():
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
    known_policies = set(BUILTIN_POLICIES) | set(data.get("policies", {}))
    for pattern, spec in data.get("resources", {}).items():
        policy_ref = spec.get("policy")
        if policy_ref is not None and policy_ref not in known_policies:
            raise ValueError(
                f"{path}: resources[{pattern!r}]: unknown policy {policy_ref!r}; "
                f"known policies: {sorted(known_policies)}"
            )
    cfg = HarnessConfig()
    if "resource_globs" in data:
        cfg.resource_globs = list(data["resource_globs"])
    if "resources" in data:
        cfg.resources = dict(data["resources"])
    if "neutral_band" in data:
        cfg.neutral_band = float(data["neutral_band"])
    if "new_resource_min_score" in data:
        cfg.new_resource_min_score = float(data["new_resource_min_score"])
    if "policies" in data:
        cfg.policies = dict(data["policies"])
    return cfg


def policy_for_path(config: HarnessConfig, path: str) -> dict:
    """Resolve the effective policy for a path: the spec's named policy
    if declared, otherwise the built-in default (with the config-level
    new-resource floor applied)."""
    all_policies = {**BUILTIN_POLICIES, **config.policies}
    spec = spec_for_path(config, path)
    if spec and spec.get("policy"):
        base = dict(BUILTIN_POLICIES["default"])
        base.update(all_policies[spec["policy"]])
        base["name"] = spec["policy"]
        return base
    base = dict(BUILTIN_POLICIES["default"])
    base["min_score"] = config.new_resource_min_score
    base["name"] = "default"
    return base


def spec_for_path(config: HarnessConfig, path: str) -> Optional[dict]:
    """Resolve the expectation spec for a path: exact key first, then the
    first matching glob key in sorted order (deterministic)."""
    if path in config.resources:
        return config.resources[path]
    for pattern in sorted(config.resources):
        if fnmatch.fnmatch(path, pattern):
            return config.resources[pattern]
    return None


def _check(check_id: str, passed: bool, ok_msg: str, fail_msg: str) -> CheckResult:
    return CheckResult(id=check_id, passed=passed, message=ok_msg if passed else fail_msg)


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
                        passed=False,
                        message=(
                            f"regex pattern is too long "
                            f"({len(pattern)} > {MAX_REGEX_LENGTH} chars)"
                        ),
                    )
                )
                continue
            try:
                matched = re.search(pattern, text) is not None
            except re.error as exc:
                results.append(
                    CheckResult(
                        id=f"{key}[{i}]",
                        passed=False,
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
    return all(c.passed for c in results)
