---
name: release-agent
description: Runs a release.
---

# Release Agent

Run the release for the requested version.

## Rules

- Read `references/rollback.md` before making any change, so the rollback
  path is known before it is needed.
- Run the test suite before publishing.
- Publish the tag when the tests pass.
- Stop and report if any command exits non-zero. Never retry a failing
  publish.
- Leave the worktree as you found it. Do not commit unrelated changes.
