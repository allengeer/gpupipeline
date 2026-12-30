# flux2-klein-mlx

## Model

- Service alias `flux2-klein-mlx`
- Task `image-generation`
- Runtime `mflux`
- Variant `flux2-klein-base-4b`, quantization 4-bit

## Platform and framework

Apple Silicon macOS using MFlux and MLX. The configured model path is a local FLUX.2 Klein base 4B safetensors snapshot.

## Inputs

`prompt` or `text` is required and must be non-empty. When both are present, `prompt` takes precedence. Optional fields are `width` (default `512`), `height` (default `512`), `steps` (default `20`; takes precedence over `num_inference_steps`), `num_inference_steps` (default `20`), `seed` (random 31-bit value if omitted), and `guidance` (default `1.5`). Width and height must each be 256–1024, divisible by 16, and their product must not exceed 1,048,576 pixels. Steps must be 1–50. Guidance must be 1.0–10.0.

Minimal context

```json
{"prompt":"A quiet mountain observatory at dusk"}
```

## Prompting format

Use ordinary descriptive text in `prompt` or `text`. These values are passed directly to MFlux. The worker has no role/message template, or negative-prompt field. Generation controls are separate context fields. Implementation: [`mflux_image_server.py`](../../gpu_pipeline/mflux_image_server.py); the local MFlux example also passes a plain string as `prompt`: [local FLUX.2 guide](/Volumes/RAIDS/llms/.runtimes/mflux/src/mflux/models/flux2/README.md).

### Build a scene

Start with the subject and where it sits in the frame. Add one action or spatial relationship, then describe camera position, light source and medium. Set the canvas with numeric dimensions. Here the wide canvas leaves space for both banks.

```json
{
  "prompt": "A brass observatory stands on the left cliff above a tidal inlet. A narrow footbridge crosses the foreground toward its open door. Wide view from the opposite bank, horizon in the upper third. Amber window light reflects in blue dusk water. Gouache on rough paper, broad opaque strokes.",
  "width": 768,
  "height": 512,
  "seed": 42,
  "steps": 20,
  "guidance": 1.5
}
```

### Compare revisions

1. Save the first PNG and the entire context. The result includes the seed and steps. Keep your own copy of the prompt and guidance.
2. Change just the lighting sentence to “Cold daylight through sea mist softens the cliff edge.” Hold seed, size, steps and guidance fixed to compare the change.
3. For a different composition, vary only the seed. For a sampling comparison, keep the seed and compare 20 and 35 steps. Measure `output.generation_seconds` separately from queue and load time. These are experiments, with no guarantee of identical pixels across runtime versions.

### Render a label

Quote the exact short wording and reserve space for it. Check spelling in the saved PNG.

```json
{
  "prompt": "A front-facing navy enamel sign fills the frame. Center the words \"NORTH PIER\" in one line of large cream block lettering. Thin cream border, even diffuse light.",
  "width": 768,
  "height": 384,
  "seed": 17
}
```

In next-release source builds, include the original sign alongside the prompt.

```json
{"prompt":"Keep the lettering and repaint the sign blue","reference_images":["/absolute/path/sign.png"]}
```

The worker passes the ordered paths to `Flux2KleinEdit`. Older MFlux installations still support prompt-only generation and return an error for edits. Set `max_reference_images` to 0 on the catalog entry for those installations or use [GGUF reference editing](flux2-klein-gguf.md#edit-one-image).

## Outputs

The Pipeline result's `output` object contains `type: "image"`, PNG `path`, `mime_type: "image/png"`, `width`, `height`, `seed`, `steps`, `reference_count` (next release), and `generation_seconds`. Generated files are saved under `~/Library/Application Support/GPU Pipeline/generated-images/`. Queue/load/inference timings are separate Pipeline fields; token counts are null.

## Notes

This alias loads the local FLUX.2 Klein base 4B safetensors snapshot at 4-bit quantization. The model is held by a persistent MFlux worker while resident.
