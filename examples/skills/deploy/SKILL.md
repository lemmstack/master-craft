---
name: deploy
description: Deploy the application to staging and verify health before finishing.
---
# Deploy

Run the deploy pipeline for the staging environment. Verify the health
endpoint before reporting success.

## Steps

1. Run the build. Stop if the build fails.
2. Run the deploy script with the staging profile.
3. Check the `/healthz` endpoint. Retry twice with a short pause.
4. Report the deployed version and health status.

## Example

```bash
./scripts/deploy.sh --env staging
curl -fsS https://staging.example.test/healthz
```

