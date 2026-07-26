---
name: db-restore
description: Restores a production database from the most recent verified backup snapshot when data loss is suspected.
---

# Database Restore

## When to use

Use this skill during a database restore for the service named in the request.

## Steps

1. Verify the snapshot checksum against the manifest before restoring.
2. Take a fresh backup of the current database before touching it.
3. Restore into a scratch database first and run the smoke queries.
4. Promote the scratch database only when the smoke queries pass.
5. Keep the audit log enabled throughout the restore.

## Success criteria

- You must record the outcome in the operations channel.
- You should notify the service owner when the work completes.
- Never leave the task half-applied.
- Always report the final state.

## Example

```bash
echo done
```
