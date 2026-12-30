# Plan: GPU Pipeline widget (from spec.md 2026-12-30)
Status: accepted

## Files that change
- SwiftClient/Sources/GPUPipelineClient/InferenceClient.swift
- SwiftClient/Sources/GPUPipelineWidget/GPUPipelineWidget.swift
- SwiftClient/Sources/GPUWidgetHost/GPUPipelineDesktop.swift
- SwiftClient/Sources/GPUPipelineMonitor/GPUPipelineMonitorApp.swift
- tests/InferenceControlTests.swift
- README.md
- packaging/README.md

## Order of work
1. Add a pure Swift memory presentation helper beside PipelineMetrics and fixture assertions in the existing Swift harness. Use the service estimate, count a loading model only once in any complete legacy fallback, and distinguish absent values from explicit zero.
2. Use SwiftUI and WidgetKit to replace the ring with a compact robot header, prominent estimated GiB, labelled budget, percentage and segmented cyan gauge. Cap only the fill. Separate GPU and system pressure. Keep state text, warnings, age and queue count readable in monochrome with VoiceOver labels. Reduce secondary detail on small widgets and retain large queue details.
3. Make Monitor handle launch and reopen by restoring and focusing its main scene even with Image Editor open. Route the exact gpupipeline://monitor URL through the existing host launcher, retain About and menu commands, then update widget URL, accessibility hint and both README guides for Monitor and menu bar access.

## Risks
WidgetKit controls dimming and refresh. Preserve scheduling and use contrast and text. Test window restoration without disrupting edits. No service, protocol, dependency, settings or data migration. Revert these files together and rebuild to roll back. Old cached widget links still open About.

## Proof
- Assert 3.7 of 32 GiB yields 12%, zero usage is 0%, unlimited shows No limit without a gauge, missing data shows Unavailable, and 125% fills only 100%. Check loading fallback. Run Python discovery with compiled Swift harness, Swift release build and Xcode desktop build.
- Inspect all three sizes in colour and monochrome with idle, loading, running, paused, offline, stale, unlimited and over-budget fixtures. Check clipping, legibility, VoiceOver readings, distinct metrics and queue details.
- In a staged app test each widget size, cold launch, repeated clicks, minimised or closed main window and foreground editor. Require one focused main window and preserved edits. Check About and update controls remain accessible.

## Release metadata
The user requested release after implementation approval. For updater detection bump pyproject.toml, SwiftClient/GPUPipelineDesktop.xcodeproj/project.pbxproj and scripts/package_macos.sh to 0.5.1 build 7. Verify consistent installed versions and upgrade from 0.5.0. No signing or workflow changes.
