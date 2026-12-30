# tatami-pbr

## Model

Qwen Image Edit 2509 INT8 ConvRot with five Comfy Tatami LoRAs and matched Marigold VAEs and conditioning tensors. Task `material-maps`.

## Platform and framework

Apple Silicon, stable-diffusion.cpp Metal CLI with the bundled [Tatami script](../../gpu_pipeline/tatami.dgl). The CLI reloads weights per job. Inference timing includes startup.

## Inputs

Supply one local RGB texture as `image` (path string or path object). Start with a 256 × 256 PNG. The script uses 32 pixels of wrap padding.

## Prompting format

There is no text prompt. For a generated material, first ask FLUX for an evenly lit, top-down, edge-to-edge texture without perspective or cast shadows. Use the returned PNG path in a separate request.

```json
{"image":"/tmp/limestone.png"}
```

## Outputs

`output.type` is `material-maps`. The keys of `output.maps` are `basecolor`, `roughness`, `ao`, `height` and `normal`. Each value is a PNG path. Normals use OpenGL orientation. `output.height_npy` points to a numeric height array.

## Notes

These adapters belong to Qwen Image Edit. Use a dedicated FLUX Klein style adapter for art direction. Allow substantial unified memory and disk space for this job.
