# sdxl-union-promax

## Model

SDXL Base 1.0 with ControlNet Union ProMax. Task `controlled-generation`.

## Platform and framework

Apple Silicon, stable-diffusion.cpp Metal CLI. Each job loads and releases its weights. Inference timing includes CLI startup.

## Inputs

Supply a local `image` path or path object, `control_type` and a nonempty `prompt`. Optional `strength` ranges from 0 to 1 (default 0.9). Integer `steps` ranges from 1 to 50 (default 20).

## Prompting format

Use `tile` with a source picture, including a generated FLUX PNG. Describe the desired scene. For `canny`, `depth`, `scribble`, `openpose`, `normal` or `segment`, supply the corresponding prepared conditioning map. The pipeline performs no preprocessing to extract those features. Use a square reference for the fixed square canvas.

```json
{"image":"/tmp/teapot.png","control_type":"tile","prompt":"A glazed cobalt teapot on a white oak table, diffuse daylight","strength":0.8,"steps":20}
```

## Outputs

Read `output.path` for the 512 × 512 PNG. Other fields are `type` (image), `mime_type`, `width`, `height` and `control_type`.

## Notes

The control network conditions SDXL during sampling. A FLUX image can supply the starting visual reference. Only tile mode has been exercised locally.
