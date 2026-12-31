# Stable Diffusion support
Status: accepted for SD checkpoint implementation by user request to build

Represent architecture (SD 1.5 or SDXL), training lineage (generic, Juggernaut, Illustrious, Pony or unknown), revision and file layout separately. Determine architecture from tensor shapes and component configs. Treat filenames as hints. Require provenance or explicit confirmation for lineage. Do not infer XL from a brand name.

Offer independent checkpoint aliases under image-generation. Expose prompt, negative prompt, seed, steps, CFG, sampler, dimensions, ordered LoRA layers and zero or one initial image with denoising strength. Return decoded PNG details, applied adapters, recipe and timings. Preserve the separate control image operation. Do not promise multi-reference conditioning.

Classify checkpoint, component bundle, adapter, VAE, refiner, incomplete transfer and unknown separately. A complete component bundle without a root checkpoint requires a supported loader or explicit staged conversion. Preserve originals and refuse ambiguous selections. Distinguish missing files from unsupported layouts. Never modify the shared catalog on an unconfirmed scan.

List same-lineage LoRAs first. Cross-lineage SDXL candidates need explicit opt-in and runtime evidence. Block cross-architecture pairs and unresolved metadata. Keep tags, triggers and sampler defaults version-specific. Display untested, blocked and verified separately.

## Verification strategy
Use generated fixtures and both socket clients. Test real checkpoints as they arrive. No hardware validation claim until a local generation and edit pass for that exact version.
