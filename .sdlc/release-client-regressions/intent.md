# Intent: GPU Pipeline release regression checks
Author: [name]. Status: accepted.

## Problem
Release checks do not show whether World Builder, LLM Studio, and zshart still work with each new GPU Pipeline version.

## Proposed outcome
Every release automatically reports a result for each app, identifies the version and failed operation, and distinguishes skipped checks from passes.

## Affected users and systems
GPU Pipeline maintainers and users of World Builder, LLM Studio, and zshart.

## Constraints
Keep routine tests independent of downloaded weights. Preserve Python and Swift compatibility, shared scheduling, and one resident model runtime.

## Open questions
- Should failures block publication when possible and alert maintainers for already published builds?
- Are World Building Studio (world-studio) and llmstudio the intended projects?
- Which workflows are essential? Suggested coverage includes a world assistant request, a chat completion, and a command suggestion without execution.
- Who should be credited as author?
