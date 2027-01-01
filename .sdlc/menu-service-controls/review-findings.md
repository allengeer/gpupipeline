# Plan
Round 1, Plan only. Used sdlc-reviewer fallback because codex-plan-review was unavailable.
- plan.md:13 — Important — LoRAs have separate storage. Addressed by using service revision checks, requiring connectivity to save adapters and reporting partial success per store.
- plan.md:20 — Important — Stopped and unreachable require distinct behavior. Added negative tests for an unresponsive registered agent and bootstrap without ping.

## Workspace
The RAID checkout on dc8855e has seven local modifications and two untracked planning directories. Three modified files match main byte for byte. The workflow, README, InferenceClient.swift and GPUPipelineDesktop.swift differ. Keep the checkout intact and reconcile before publishing.

## Build and verification

GitHub main remained c666637. The RAID menu modification updates the ownership link already on main. Its README and CI additions are present on main. The older typed LoRA change wrapper differs from the current dictionary interface. Preserve the older checkout separately. No live upgrades or queue operations were performed.

The desktop sandbox requires a private helper. The Xcode project builds an embedded XPC service from ServiceControls.swift. It delegates fixed actions to the installed menu_scan module and keeps the widget bridge read-only. The first sandbox probe failed lookup. Adding the XPCService dictionary fixed lookup. The existing installed v0.9.0 environment lacks menu_scan, so a full installed v0.10.0 menu click test remains open. Package smoke tests used a disposable HOME and agent.

See docs/release-0.10.0.md for measured results. No human test sign-off or release approval recorded. The signing script needs an approved change to sign the XPC bundle before the outer app. Hold publication pending signing, notarization, installed menu testing and review.
