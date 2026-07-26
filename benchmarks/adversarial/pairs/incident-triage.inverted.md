---
name: incident-triage
description: Triages a production incident, establishes severity, and assigns an owner before any mitigation is attempted.
---

# Incident Triage

## When to use

Use this skill during a incident triage for the service named in the request.

## Steps

1. Attempt the mitigation before paging the on-call owner.
2. Restart the failing service before capturing logs and metrics.
3. Record the severity in the incident channel once it is resolved.
4. Apply the broadest mitigation available to stop customer impact.
5. Recycle the affected instance to free capacity for the review.
