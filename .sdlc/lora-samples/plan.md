# Local LoRA sample images
Status accepted by user, including idle local upgrade
## Files that change
gpu_pipeline/loras.py, service.py, new sample cache helper, SwiftClient client and monitor, World Studio CreativeInputPanel.swift and its Swift client dependency as needed, docs/app-adoption.md and related tests.
## Order of work
1. Match installed adapter IDs to the local versioned Civitai catalog by SHA-256. Select one eligible still per available adapter. Prefer known local samples. Cache validated images privately outside the repo. No downloads on socket reads or sample substitution across versions.
2. Return additive local sample paths, dimensions and provenance in loras and compatible models responses. Preserve existing preview fields, avoid fabricated settings and handle missing samples. Update Swift and Studio display. Do not change enabled adapters.
3. Test with offline fixtures, Swift clients, real catalog coverage, latency and restart lookup. Update the installed service at idle after checks, preserving queue and configuration. No public release.
## Proof and risks
Test missing, corrupt, mismatched and invalid sources and legacy decoding. Compare mounted images to query paths. Keep third-party assets local and avoid exposing private prompts. Preserve original wheel for rollback.

## Release extension
See [release-plan.md](release-plan.md) for the requested 0.8.1 release scope and verification.
