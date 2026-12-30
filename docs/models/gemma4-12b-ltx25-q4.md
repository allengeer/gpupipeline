# Gemma4-12B-LTX25-Q4

## Model

- **Pipeline alias:** `Gemma4-12B-LTX25-Q4`
- **Task:** LTX text encoder (`ltx-encoder`)
- **Configured runtime:** `mlx`

## Platform and framework

Runs on Apple Silicon through MLX using the LTX-2.5 MLX Gemma 4 text encoder implementation (`ltx_core_mlx`). The local Hugging Face-format MLX export is loaded with its tokenizer and quantization metadata. The adapter uses a dedicated compatible Python environment.

## Inputs

This is a typed text-encoding operation, not generative prompting. Pass a string as `context`, or an object with:

| Context field | Required | Worker behavior |
| --- | --- | --- |
| `input` | One of `input` or `prompt` | Non-empty text to encode. |
| `prompt` | Alias for `input` | Used only when `input` is absent. |
| `max_length` | No | Integer from `1` through `1024`. Defaults to `1024`. |

Minimal context:

```json
{"input": "A person walks through a rainy city at night."}
```

## Prompting format

Pass raw text through `input` or `prompt`. The worker tokenizes that string with the local tokenizer and sends it to the LTX Gemma text encoder. There is no generative prompt template, chat-role format, or separate system instruction in this adapter. See the local [LTX encoder worker](../../gpu_pipeline/ltx_text_encoder_server.py).

## Outputs

`output` is the worker's `summary` object with `sequence_length`, `hidden_size`, `layer_count`, and `encoded_tokens`. The worker also returns usage with `input_tokens` and `total_tokens`; the adapter maps those into pipeline token fields. The completion object separately carries `status`, `model`, and queue, model-load, inference, execution, and total timings. Per-layer hidden-state tensors are not returned to the client.

## Notes

The adapter returns summary metadata rather than the per-layer hidden-state tensors. This alias is an encoder component for an LTX workflow, not a general chat model.
