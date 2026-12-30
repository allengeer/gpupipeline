# Stable-Audio-3-Medium

## Model

- **Pipeline alias:** `Stable-Audio-3-Medium`
- **Task:** Music generation (`music-generation`)
- **Configured runtime:** `mlx-audio`

## Platform and framework

Runs on Apple Silicon through MLX and MLX-Audio. The model is loaded with MLX-Audio's music model loader from the configured local directory.

## Inputs

Pass a string or object as the GPU Pipeline `context`.

| Context field | Required | Worker behavior |
| --- | --- | --- |
| `text` | One of `text` or `prompt` | Audio caption. The worker trims it and rejects an empty value. |
| `prompt` | One of `text` or `prompt` | Alias used only when `text` is absent. |
| `duration_seconds` | No | Converted to a float and passed as `duration`. Worker default is `2`. |
| `steps` | No | Converted to an integer and passed to `generate`. Worker default is `4`. |
| `seed` | No | Converted to an integer and passed to `generate`. Worker default is `1`. |

Minimal context:

```json
{"text": "Warm lofi hip hop with dusty drums and mellow Rhodes piano."}
```

## Prompting format

The worker passes the caption as MLX-Audio's `text` argument. Use ordinary descriptive language. This adapter does not pass negative prompts, guidance scale, or any other generation settings beyond `duration_seconds`, `steps`, and `seed`.

## Outputs

The model output is an object with `type: "audio"`, `shape`, `sample_rate`, and `duration_seconds`. The worker evaluates the generated audio array in memory and computes duration as `shape[0] / sample_rate`. It does not write an audio file or return a `path`. The pipeline completion object separately carries `status`, `model`, any available token counts, and `queued_seconds`, `model_load_seconds`, `inference_seconds`, `execution_seconds`, and `total_seconds`.

## Notes

The current adapter evaluates and returns audio metadata, but does not write a playable audio artifact to disk. Do not assume `output.path` exists for this alias. Attached references are not consumed.
