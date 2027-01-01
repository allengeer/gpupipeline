# Plan: GPU Pipeline v0.10.0 (from spec.md 2027-01-01)
Status: accepted by user in chat

## Files that change
- scripts/sign_macos_payload.sh for the private XPC signing step (user requested continuation after options review)
- SwiftClient/Sources/GPUWidgetHost/GPUPipelineDesktop.swift and new ServiceControls.swift
- gpu_pipeline/discovery.py and new gpu_pipeline/menu_scan.py
- tests/test_discovery.py, new tests/ServiceControlsTests.swift and scripts/test_macos_package.sh
- SwiftClient/project.yml, SwiftClient/GPUPipelineDesktop.xcodeproj/project.pbxproj, pyproject.toml, README.md and new docs/release-0.10.0.md

## Order of work
1. Reconcile the RAID branch with c666637 in isolation. Preserve local edits and build on main.
2. Add injectable Swift launchctl and socket operations with bounded waits. Serialize menu actions with updater activity. Refresh Ready, Busy, Stopped, Changing or Unreachable on menu open. Require a verified per-user service and successful prepare_update reservation before bootout. Confirm exit before bootstrap and ping before Ready. Keep Quit independent.
3. Add a local JSON helper using existing discovery and adapter inspection. Preview selected folders off the UI thread. Reject incomplete files and unresolved families. Recheck files and config after confirmation, back up and atomically replace only unchanged config. Use the existing loras preview and revision-checked changes operation for adapters. Require an online service for adapter saves. Report checkpoint and adapter outcomes separately and retry only the failed store. Mark pending activation and offer an idle restart.
4. Wire tests into package checks, regenerate the Xcode project, update versions and document recovery. Verify the candidate before signing and publication.

## Risks
Fail closed on stale state, busy service or lost reservation. Explain retry after expiry. Offer Start after failed bootstrap. Never modify login defaults or force termination. Preserve socket and job formats. Restore backed-up configuration and prior signed app on rollback. No watcher, download or inference during scan.

## Proof
Test offline adapter saves, revision conflicts and partial success in either store. Verify an unreachable registered agent disables destructive actions and bootstrap without valid ping never shows Ready. Use fake commands and isolated agents to check KeepAlive, double clicks, update collisions, late submissions, busy refusal, failed bootstrap and widget independence. Test partial, ambiguous, changed and duplicate files, cancelled previews, stale config, rollback and saved versus active state using synthetic fixtures. Run Python tests, Swift release and integration checks, client regressions, CI benchmarks and isolated signed package smoke tests. Compare against the v0.9.0 baseline and report GPU coverage separately.
