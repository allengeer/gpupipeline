# Spec: Client regression checks (from intent.md 2026-12-30)
Status: accepted

## Source intent
[Accepted release regression intent](intent.md)

## Requirements
1. Check every v* tag before CI publication and check independently published releases on publication.
2. Verify World Building Studio’s Swift assistant reply, LLM Studio’s chat response and zshart’s local model discovery and suggestion. Never execute suggestions.
3. Report version, app, operation and outcome for all three. Fail CI on failure, timeout or missing coverage.

## Non-goals
Exclude GUI automation, model quality and performance.

## Design
Run isolated client scenarios against the release service over a temporary Unix socket. Use the real scheduler and one deterministic runtime without weights. Use the Swift and Python SDKs and reproduce LLM Studio’s socket exchange. Publish a CI summary and report even on test failure.

## Data and interfaces
Use synthetic inputs and existing newline-delimited JSON. No API or storage changes. Follow AGENTS.md and REVIEW.md. No applicable control band or additional organization policy was found.

## Flagged concerns
- Coverage: CI would test client contracts derived from world-studio, llmstudio and zshart. App-only changes could escape detection. Reviewer to confirm this boundary, blocking.
- Published releases: CI can flag failures after publication but cannot prevent those releases, non-blocking.
- Author credit: unspecified, non-blocking.

## Verification strategy
Run Python tests, build Swift in release mode and run all scenarios. Break each expected reply in turn and simulate a timeout to verify failure reporting and continued coverage. Check tag and publication triggers.
