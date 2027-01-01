# Control the local GPU Pipeline service from the menu bar

Status: accepted by user in chat on 2027-01-01 for v0.10.0

## User outcome
A Mac user can stop, start or restart their per-user inference service from the menu bar. The menu stays available while the service is stopped. Quitting the widget remains independent.

## Success criteria
- Show when the service is ready, stopped, changing state or unreachable. A launch request alone cannot establish readiness.
- A deliberate stop survives launchd KeepAlive in the current login session. Start restores a responsive service.
- Protect active and queued work and prevent conflicting updates. Explain when the action is blocked and how to retry.
- Keep saved jobs, configuration, model files, external downloads and other users' processes untouched.
- Preserve Python and Swift client compatibility and the shared scheduler.

## Scope decisions
Include manual model rescanning alongside service controls. Protect active jobs and leave external downloads alone.
