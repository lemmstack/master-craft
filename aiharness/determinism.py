"""Canonical serialization and determinism proof.

Every report the harness produces is hashed over a canonical JSON form:
sorted keys, floats rounded to 4 decimal places, no timestamps. Two runs
over identical inputs must produce byte-identical canonical JSON — the
``prove_determinism`` engine verifies that property empirically.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable, List

FLOAT_PRECISION = 4


def _normalize(value: Any) -> Any:
    if isinstance(value, float):
        rounded = round(value, FLOAT_PRECISION)
        # Represent whole floats as themselves, avoiding -0.0.
        if rounded == 0:
            return 0.0
        return rounded
    if isinstance(value, dict):
        return {str(k): _normalize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize(v) for v in value]
    return value


def canonical_json(payload: Any) -> str:
    """Serialize a payload to canonical JSON: sorted keys, compact
    separators, floats rounded to a fixed precision."""
    return json.dumps(
        _normalize(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )


def content_hash(payload: Any) -> str:
    """SHA-256 hex digest of the canonical JSON form of a payload."""
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


@dataclass
class DeterminismProof:
    runs: int
    hashes: List[str]
    deterministic: bool

    def as_dict(self) -> dict:
        return {
            "runs": self.runs,
            "hashes": list(self.hashes),
            "deterministic": self.deterministic,
        }


def prove_determinism(produce: Callable[[], Any], runs: int = 5) -> DeterminismProof:
    """Run ``produce`` repeatedly and verify every run hashes identically.

    ``produce`` must return a JSON-serializable payload. At least two runs
    are always performed.
    """
    runs = max(2, int(runs))
    hashes = [content_hash(produce()) for _ in range(runs)]
    return DeterminismProof(
        runs=runs, hashes=hashes, deterministic=len(set(hashes)) == 1
    )

