---
name: release
description: Validate a release deterministically and load rollback guidance only when rollback is required.
allowed-tools: [Read, Bash]
---
# Release

Run [the validation script](scripts/validate.py) to parse the manifest, sort entries, and verify checksums.

Load [rollback guidance](references/rollback.md) only after validation fails or a rollback is explicitly requested.

