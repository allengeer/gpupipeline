# Plan: LoRA editing and MLX routing (from spec.md 2026-12-30)
Status: accepted

## Files that change
- In gpu_pipeline/ edit runtimes.py, discovery.py, image_jobs.py, inputs.py, chains.py, pipeline.py, service.py and client.py. Add loras.py.
- In SwiftClient/Sources/ edit GPUPipelineClient/InferenceClient.swift and GPUPipelineMonitor/GPUPipelineMonitorApp.swift. Add GPUPipelineMonitor/ImageEditor.swift and edit GPUWidgetHost/GPUPipelineDesktop.swift.
- In tests/ add test_mlx_routing.py and test_loras.py. Extend test_discovery.py, test_image_jobs.py, test_chains.py, test_cancellation.py and InferenceControlTests.swift.
- Edit scripts/package_macos.sh and scripts/sign_macos_payload.sh to embed and sign the monitor. Update README.md, docs/app-adoption.md, pyproject.toml, SwiftClient/project.yml and SwiftClient/GPUPipelineDesktop.xcodeproj/project.pbxproj.

## Order of work
1. Bind MLX chat to the unique configured path on each startup. Reject missing or ambiguous targets before inference. Preserve other backends.
2. Extend offline discovery to preview selected folders, validate bounded metadata, distinguish adapters from checkpoints, flag uncertain compatibility and confirm before atomic saves. Preserve IDs, categories and overrides across rescans.
3. Validate ordered references, compatible catalog IDs, finite strengths and supported settings. Route blends through an isolated sd-cli job in the shared scheduler. Reject partial or missing per-adapter evidence. Use existing chains for sequential edits with prior output, per-stage prompts, cancellation and failure attribution.
4. Expose optional catalog, recipe and result fields through the socket and both clients. Build monitor search, category editing, compatibility explanations, triggers, reference previews, reordering, independent strength controls, bypass, reset and recipe replay.
5. Embed the monitor as a signed helper app in the desktop bundle. Launch it from the menu without exposing writes on the widget bridge. Document usage and align v0.5.0 versions.
6. After review and green CI, build a signed and notarized candidate from the merged revision with compatible Metal sd-cli and sd-server. Verify it before creating the public tag. Publish that exact package and checksum with the tag in one GitHub release so the existing workflow verifies the published asset.

## Risks
Back up the catalog privately before changes. Preserve legacy aliases, plain edits and originals. Reject injected tags, unknown settings and unverified adapters. Keep one runtime resident. Verify the helper identity and bundled libraries. Show setup guidance for missing engines or weights. Roll back with the prior package and catalog backup.

## Proof
Use weight-free fixtures for first, second, absent, duplicate, empty and switched MLX targets and inspect outgoing payloads. Test malformed scans, duplicates, moves, overrides, incompatible checkpoints, both clients, partial loads, stage handoff, cancellation and clean subsequent jobs. Run Python tests, Swift release and desktop builds. Upgrade v0.4.0 on a test Mac and test clean installation, signature, stapling, service, widget and menu launch. Check category search, triggers, compatibility warnings, preview, reorder, reset and replay with identical settings and unchanged source hashes. Exercise live MLX and real 9B single edits, multi-reference blends, changed strengths, bypass and reversed stages. Block release without per-adapter strength and application evidence, passing CI and verified upgrade.

## Implementation notes
Concurrent release-client-regression edits appeared in the original checkout. Work continued in a separate worktree on feature/issues-22-23 based on the accepted design and plan, excluding those unrelated changes. No planned source file or scope changes. The adapter catalog lives beside config.json in loras.json so scanning and categorization do not rewrite existing model definitions.

Build checks completed with SwiftPM release, local ad-hoc Xcode desktop and widget compilation, Python compileall and shell syntax checks. Formal tests, real MLX and 9B inference, UI interaction, signing, notarization and upgrade proof remain pending.

## Verification corrections

Review required content-based move detection even if the old filename is reused, unambiguous family inference and per-alias preset strengths. GitHub run 52810021132 also exposed a transient permission error on a signal-zero process-group probe after successful termination in the cancellation suite. Within the planned runtime and cancellation files, retry only this probe within its existing deadline. Preserve quarantine for persistent denial and failed termination. Add deterministic tests for both outcomes and rerun the suite.
