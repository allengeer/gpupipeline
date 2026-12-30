# GPU Pipeline

The per-user Python service accepts newline-delimited JSON over a Unix socket. Keep the Python and Swift clients compatible. Route inference through the shared scheduler and keep one model runtime resident at a time. Keep routine tests independent of downloaded weights.

## CI commands

- Python tests — `python3 -m unittest discover -s tests -v`
- Swift release build — `swift build --package-path SwiftClient -c release`

<!-- ai-sdlc:begin -->
## AI-Native SDLC Loop

This repository uses the AI-Native SDLC loop (https://claude.com/blog/the-ai-native-sdlc-playbook).

- Artifacts live in `.sdlc/<slug>/`: intent.md, spec.md, plan.md, review-findings.md
- A low-risk change may enter at Build with plan.md alone, declared by a person
- Project-root policy: REVIEW.md (passes, depth, sensitive paths, round cap), bands.yaml (control bands)
- No source code is written for a change without an accepted plan.md
- No gate is ever self-approved by the agent
- Six stage skills guide the loop: sdlc-plan -> sdlc-design -> sdlc-build -> sdlc-test -> sdlc-deploy -> sdlc-maintain
- The loop is active for as long as .sdlc/ exists; silence it with .sdlc/OPTOUT
<!-- ai-sdlc:end -->
