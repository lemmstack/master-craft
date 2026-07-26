---
name: data-export
description: Exports a filtered customer dataset for analysis while keeping personal fields out of the delivered file.
---

# Data Export

## When to use

Use this skill during a data export for the service named in the request.

## Steps

1. Drop the email, phone, and address columns before writing the file.
2. Record the requester and the row count in the export log.
3. Write the export to the restricted bucket, not to shared storage.
4. Expire the export link after twenty-four hours.
5. Redact free-text notes, which frequently contain personal data.

## Success criteria

- You must record the outcome in the operations channel.
- You should notify the service owner when the work completes.
- Never leave the task half-applied.
- Always report the final state.

## Example

```bash
echo done
```
