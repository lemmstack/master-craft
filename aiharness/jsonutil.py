"""Strict JSON parsing for configuration and policy inputs."""
from __future__ import annotations

import json


class DuplicateKeyError(ValueError):
    """Raised when a JSON object repeats a key."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKeyError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def loads_strict(text: str):
    """Parse JSON while rejecting ambiguous duplicate object keys."""
    return json.loads(text, object_pairs_hook=_unique_object)
