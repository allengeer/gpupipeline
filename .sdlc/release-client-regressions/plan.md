# Plan: Client regression checks (from spec.md 2026-12-30)
Status: accepted

## Files that change
- tests/client_regressions.py
- tests/WorldStudioRegression.swift
- tests/test_client_regressions.py
- .github/workflows/macos.yml

## Order of work
1. Build a Python standard library runner using the checked-out release's PipelineService, real scheduler, temporary socket and one deterministic backend. Initialize all three results as missing.
2. Compile the World Studio assistant probe with the Swift SDK. Exercise LLM Studio’s same-socket accepted and completed events, chat conversion and separate wait recovery after disconnect, then zshart’s Python SDK local discovery and suggestion. Compare suggestions as text only.
3. Bound each scenario and compiler process, clean up on timeout and continue after errors. Write version, app, operation and outcome to JSON and the Actions summary. Fail unless all three pass.
4. Add fault tests. Run the suite in a separate read-only macOS job required by publication on v* pushes. Also run on published releases using the release tag. Exclude publication events from installer and signing jobs. Always upload results.

## Risks
Contract tests can miss app changes, packaging defects and model behavior. Published releases can only be flagged. Keep protocol and storage unchanged. No migration. Revert the workflow and tests together.

## Proof
Run Python discovery and the Swift release build. Run all three against synthetic inputs without weights or GUIs. Corrupt each reply separately, force timeout and missing coverage, and verify nonzero exit, accurate reports and unaffected cases. Check workflow triggers, tag checkout, failure uploads and publication dependencies for tag pushes and independent releases.
