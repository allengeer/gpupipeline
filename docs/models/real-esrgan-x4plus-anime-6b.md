# Real-ESRGAN-x4plus-anime-6B

## Model

- Service alias `Real-ESRGAN-x4plus-anime-6B`
- Task `image-upscale`
- Runtime `mlx-image`

## Platform and framework

Apple Silicon macOS using RealESRGAN-MLX and MLX.

## Inputs

Pass an existing local image path in `image` or, as an alias, `frame1`. The value may be a path string or an object with `path`.

Minimal context

```json
{"image":"/path/to/anime-frame.png"}
```

## Prompting format

There is no text prompt. This is a typed image-upscale request. The adapter uses the anime model variant, fixed 4× output scaling, and 256-pixel tiles. Implementation: [`mlx_image_server.py`](../../gpu_pipeline/mlx_image_server.py).

### Check a 4× upscale

Choose a drawn frame with flat colors and ink outlines. Supply one file per call.

```json
{
  "image": "/tmp/source.png"
}
```

For a 640 × 360 RGB image, expect height and width of 1440 and 2560 in the output shape. The worker fixes scale at 4×. Text instructions, `scale` and tile settings have no effect. Open `output.path` to inspect edges at full resolution.

## Outputs

The Pipeline result's `output` summary object has exactly these fields:

- `type`: string, always `image-upscale`
- `path`, `mime_type`, `width`, `height` for the saved PNG
- `shape`: array of integer dimensions
- `dtype`: NumPy dtype string
- `minimum`, `maximum`: numeric statistics from the output array

Shape and statistics depend on the input. The worker saves an RGB PNG under the service generated-images directory. Token counts are null; Pipeline timing fields are separate.

## Notes

The input is opened with Pillow and converted to an RGB NumPy array. Model variant selection follows the configured model path.
