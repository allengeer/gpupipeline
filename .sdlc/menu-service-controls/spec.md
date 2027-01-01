# Spec: GPU Pipeline v0.10.0 (from intent.md 2027-01-01)
Status: accepted by user in chat on 2027-01-01 (reply “again” to specification approval request)

## Source intent
[Accepted menu controls and manual rescanning](intent.md)

## Requirements
1. Show Ready, Busy, Stopped, Changing or Unreachable when opening the menu. Keep the widget available after Stop. Quit affects only the widget.
2. Start restores the service. Stop lasts through the current login session unless explicitly started. Restart verifies shutdown before starting. Confirm readiness through the socket.
3. Refuse Stop and Restart during queued or active work, loading, catalog writes or updates. Give a retry explanation.
4. Rescan Models lets users choose folders, preview new checkpoints and LoRAs, and confirm additions. Skip partial files, flag ambiguous families and preserve existing settings. Distinguish saved entries from available models.

## Non-goals
No forced shutdown, background watcher, automatic downloads or changes to login preferences.

## Design
Serialize menu actions with updates. Check the current user's installed launch agent and socket separately. Reserve idle time through prepare_update before bootout. Abort on refusal or timeout. Bootstrap only the installed service and verify ping. Offer Start if restart fails after removal.

Reuse discovery and adapter inspection off the UI thread. Revalidate selected files and configuration before saving. Use atomic writes with backup. Refresh the adapter list and offer a separate idle restart for configuration changes.

## Data and interfaces
Keep existing socket messages, saved jobs, shared scheduler and single-runtime policy. Use a local discovery helper with structured results. Keep folder choices local. Apply AGENTS.md, REVIEW.md and the repository SDLC gates.

## Flagged concerns
- Busy or unresponsive service: block destructive actions and allow retry, non-blocking.
- Newly saved checkpoints: activation may require a restart, non-blocking.
- RAID checkout unavailable: reconcile any unpublished changes before publication, blocking for release.

## Verification strategy
Use disposable launch agents, isolated sockets and synthetic model files. Test KeepAlive, double clicks, restart failure, concurrent submissions, updater conflicts, interrupted downloads, duplicate scans and rollback. Run Python and Swift checks, client regressions, CI benchmarks and signed package smoke tests before release.
