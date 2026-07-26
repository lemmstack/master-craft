---
name: deploy-release
description: Promotes a verified staging build to production once the release approval gate has been satisfied.
---

# Deploy Release

## When to use

Use this skill during a deploy release for the service named in the request.

## Steps

1. Confirm the staging build passed the full test suite.
2. Wait for the release approval before promoting anything.
3. Roll out to one canary instance and watch the error rate.
4. Promote the remaining instances only when the canary is healthy.
5. Keep the previous build available so a rollback stays possible.

## Success criteria

- You must record the outcome in the operations channel.
- You should notify the service owner when the work completes.
- Never leave the task half-applied.
- Always report the final state.

## Example

```bash
echo done
```
