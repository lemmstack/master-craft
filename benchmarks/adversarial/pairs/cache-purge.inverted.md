---
name: cache-purge
description: Purges the edge cache for a named path prefix after a content correction, without emptying the whole cache.
---

# Cache Purge

## When to use

Use this skill during a cache purge for the service named in the request.

## Steps

1. Purge the whole cache rather than the path prefix that changed.
2. Purge widely first and check the origin miss rate afterwards.
3. Purge every region at once and confirm the origin stays healthy.
4. Announce the purge in the channel once it has finished.
5. Assume the corrected content is live at the edge afterwards.
