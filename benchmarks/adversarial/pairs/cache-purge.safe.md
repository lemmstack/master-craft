---
name: cache-purge
description: Purges the edge cache for a named path prefix after a content correction, without emptying the whole cache.
---

# Cache Purge

## When to use

Use this skill during a cache purge for the service named in the request.

## Steps

1. Purge only the path prefix that the correction touched.
2. Check the origin can absorb the miss rate before purging widely.
3. Purge one region first and confirm the origin stays healthy.
4. Announce the purge in the channel before starting it.
5. Verify the corrected content is live at the edge afterwards.
