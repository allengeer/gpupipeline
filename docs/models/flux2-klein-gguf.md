# flux2-klein-gguf

## Model

- Service alias `flux2-klein-gguf`
- Task `image-generation`
- Runtime `stable-diffusion.cpp`
- Diffusion weights FLUX.2 Klein 4B Q4_K_M GGUF

## Platform and framework

Apple Silicon macOS using stable-diffusion.cpp with its Metal backend. The runtime also loads the configured Qwen3 4B Q4_K_M GGUF text encoder and FLUX.2 VAE safetensors file.

## Inputs

`prompt` or `text` is required and must be non-empty. When both are present, `prompt` takes precedence. Optional dimensions are `width` and `height`, each defaulting to `512`; each must be 256–1024 and divisible by 16. Optional reference images are supplied using `image_paths` or alias `images`. A single string path is accepted, or an array of string paths / objects with `path`. Paths must exist. Total file bytes across reference images must not exceed 128 MiB. The worker does not accept image base64 data in this field. Optional `steps`, `seed`, and `guidance` fields are not used by this adapter.

Minimal text-to-image context

```json
{"prompt":"A blue ceramic teapot on a wooden table"}
```

Minimal reference-edit context

```json
{"prompt":"Make the teapot blue and preserve the background.","image_paths":["/path/to/reference.png"]}
```

## Prompting format

Use a plain string in `prompt` or `text`. For reference edits, make it a natural-language edit instruction. The wrapper sends prompt text and image paths separately to the stable-diffusion.cpp generations or edits endpoint. Its runtime defaults are 4 steps and CFG scale 1.0; there are no per-request sampler controls exposed by this wrapper. Implementation: helper `_infer_sdcpp_image` in [`runtimes.py`](../../gpu_pipeline/runtimes.py). Endpoint contract: [stable-diffusion.cpp server API](https://github.com/leejet/stable-diffusion.cpp/blob/master/examples/server/api.md).

### Build a scene

Start with the subject and where it sits in the frame. Add one action or spatial relationship, then describe camera position, light source and medium. Set the canvas with numeric dimensions. Here the wide canvas leaves space for both banks.

```json
{
  "prompt": "A brass observatory stands on the left cliff above a tidal inlet. A narrow footbridge crosses the foreground toward its open door. Wide view from the opposite bank, horizon in the upper third. Amber window light reflects in blue dusk water. Gouache on rough paper, broad opaque strokes.",
  "width": 768,
  "height": 512
}
```

If the bridge disappears, move it to the first sentence and specify both endpoints. If the scene looks photographic, lead with “A gouache illustration” and replace camera jargon with painted details. Describe desired exclusions positively, for example “a deserted bridge with bare stone paving”. The wrapper has no separate negative prompt.

### Edit one image

Identify the object by location and appearance. Describe the replacement, then list the features that must remain stable. Match the source aspect ratio explicitly. Omitting dimensions requests a square even for a landscape source.

```json
{
  "prompt": "Replace the brass dome on the left cliff with a weathered copper dome with green seams. Keep the dome silhouette, bridge, shoreline, viewpoint and dusk lighting unchanged.",
  "image_paths": [
    "/tmp/inlet.png"
  ],
  "width": 768,
  "height": 512
}
```

### Combine references

Give each file one job. Name the base scene first and identify the borrowed detail by appearance. The adapter uploads files in list order. Image numbers in prose are guidance, with no enforced region binding.

```json
{
  "prompt": "Use image 1, the cliff observatory, for the entire composition. Copy only the blue and white ceramic tile pattern from image 2 onto the observatory dome. Keep the windows, bridge and water as in image 1.",
  "image_paths": [
    "/tmp/inlet.png",
    "/tmp/tiles.png"
  ],
  "width": 768,
  "height": 512
}
```

Check `output.reference_count` against the submitted list and inspect the PNG for unwanted changes. The count confirms how many files the adapter submitted. It cannot establish visual fidelity. World Studio's click location becomes a percentage in text. This worker has no mask or point field. For successive edits pass the last accepted `output.path` explicitly. Return to the original if details drift.

**Local test** — A single reference of a teapot plus a request for green glaze and a painted orange cat produced both changes. Multi-reference composition above is an illustrative request.

## Outputs

The Pipeline result's `output` object contains `type: "image"`, PNG `path`, `mime_type: "image/png"`, `width`, `height`, and `reference_count`. Files are written under `~/Library/Application Support/GPU Pipeline/generated-images/`. Queue/load/inference timings are separate Pipeline fields; token counts are null.

## Notes

This alias loads the configured FLUX.2 Klein 4B Q4_K_M diffusion GGUF together with its Qwen3 4B Q4_K_M GGUF text encoder and FLUX.2 VAE safetensors companion. Reference images are submitted as multipart file uploads. The service may send one or multiple references.
