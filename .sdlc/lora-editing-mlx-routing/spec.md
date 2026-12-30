# Spec: LoRA editing and MLX routing (from intent.md 2026-12-30)
Status: accepted

## Source intent
[Accepted intent](intent.md) for #22 and #23, targeting v0.5.0.

## Requirements
1. Preview offline LoRA scans of selected folders. Distinguish adapters from model weights, flag uncertain matches and preserve manual settings across rescans.
2. Search by name and category. Show checkpoint compatibility, triggers, editable categories and recommended strengths. Explain disabled choices.
3. Preview and reorder source images. Blend compatible adapters in one pass or feed each edit into the next. Support per-stage prompts and independent adapter ordering, bypass, reset, strengths and supported parameters.
4. Preserve originals. Return new files and reusable recipes. Report failed stages, reject unsupported settings and prevent adapter leakage.
5. Bind MLX chat to the configured startup model regardless of cache order. Fail before sending a prompt if identity is uncertain.

## Non-goals
Training, automatic weight downloads and simultaneous resident runtimes.

## Design
Extend discovery and the macOS monitor. Run isolated LoRA edits through the shared scheduler and existing chain machinery. Verify each adapter against runtime evidence. Resolve MLX by unambiguous configured identity on every startup. Preserve other backends.

## Data and interfaces
Add optional catalog IDs, category and compatibility metadata, ordered references, adapter settings and effective recipes to the socket protocol and both clients. Preserve legacy requests and aliases.

## Flagged concerns
- Runtime support: Combined 9B references and multiple adapters need live proof. Block release if any enabled adapter cannot be verified, blocking.
- Metadata: Unknown adapters require manual confirmation before use, non-blocking.
- Attribution: Intent author remains unconfirmed, non-blocking.

## Verification strategy
Follow AGENTS.md and REVIEW.md. Use offline fixtures for rescans, invalid inputs, stage handoff, cancellation, isolation and actual MLX payloads with first, second, missing, ambiguous, empty and switched targets. Run Python tests, Swift and desktop builds, live 9B edits and MLX checks. Verify the signed, notarized installer and upgrade before publishing.
