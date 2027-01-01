# Plan
Round 1, Plan only. Used sdlc-reviewer fallback because codex-plan-review was unavailable.
- plan.md:13 — Important — LoRAs have separate storage. Addressed by using service revision checks, requiring connectivity to save adapters and reporting partial success per store.
- plan.md:20 — Important — Stopped and unreachable require distinct behavior. Added negative tests for an unresponsive registered agent and bootstrap without ping.

## Workspace
The RAID checkout on dc8855e has seven local modifications and two untracked planning directories. Three modified files match main byte for byte. The workflow, README, InferenceClient.swift and GPUPipelineDesktop.swift differ. Keep the checkout intact and reconcile before publishing.

## Build and verification

GitHub main remained c666637. The RAID menu modification updates the ownership link already on main. Its README and CI additions are present on main. The older typed LoRA change wrapper differs from the current dictionary interface. Preserve the older checkout separately. No live upgrades or queue operations were performed.

The desktop sandbox requires a private helper. The Xcode project builds an embedded XPC service from ServiceControls.swift. It delegates fixed actions to the installed menu_scan module and keeps the widget bridge read-only. The first sandbox probe failed lookup. Adding the XPCService dictionary fixed lookup. The existing installed v0.9.0 environment lacks menu_scan, so a full installed v0.10.0 menu click test remains open. Package smoke tests used a disposable HOME and agent.

## Code review, round 1 · 4482ee7

Standard depth. Two findings independently confirmed. Zero duplicates suppressed, zero rejected. Security found no new issue. No additional compliance requirements identified.

- gpu_pipeline/menu_scan.py:132 — Important — Saving a checkpoint and deferring restart could break updater health and rollback checks. Compare saved names to live names before offering updates.
- SwiftClient/Sources/GPUWidgetHost/GPUPipelineDesktop.swift:166 — Important — Updates while stopped could leave the app ahead of the service. Defer both manual and automatic checks until the service responds.

Both fixes use the same update preflight. A sandboxed test client exercised the XPC helper with a temporary home, isolated label and synthetic files. It observed “Deferred Start” while stopped, “Deferred Restart” after saving, and “check_update Ready” after restart. It saved a LoRA, confirmed no duplicate candidates and stopped the test service. No live jobs were changed.

With the compiled Swift integration harness enabled, python3 -m unittest discover -s tests -v reported “Ran 137 tests in 11.179s” and “OK”. The Swift release build reported “Build complete! (0.36 sec)”. The standalone tests printed “Release checks passed” and “Service control tests passed”. All three client regressions passed. No protected policy or reviewer configuration changed. See docs/release-0.10.0.md for benchmark limitations.

## Code review, round 2 · 583f598

The independent reviewer examined 4482ee7..583f598 at Standard depth. Both update issues were resolved. No new Bugs or Security findings, no additional compliance requirements, zero duplicates suppressed and no findings to send for verification. The signed payload passed strict nested signature verification and the disposable launch agent test. The sandboxed probe used the service operations directly rather than clicking the menu in the live installation. Human PR approval remains outstanding.
