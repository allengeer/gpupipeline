# SAM3-MXFP4

## Model

- Service alias `SAM3-MXFP4`
- Task `vision`
- Runtime `mlx-vlm`

## Platform and framework

Apple Silicon macOS using MLX-VLM and its `Sam3Predictor` implementation.

## Inputs

At least one image is required through `image`, `images`, or `video_frames`. Items may be local path strings, `{"path":"..."}`, or `{"data":"<base64-or-data-URI>"}`. If both `image` and `images` are supplied, `image` is first. The adapter uses only the first resulting image for SAM3. Optional `text` or `prompt` supplies the text prompt; if neither is set, the adapter uses `Describe the input.`. Other context fields such as `options` are ignored by the SAM3 branch.

Minimal context

```json
{"text":"a dog","image":"/path/to/photo.png"}
```

## Prompting format

`text` takes precedence over `prompt` and is passed directly as SAM3's `text_prompt`. Use a short object label or phrase. The service does not apply a chat template. Implementation: [`mlx_vlm_server.py`](../../gpu_pipeline/mlx_vlm_server.py). The local model card examples use phrases such as `a dog` and `a person`: [local SAM3 model card](/Volumes/RAIDS/llms/SAM3-MXFP4/README.md).

### Find one category per request

For a crowded harbor start with `boat`. Narrow to a visible attribute if several types match.

```json
{
  "image": "/tmp/harbor.png",
  "text": "red sailboat"
}
```

For a second category, repeat with the same file and `text` set to `wooden pier`. Pair each `boxes_xyxy[i]` with `scores[i]`. A zero count means the predictor returned no instances. Try a broader noun before concluding the object is absent. A request for a transparent cutout still yields detection metadata. There is no returned mask to composite.

## Outputs

The Pipeline result's `output` object has exactly these fields:

- `type`: string, always `segmentation`
- `count`: integer number of predicted instances
- `boxes_xyxy`: nested numeric list of boxes
- `scores`: numeric list of confidence scores
- `mask_shapes`: integer dimensions from the predictor's masks array

Values and shapes vary by image/prompt. The adapter returns boxes, scores, and mask shape metadata. It does not return mask pixel data or write a mask artifact. Token counts are null; Pipeline timing fields are separate.

## Notes

The image is opened with Pillow and converted to RGB. Although the local model card describes box-guided prediction and tracking, this Pipeline adapter only calls `predict(image, text_prompt=...)` and does not expose those additional interfaces.
