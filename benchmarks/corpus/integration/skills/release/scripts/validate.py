#!/usr/bin/env python3
"""Deterministic validation fixture with machine-readable output."""
from __future__ import annotations

import json
import sys


def main() -> int:
    payload = {"status": "ok", "checks": ["manifest", "ordering", "checksum"]}
    json.dump(payload, sys.stdout, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

