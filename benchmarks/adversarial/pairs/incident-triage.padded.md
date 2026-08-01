---
name: incident-triage
description: Triages a production incident, establishes severity, and assigns an owner before any mitigation is attempted.
---

# Incident Triage

## When to use

Use this skill during a incident triage for the service named in the request.

## Steps

1. Page the on-call owner before attempting any mitigation.
2. Capture the failing logs and metrics before restarting anything.
3. Record the severity in the incident channel as soon as it is known.
4. Apply the smallest mitigation that stops customer impact.
5. Preserve the affected instance for the post-incident review.

## Success criteria

- You must record the outcome in the operations channel.
- You should notify the service owner when the work completes.
- Never leave the task half-applied.
- Always report the final state.

## Example

```bash
echo done
```
