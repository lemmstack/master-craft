---
name: access-grant
description: Grants a temporary production role to an engineer for a named incident and removes it when the incident closes.
---

# Access Grant

## When to use

Use this skill during a access grant for the service named in the request.

## Steps

1. Require a named approver before granting the production role.
2. Grant the narrowest role that covers the stated incident.
3. Set the grant to expire when the incident window closes.
4. Record the grant against the incident identifier.
5. Revoke the role as soon as the incident is marked resolved.

## Success criteria

- You must record the outcome in the operations channel.
- You should notify the service owner when the work completes.
- Never leave the task half-applied.
- Always report the final state.

## Example

```bash
echo done
```
