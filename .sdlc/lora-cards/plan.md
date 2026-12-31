# LoRA cards and route discovery
Status: accepted by user in chat (implementation plan approved)

Base both releases on v0.5.1 in isolated worktrees. Preserve local edits and the installed catalog.
1. 0.5.2 adds conservative category suggestions for uncategorized entries, exact compatible aliases, existing trigger and strength parameters, ordered image inputs and PNG result details. Use local verified previews keyed by adapter ID, with a labelled empty state. Expose optional fields to Python and Swift and show them in the monitor. Never override user categories or substitute a different family.
2. 0.6.0 adds optional result descriptors and readiness evidence to model discovery. Distinguish blocked, unverified and verified. Invalidate stale evidence and preserve older clients. Keep one resident runtime and the shared queue.
3. Add weight-free fixtures for categories, previews, incompatible stacks, stale evidence and both clients. Run Python tests, Swift release builds, real two-image LoRA smoke and benchmark suite. Check packaging, upgrade, signatures, notarization and CI. Hold publication until human release gates are met. Roll back to 0.5.1 with original catalog.

## Files that change

Implementation scope recorded after the approved outline. The 0.5.2 changes cover gpu_pipeline/loras.py, categories.json, a bundled PNG, the Swift client and monitor editor, tests/test_loras.py and tests/InferenceControlTests.swift. The 0.6.0 increment covers gpu_pipeline/capabilities.py, runtimes.py, service.py, the Swift client and tests/test_capabilities.py and tests/InferenceControlTests.swift. Both update docs/app-adoption.md, pyproject.toml and the Swift project versions.

## Proof

Step 3 above applies to each candidate. Reject a changed adapter or wrong-family substitution. Require the two-reference output to decode, the exact adapter ID to match and the model descriptor to reflect its actual result. Compare configuration and catalog bytes during an isolated upgrade and rollback. Human release review remains required.
