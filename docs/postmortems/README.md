# Postmortems

Status: Process defined; no incidents recorded yet

Blameless write-ups of incidents, chaos-harness failures worth remembering, and bugs that broke a guarantee. The goal is to fix the system, not to find a person.

File each as `YYYY-MM-DD-short-title.md` using the template below.

## Template

```markdown
# <Title>

- Date: YYYY-MM-DD
- Severity: SEV1 (guarantee broken / data affected) | SEV2 (degraded) | SEV3 (near miss)
- Status: Draft | Final
- Authors:

## Summary
Two or three sentences: what happened, impact, how it was resolved.

## Impact
Which tenants, records or guarantees were affected, and for how long.

## Timeline (UTC)
| Time | Event |
|---|---|

## Root cause
The technical cause, and why existing safeguards didn't catch it.

## Detection
How it was noticed, and how long that took. Would an alert have caught it sooner?

## Resolution
What was done to stop the impact and recover.

## What went well / what didn't

## Action items
| Action | Type (prevent / detect / mitigate) | Owner | Tracking |
|---|---|---|---|

## Regression test
The test, or chaos seed, that now proves this can't recur.
```
