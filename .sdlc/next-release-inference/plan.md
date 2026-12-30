# Plan: Next-release inference controls (from spec.md 2026-12-30)

## Files that change
- Under `gpu_pipeline/` add `discovery.py`, `metrics.py`, `chains.py`. Edit `types.py`, `backend.py`, `pipeline.py`, `runtimes.py`, `image_jobs.py`, `service.py`, `client.py` and `__init__.py`.
- Under `SwiftClient/Sources/` edit `GPUPipelineClient/InferenceClient.swift`, `GPUPipelineMonitor/GPUPipelineMonitorApp.swift` and `GPUPipelineWidget/GPUPipelineWidget.swift`.
- Add `tests/test_discovery.py`, `tests/test_metrics.py`, `tests/test_cancellation.py`, `tests/test_chains.py` and `tests/InferenceControlTests.swift`. Edit `README.md` and `docs/app-adoption.md`.

## Order of work
1. Add offline CLI discovery for GGUF, MLX and Core ML. Skip symlinks, report scan errors and preview metadata, estimated memory, conflicts, uncertain matches and moves. Revalidate files and catalog, back up the original privately, then atomically add confirmed entries. Preserve overrides and restart to reload.
2. Add optional status and result fields. Sample macOS pressure and GPU utilization locally with bounded, off-thread system tools. Expose sample times, estimated model GiB and pause reason through existing status. Keep the bridge read-only.
3. Gate cold loads before eviction and again before loading. At critical pressure keep blocked jobs queued, let eligible resident jobs proceed and resume on a safe reading. Use a configurable 60-second default deadline per blocked job. Return `memory_pressure_timeout` with `retryable: true` on expiry. Missing data cannot clear a pause. Preserve budgets regardless of utilization.
4. Add idempotent cancellation from acceptance through completion. Remove queued jobs immediately. Track starting, running and CLI child processes. Request graceful shutdown, then force and reap only owned workers. Invalidate residency and prevent new execution if shutdown fails. Resolve each result once.
5. Add versioned linear chains. Validate named models, mappings, types and cycles before dispatch. Check actual artifacts before reuse. Run each ready step through the priority queue. Retain per-step timing, state and results under one reconnectable ID until restart. Stop downstream work on failure or cancellation.
6. Expose submit_chain, cancel and progress in both clients. Show all three metrics, sample age, stale or unavailable data and paused loads in the monitor and each widget size. Include accessible labels and examples.

## Risks
Worker termination requires a reload. Older peers may omit fields. Keep existing single-job messages compatible, avoid new dependencies and migrations, and leave generated files under caller control. Roll back by reverting the feature commits and restarting with the previous catalog backup.

## Proof
Use offline fixtures for repeated scans, missing components, symlink loops, collisions and stale writes. Verify backup restoration. Simulate high GPU use, pressure transitions, timeout, recovery and cancellation races with mock backends and disposable workers. Check both clients receive the timeout code and retry flag without loading or evicting under critical pressure. Cancel during startup, CLI execution and chains. Assert no cancellation before worker exit, no downstream work, leaks or overlap, explicit shutdown failure and unchanged terminal results on repeat requests. Exercise image-to-upscaler chaining, invalid references, missing files, concurrent clients, reconnect and restart over a temporary socket. Check legacy requests and bridge rejection of writes.

Run Python unit tests, Swift release build, Swift client integration checks and the separate unsigned desktop/widget Xcode build. Inspect all widget sizes and monitor with normal, paused, stale, unavailable and offline samples. Record any unverified checks.

## Deviations
Allen added per-model input resolution during implementation. Add `gpu_pipeline/inputs.py` for shared input rules and normalize both direct and chained requests before loading. Extend `gpu_pipeline/mflux_image_server.py` to use the installed Klein edit implementation when available, keeping the original text-only fallback, and correct `docs/models/flux2-klein-mlx.md`. Publish constraints to both clients. Cover mixed prompt and reference inputs, count limits, unsupported edits and missing files in the chain tests. Keep the existing single-runtime budget and never silently drop a reference.

Release preparation adds the requested version bump in pyproject.toml, SwiftClient/project.yml and the generated Xcode project. Use 0.4.0 (build 5) for this feature release and verify both bundles.
