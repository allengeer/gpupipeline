# Depth-Anything-V2-Small-CoreML

## Model

- Service alias `Depth-Anything-V2-Small-CoreML`
- Task `depth-estimation`
- Runtime `coreml`

## Platform and framework

Apple Silicon macOS using Core ML and `coremltools`. The adapter loads the `.mlpackage` with `ComputeUnit.ALL`, allowing Core ML to select among supported CPU, GPU, and Neural Engine devices.

## Inputs

Pass one local image in `image`. The value may be a path string, `{"path":"..."}`, or `{"data":"<base64-or-data-URI>"}`. The service adapter also wraps a top-level string context as `image`.

Minimal context

```json
{"image":"/path/to/photo.png"}
```

## Prompting format

There is no text prompt. This is a typed image-to-depth request. The worker converts the image to RGB and resizes it to the Core ML model's declared input size. Implementation: [`coreml_server.py`](../../gpu_pipeline/coreml_server.py).

### Check depth variation

Use a view with a foreground object and a distant background.

```json
{
  "image": {
    "path": "/tmp/near-post-distant-hills.png"
  }
}
```

Compare minimum and maximum to check whether the prediction varies. The worker resizes to the model input dimensions. The summary cannot tell you the depth at a particular pixel or supply a grayscale map. Do not interpret the extrema as distances in metres.

## Outputs

The Pipeline result's `output` object has exactly these adapter fields:

- `type`: string, always `depth-map`
- `output_name`: string, the Core ML output feature name
- `shape`: array of integer dimensions
- `minimum`, `maximum`, `mean`: numeric statistics from the output array

The shape and statistics depend on the model response. The adapter returns no depth-map image file. Pipeline timing fields are separate; token counts are null for this runtime.

## Notes

Image decoding is handled by Pillow. Local path and base64 input are supported by the worker. The configured Core ML model uses all available Core ML compute units.
