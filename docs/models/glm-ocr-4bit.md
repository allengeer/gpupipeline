# GLM-OCR-4bit

## Model

- Service alias `GLM-OCR-4bit`
- Task `vision`
- Runtime `mlx-vlm`

## Platform and framework

Apple Silicon macOS using MLX-VLM.

## Inputs

A request must include at least one image in `image`, `images`, or `video_frames`. Each item may be a local path string, `{"path":"..."}`, or `{"data":"<base64-or-data-URI>"}`. `image` is prepended to `images` when both are supplied. `video_frames` items are appended after those images. Optional `text` or `prompt` is passed as the instruction. Optional `options.max_tokens` defaults to `64`; `options.temperature` defaults to `0`.

Minimal context

```json
{"text":"Text Recognition:","image":"/path/to/document.png"}
```

## Prompting format

`text` takes precedence over `prompt`. The worker passes the resulting plain string to MLX-VLM without adding a service-side template or prefix. If neither key is supplied, it passes `Describe the input.`. Implementation: [`mlx_vlm_server.py`](../../gpu_pipeline/mlx_vlm_server.py). The local model-card example also uses plain `Describe this image.` text: [local GLM-OCR model card](/Volumes/RAIDS/llms/GLM-OCR-4bit/README.md).

### Choose a recognition task

Use the [GLM-OCR recognition prompts](https://huggingface.co/zai-org/GLM-OCR/blob/main/README.md) verbatim, including the trailing colon. Use `Text Recognition:` for prose, `Table Recognition:` for a table crop and `Formula Recognition:` for a single equation. These are model conventions. The worker does not select a mode for you.

```json
{
  "image": "/tmp/ledger-table.png",
  "text": "Table Recognition:",
  "options": {
    "max_tokens": 512,
    "temperature": 0
  }
}
```

Start with one upright crop containing all column headings. If the last row is cut off, raise the token budget or split the image into overlapping row groups. Check row counts and digits against the source. The worker returns text and provides no cell coordinates, layout detection or schema validation.

## Outputs

The Pipeline result's `output` is the MLX-VLM response's `.text` when present, otherwise the response itself. The current adapter does not return token usage fields, so Pipeline token counts are null. Queue and execution timing fields remain available.

## Notes

This adapter requires image input. It writes base64 image data to temporary PNG files before calling MLX-VLM. It does not validate image contents before inference.
