# Update GPU Pipeline from the Monitor

Approved by user. Baseline is the shipped 0.8.1 app.

## Outcome
Publish once from release CI. Existing users choose Update When Idle in the Monitor and receive a compatible desktop, widget, service and worker set without opening Installer. Keep the PKG for first installation and repair. Provide a signed, notarized standalone app download for the one-time transition from the PKG-only checker. Avoid requiring another PKG even for this transition. macOS may request permission to replace the app.

## Constraints to resolve in design
- Evaluate Sparkle 2 with a signed app archive and stable appcast on GitHub Releases. Publish the feed last, after verifying signatures, notarization, build numbers and accessible assets. Keep prereleases off stable. Document signing key custody and recovery.
- Launch the new app with a matching versioned service payload. Stage in a new user-owned directory, reuse compatible heavy dependencies and verify workers import the matching package. Never overwrite an active environment. Support headless service restart and multiple macOS users sharing the app. Keep old versions available until successful cutover.
- Distinguish model registration and preview refresh from software updates. Neither should require an installer. Never overwrite user configuration, custom runtime paths, weights or the preview cache.
- Coordinate admission and idle cutover inside the scheduler. Preserve every accepted job and lookup ID. Handle submissions during cutover, streaming clients where applicable, busy queues, and abandoned update attempts. Do not rely on a single status poll.
- Check socket version, catalog, queue recovery, worker readiness and widget after relaunch. If activation fails, restore the prior working service and compatible UI without dropping new writes. Require backward-compatible database transitions or defer the update.

## Acceptance evidence
Demonstrate a migration from 0.8.1 and a second update via the feed on Apple silicon. Test invalid signatures, missing assets, interrupted downloads, low disk, denied permissions, busy service, concurrent submissions, reboot mid-switch and failed health checks. Verify no PKG launch, no duplicate service or widget, and preserved results, model paths, LoRAs and settings. Test Python and Swift clients. No production rollout or signing changes during design.

## Model delivery
Make the newly downloaded SDXL checkpoints available through reviewed local registration, with explicit roles and compatible LoRAs. Keep downloads, drafts and untested refiners out of the active picker. Deliver the model work independently of update infrastructure.
