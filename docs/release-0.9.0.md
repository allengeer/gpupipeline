# GPU Pipeline 0.9.0 · build 12

**Release candidate.** The latest public release is [0.8.1](https://github.com/cogforce/gpupipeline/releases/tag/v0.8.1). Check [Cogforce releases](https://github.com/cogforce/gpupipeline/releases) for availability before upgrading. The candidate adds signed desktop updates, individual checkpoint discovery and input rules for dedicated inpainting models.

## Upgrade from 0.8.1

1. Once 0.9.0 is published, download the signed `GPUPipelineDesktop.zip` from its release. The 0.8.1 updater only understands installer packages. For a first installation, use the macOS PKG.
2. Pause submissions from World Studio, LLM Studio and other clients. Wait for running and queued work to finish. Keep any request IDs you need. The old service cannot reserve an idle interval.
3. Quit the desktop app, extract the ZIP and replace the existing `GPUPipelineDesktop.app` in the same Applications folder. Open it once for each user. Leave Application Support, the queue database, model weights and LoRA cache in place.
4. Check the desktop version in **About GPU Pipeline**. Confirm the service separately with the socket request `{"op":"status"}`. After ZIP activation, expect `service_version` to be `0.9.0` and `handoff_supported` to be true. Check the model list and reconnect to a saved request ID before resuming submissions. A PKG install may return a null service version.

For subsequent releases use **Check for Updates** in the menu bar. Automatic checks run every six hours when enabled. The user confirms installation. The service helper waits up to 30 minutes for an idle interval. Relaunch the desktop to retry if it times out. A failed service health check restores the previous LaunchAgent. The desktop itself stays at the new version.

## Choose a checkpoint

Discovery accepts one local safetensors file, so variants sharing a folder can be reviewed separately. Preview first. After confirming the model lineage, add `--apply` to register the file interactively. Reload the service when idle. Model weights are separate downloads.

```sh
gpu-pipeline discover "/path/to/DreamShaperXL_Lightning.safetensors" --sd-family sdxl --sd-profile lightning
```

| Tested checkpoint | Family | Input | Steps | Total seconds |
|---|---|---|---:|---:|
| DreamShaper XL Lightning SFW | sdxl | Text | 6 | 10.82 |
| DreamShaper XL Lightning | sdxl | Text | 6 | 12.28 |
| Illustrious XL v2 | illustrious | Text | 24 | 17.82 |
| Juggernaut XI | juggernaut-xl | Text | 24 | 18.00 |
| Lustify SDXL Inpainting | sdxl | Text, first render and center mask | 24 | 18.28 |
| DreamShaper XL Lightning SFW | sdxl | Same text with TileMapStyle v1 at 0.65 | 6 | 11.13 |

Each row is one Metal job at 512 × 512 with seed 42, including worker startup. All six PNGs decoded. The Lightning profile used guidance 2 and DPM++ 2M. Standard settings used guidance 7 and Euler. These observations do not establish a speedup or typical latency. The LoRA passed the worker’s tensor application check on the listed checkpoint only. Both SDXL refiner files still require a second-stage worker and remain excluded from standalone generation.

## Client changes

Read `models` from the socket at runtime. The five tested checkpoints are examples, not automatic additions to every installation. Treat new fields as optional with older services.

- Use `generation_defaults` for steps, guidance and sampler. Explicit request values override these defaults.
- For `checkpoint_role=inpainting` or `input_constraints.requires_mask=true`, require a prompt, exactly one initial image and a local mask. Both PNGs must match the requested output dimensions. Unmasked pixels can change. In the test the mean absolute intensity change was 49.6 inside the mask and 9.2 outside on a 0–255 scale.
- During the 60-second idle reservation, submissions and LoRA changes can return `retryable: true`. Back off and reconnect. If acceptance was uncertain, look up the original request ID before resubmitting. Only the updater should call `prepare_update`.

Example inpainting context for a registered dedicated checkpoint

```json
{
  "prompt": "Replace the roof with red clay tiles",
  "image_paths": ["/path/to/cottage.png"],
  "mask_path": "/path/to/roof-mask.png",
  "width": 512,
  "height": 512,
  "seed": 42
}
```

Read the resulting PNG from `output.path` on success.

## Verification and limits

All 127 automated tests passed in the candidate run, including Swift socket integration. The Cogforce build passed the Swift release checks, Apple notarization, Gatekeeper and Sparkle signature verification. A separate Sparkle test app upgraded from build 11 to 12 using a local feed, without the production widget or activation helper. A separate service test moved from 0.8.1 to 0.9.0 and forced a rollback. Configuration bytes and a saved SQLite result survived. That test managed processes directly. Live launchd cutover, widget reconnection and the public update feed remain unverified.
