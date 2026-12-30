# Spec: Next-release inference controls (from intent.md 2026-12-30)
Status: accepted

## Source intent
[Accepted intent](intent.md), updated by Allen’s clarification on cancellation, automatic recovery and widget metrics.

## Requirements
1. **#4 Discovery.** Scan selected folders offline for GGUF, MLX and Core ML models without loading weights. Preview aliases, tasks, runtimes, paths and memory estimates. Flag incomplete bundles, uncertain matches, moves and conflicts. Preserve manual entries and avoid duplicates.
2. **#5 Chaining.** Run named steps in order with explicit input mappings. Report per-step status, output and timings. Stop downstream work on failure or cancellation. Support reconnects until restart.
3. **#7 Cancellation.** Remove queued jobs immediately. Stop service-owned loads and running jobs, including the active and remaining steps of a cancelled chain. Preserve completed results on repeat requests.
4. **#9 Memory pressure.** At critical system memory pressure, pause new model loads before eviction. Keep requests queued and cancellable. Resume automatically when pressure eases. Return a retryable error after a configurable timeout. Existing resident work may continue.
5. **Widgets and monitor.** Show GPU utilization (%), estimated model memory (GiB) and system memory pressure (normal, warning, critical or unknown) on small, medium and large widgets and the Mac monitor. Identify paused loads explicitly. Never pause solely because GPU utilization is high.

## Non-goals
No downloads, parallel branches, cross-restart history, external reporting or changes to existing single-job requests.

## Design
Preview metadata through the CLI. Skip symlinks, report unreadable paths, reject stale previews and atomically save confirmed additions. Restart the service to reload.

Validate references, cycles, models and known types before execution. Check outputs before dependent steps. Use the shared priority queue and one resident runtime. Leave generated files under caller control.

Try graceful cancellation first, then terminate and reap the owned worker if needed. Confirm cancellation only when work stops. Resolve completion races once. Recheck pressure independently of widget refresh and retain configured memory limits.

## Data and interfaces
Add versioned `submit_chain` and idempotent `cancel` to the socket and both clients. Reuse request IDs, `get` and `wait`. Add optional step results, error codes, metric timestamps and pause state. Keep the widget bridge read-only.

## Flagged concerns
- GPU utilization: show unavailable when macOS cannot provide a reading. Never substitute queue activity or zero, non-blocking.
- Widget refresh: show sample age and flag stale readings. WidgetKit controls refresh timing, non-blocking.
- Forced cancellation: a terminated model requires reloading. Report any failure to stop and prevent overlapping work, non-blocking.
- Unknown pressure: retain budget checks and show unknown. Missing readings must not clear a known critical pause, non-blocking.

## Verification strategy
Test discovery conflicts, image-to-upscaler chains, invalid mappings, reconnects, cancellation races, timeout and recovery. Run Python tests and Swift builds. Check both clients, the monitor and all widget sizes with normal, paused, stale, unavailable and offline data.
