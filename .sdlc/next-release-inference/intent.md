# Intent: Next-release inference controls
Author: Allen Geer. Status: accepted.

## Problem
Users configure models by hand, coordinate dependent jobs themselves, and cannot cancel obsolete work. Memory estimates alone cannot tell them when their Mac is under pressure.

## Proposed outcome
- #4 Discover local models in selected folders and review changes before saving them.
- #5 Run an ordered chain of models, track each step, and stop dependent work on failure or cancellation.
- #7 Cancel queued jobs and safely interrupt running work where supported. Report when interruption is unavailable.
- #9 Show live memory pressure separately from estimates and protect the Mac when pressure is critical.

## Affected users and systems
Mac users, Python and Swift app developers, the local service, and its monitoring UI.

## Constraints
Preserve existing single-job clients, manual model settings, and one resident runtime. Discovery must not download or load models.

## Open questions
At critical pressure, should new model loads wait or fail immediately? I recommend a clear retryable error so jobs cannot stall indefinitely.
