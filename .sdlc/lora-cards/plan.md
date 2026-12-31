# LoRA cards and route discovery
Status: accepted by user in chat (implementation plan approved)

Base both releases on v0.5.1 in isolated worktrees. Preserve local edits and the installed catalog.
1. 0.5.2 adds conservative category suggestions for uncategorized entries, exact compatible aliases, existing trigger and strength parameters, ordered image inputs and PNG result details. Use local verified previews keyed by adapter ID, with a labelled empty state. Expose optional fields to Python and Swift and show them in the monitor. Never override user categories or substitute a different family.
2. 0.6.0 adds optional result descriptors and readiness evidence to model discovery. Distinguish blocked, unverified and verified. Invalidate stale evidence and preserve older clients. Keep one resident runtime and the shared queue.
3. Add weight-free fixtures for categories, previews, incompatible stacks, stale evidence and both clients. Run Python tests, Swift release builds, real two-image LoRA smoke and benchmark suite. Check packaging, upgrade, signatures, notarization and CI. Hold publication until human release gates are met. Roll back to 0.5.1 with original catalog.
