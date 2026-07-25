"""Provider adapters: authoritative, versioned format validation.

Adapters own field sets.  Unknown fields are forward-compatibility warnings,
not non-suppressible schema failures: a provider may add a field before this
package releases a new pinned schema. Required fields, malformed values, and
invalid known-field types remain authoritative errors.
"""
from __future__ import annotations

from typing import Optional, Tuple

from aiharness.providers.agent_skills import AgentSkillsAdapter
from aiharness.providers.claude_code import ClaudeCodeAdapter


class _ForwardCompatibleAdapter:
    def __init__(self, adapter):
        self._adapter = adapter
        self.provider = adapter.provider
        self.standard = adapter.standard

    def detect(self, path: str, text: str):
        return self._adapter.detect(path, text)

    def validate(self, path: str, text: str, kind: str):
        findings = self._adapter.validate(path, text, kind)
        for finding in findings:
            if finding.rule_id.endswith(".frontmatter.unknown-field"):
                finding.severity = "warning"
                finding.confidence = min(finding.confidence, 0.8)
                finding.suppressible = True
                finding.message += " (schema may be newer than the pinned adapter)"
                finding.remediation = (
                    "Verify the field against the current provider documentation; "
                    "suppress with a rationale if it is valid, or remove it"
                )
        return findings


_ADAPTERS = [
    _ForwardCompatibleAdapter(ClaudeCodeAdapter()),
    _ForwardCompatibleAdapter(AgentSkillsAdapter()),
]


def get_adapter(path: str, text: str) -> Optional[Tuple[object, str]]:
    for adapter in _ADAPTERS:
        kind = adapter.detect(path, text)
        if kind is not None:
            return adapter, kind
    return None
