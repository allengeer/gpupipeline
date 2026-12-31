# Stable Diffusion checkpoint support after 0.6.0
Status: accepted for SD checkpoint implementation by user request to build

## Files that change
GPU Pipeline gpu_pipeline/{discovery,runtimes,inputs,image_jobs,loras,capabilities,service,client}.py, a new gpu_pipeline/sd_checkpoints.py, SwiftClient client and monitor sources, corresponding Python and Swift fixtures, docs/app-adoption.md and docs/models. World Studio Sources/WorldBuildingStudio/CreativeInputPanel.swift, Package.swift and StudioDomainTests.swift for discovery and request parity.

## Order of work
1. Start from released 0.6.0. Discover completed files recursively under approved roots with bounded header inspection, ignoring partial downloads and symlinks. Validate single files and Diffusers manifests, required encoders, tokenizer assets, VAE, UNet and shard indexes. Prefer matching complete files. Offer explicit local conversion for compatible component layouts to a validated private cache with disk-space checks. Report unavailable converters precisely.
2. Extend the existing Metal sd-cli worker for SDXL Base and SD 1.5. Register general SDXL independently of Union ProMax. Support typed inputs, cancellation, output checks and scheduler timing with one resident runtime. Add versioned Juggernaut, Illustrious and Pony profiles using confirmed architecture and training metadata.
3. Expand LoRA eligibility, ID resolution and applied-weight checks. Preserve existing adapter and catalog IDs. Expose additive model and compatibility fields to Python and Swift. Update Studio grouping, controls, ordered layers and preview of changes before confirmation.
4. Test and benchmark through the shared scheduler. Report missing downloads and unverified profiles separately. Submit evidence for human review before release.

## Proof
Exercise nested files, duplicate checkpoints, truncated downloads, component-only directories, incomplete shards, conflicting metadata, SD 1.5 versus SDXL mismatch, bypass and blends. Assert both clients see the same capabilities. Run Python discovery tests, full unittest suite, Swift release build, Studio tests and CI benchmarks. For each available profile use one prompt, a fixed-seed edit, a compatible adapter and a negative pairing. Check PNG decode, adapter application, cold load, warm timings and memory. Ask before full benchmark matrix on each build.

## Risks and rollback
Avoid classifying all SDXL derivatives as interchangeable. Preserve original weights, aliases and catalog backups. Remove only new aliases and restore the previous configuration and build on rollback. Keep unvalidated conversions out of active discovery.
