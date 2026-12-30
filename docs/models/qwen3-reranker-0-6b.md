# Qwen3-Reranker-0.6B

## Model

- **Pipeline alias:** `Qwen3-Reranker-0.6B`
- **Task:** Reranking (`rerank`)
- **Configured runtime:** `llama.cpp`

## Platform and framework

Runs locally on Apple Silicon with llama.cpp and Metal GPU offload. The configured weights are a Q4_K_M GGUF.

## Inputs

This is a typed reranking operation, not generative prompting. Pass an object as `context`.

| Context field | Required | Worker behavior |
| --- | --- | --- |
| `query` | One of `query` or `prompt` | Query string or structured value forwarded to llama.cpp. |
| `prompt` | Alias for `query` | Used only when `query` is absent. |
| `documents` | One of `documents` or `texts` | Required non-empty list of candidates. |
| `texts` | Alias for `documents` | Used only when `documents` is absent. |

Minimal context:

```json
{"query": "What causes tides?", "documents": ["Tides are caused mainly by the Moon's gravity.", "A recipe for bread."]}
```

## Prompting format

GPU Pipeline passes `query` and `documents` as typed fields to llama.cpp's `/rerank` endpoint. There is no separate instruction field and callers do not construct a chat prompt. Model-specific formatting is handled by the llama.cpp reranking endpoint and configured GGUF. [Qwen model card](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B)

## Outputs

`output` is the llama.cpp response's `results` value when present, otherwise the full response object. Its item fields are passed through unchanged. If the response includes usage, input and total token counts populate the pipeline fields. The pipeline completion object also carries `status`, `model`, and queue, model-load, inference, execution, and total timings.

## Notes

This task ranks supplied candidates against a query. It does not generate a free-form answer or embeddings for direct downstream storage.
