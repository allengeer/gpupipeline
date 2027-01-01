# GPU Pipeline 0.10.0 · build 14

Release candidate for Apple silicon Macs. Publication pending.

## Service controls

Open the GPU Pipeline menu to check service status. **Stop Service** leaves the menu running and unloads the current user's agent until Start or the next login. **Restart Service** waits for shutdown and verifies the replacement over the service socket. **Quit GPU Pipeline Widget** only exits the desktop host.

Automatic and manual update checks wait until the service is running and the saved model list matches the active one. If you saved a checkpoint and chose Later, restart before checking for updates.

Wait for jobs and updates to finish before stopping. If the service becomes unreachable, check the installed agent and logs in `~/Library/Application Support/GPU Pipeline/logs`. Reopen the menu to refresh. After a failed handoff allow up to one minute for the reservation to expire. If the agent is stopped, use **Start Service**.

## Rescan Models

Select folders and review one new supported standalone SD checkpoint or identified LoRA per scan. Confirm the training family against the model publisher's metadata. Incomplete and unsupported entries cannot be selected. No model is downloaded or loaded. Cancel before saving to leave the catalog unchanged.

LoRAs require a running service. The service checks its catalog revision before saving. A checkpoint is saved separately and needs an idle restart to activate. Rescan to add another file or retry a conflict. To undo a checkpoint addition, stop the idle service, preserve the current config, restore the appropriate private config.json.bak-* copy and start again. Keep the queue database. Use the prior signed installer for an application rollback after draining work.

## Local verification

137 tests passed with the Swift integration test enabled. Release selection, menu state, all three client regressions, Swift release and Xcode desktop builds passed. A temporary install with an isolated launchd label passed start, restart, stop and KeepAlive checks. The live installation was left untouched.

Two alternating runs per version used the CPU-only stories15M CI model, 84 measured calls per run, concurrency 1, 2 and 4. Each row reports median and p95 request latency in milliseconds and aggregate output tokens per second.

| Version | Run | Median | p95 | Tokens/s |
|---|---:|---:|---:|---:|
| 0.9.0 | 1 | 11.81 | 57.42 | 1438 |
| 0.10.0 | 1 | 10.80 | 50.66 | 1676 |
| 0.9.0 | 2 | 11.60 | 45.09 | 1730 |
| 0.10.0 | 2 | 14.04 | 47.06 | 1438 |

Variation overlaps. No inference performance claim. Residency scenarios used simulated timings. Actual GPU renders and the user's queued downloads were not evaluated.
