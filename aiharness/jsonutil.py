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


def load_json_file(path: str):
    """Read and strictly parse a JSON file, naming the file on failure."""
    from pathlib import Path

    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"cannot read {path}: {exc.strerror or exc}") from None
    try:
        return loads_strict(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc}") from None
    except DuplicateKeyError as exc:
        raise ValueError(f"{path}: {exc}") from None
