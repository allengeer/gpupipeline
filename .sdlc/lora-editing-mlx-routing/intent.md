# Intent: LoRA editing, discovery and reliable MLX routing
Author: Pending confirmation. Status: accepted.

## Problem
Users can select a LoRA that never takes effect or send a prompt to the wrong cached MLX model while receiving a success result. Finding compatible adapters requires manual catalog work.

## Proposed outcome
Discover and categorize local LoRAs, preserve user corrections and make compatible adapters searchable. Edit or combine images with independently adjustable LoRAs, blended or applied in sequence. Report what actually ran. MLX must use the configured model or fail before sending the prompt. Ship both issues in one signed, notarized macOS release.

## Affected users and systems
Mac users, connected apps including Zshart, the shared service, catalog, macOS UI, Python and Swift clients, and installer.

## Constraints
Keep discovery offline, preserve originals and existing client behavior, use the shared scheduler with one resident runtime, and keep routine tests independent of downloaded weights.

## Open questions
Who should be credited as the intent author?
