# SHARP-CoreML

## Model

- Service alias `SHARP-CoreML`
- Task `3d-reconstruction`
- Runtime `coreml`

## Platform and framework

Apple Silicon macOS using the local SHARP Swift runner and Core ML. The worker compiles a Swift bridge against Core ML, Core Image, and AppKit when the runtime starts.

## Inputs

`image` is required and must be an existing local image path, either as a string or an object with `path`. Optional `decimation` is converted to a float and defaults to `0.5`. The adapter does not expose focal length; its Swift bridge uses a fixed 1536-pixel focal length.

Minimal context

```json
{"image":"/path/to/single-view.png"}
```

## Prompting format

There is no text prompt. This is a typed single-image 3D reconstruction request. Implementation: [`sharp_server.py`](../../gpu_pipeline/sharp_server.py), with the Core ML dispatch in [`coreml_server.py`](../../gpu_pipeline/coreml_server.py).

### Export a single view

Choose a clear view of the subject. Keep the same file when comparing export settings.

```json
{
  "image": "/tmp/courtyard.png",
  "decimation": 0.25
}
```

Compare the PLY file size and visual coverage with the default export. The runner records `gaussian_count` before export decimation. Use the PLY header for the saved vertex count. Copy the temporary file into the project before relying on it across sessions. A prompt cannot select a second camera view.

## Outputs

The Pipeline result's `output` object has exactly these adapter fields:

- `type`: string, always `3d-gaussian-splat`
- `path`: temporary PLY artifact path
- `gaussian_count`: integer
- `bytes`: integer file size
- `inference_seconds`: numeric runtime measured inside the Swift runner

The exact path, Gaussian count, byte size, and runtime vary. The artifact is a PLY file in the system temporary directory. Pipeline timing fields are separate; token counts are null.

## Notes

The worker accepts standard image files readable by the SHARP Swift runner. It preprocesses the image using SHARP's runner and passes the requested decimation value to PLY saving.
