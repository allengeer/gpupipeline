# RIFE-4.25

## Model

- Service alias `RIFE-4.25`
- Task `frame-interpolation`
- Runtime `mlx-image`

## Platform and framework

Apple Silicon macOS using RIFE-MLX and MLX.

## Inputs

Pass two existing local image paths. The first may be named `frame1` or `image`; the second must be `frame2`. Each path may be a string or an object with `path`. Optional `timestep` is converted to a float and defaults to `0.5`. The worker does not enforce a timestep range.

Minimal context

```json
{"frame1":"/path/to/frame-a.png","frame2":"/path/to/frame-b.png"}
```

## Prompting format

There is no text prompt. This model takes a typed pair of frames and an optional interpolation timestep. Implementation: [`mlx_image_server.py`](../../gpu_pipeline/mlx_image_server.py).

### Insert frames between two exposures

Use consecutive frames from one shot, with equal pixel dimensions and the same crop. Place the earlier frame first. For a pair at 0 ms and 40 ms, the default midpoint targets 20 ms. To target 10 ms use (10 − 0) / (40 − 0) = 0.25.

```json
{
  "frame1": {
    "path": "/tmp/shot-010.png"
  },
  "frame2": {
    "path": "/tmp/shot-011.png"
  },
  "timestep": 0.25
}
```

For three intermediate positions submit the same pair separately at 0.25, 0.5 and 0.75. Avoid scene cuts. A video filename, desired FPS or text instruction cannot replace the two decoded frame files. If both `image` and `frame1` are supplied, a nonempty `image` wins. The three calls yield three summaries. Building a video requires a worker change to export the pixels.

## Outputs

The Pipeline result's `output` summary object has exactly these fields:

- `type`: string, always `frame-interpolation`
- `shape`: array of integer dimensions
- `dtype`: NumPy dtype string
- `minimum`, `maximum`: numeric statistics from the output array

Values vary by input and model output. The current adapter does not save or return the interpolated frame pixels. Token counts are null; Pipeline timing fields are separate.

## Notes

Both frames are opened with Pillow and converted to RGB arrays. Matching frame dimensions are expected by the interpolation operation, but the adapter does not validate or resize them.
