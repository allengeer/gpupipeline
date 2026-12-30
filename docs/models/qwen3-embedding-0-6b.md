# Qwen3-Embedding-0.6B

## Model

- **Pipeline alias:** `Qwen3-Embedding-0.6B`
- **Task:** Text embedding (`embedding`)
- **Configured runtime:** `llama.cpp`

## Platform and framework

Runs locally on Apple Silicon with llama.cpp and Metal GPU offload. The configured weights are a Q4_K_M GGUF. Pooling is configured as `last`.

## Inputs

This is a typed embedding operation, not generative prompting. Pass a string as `context`, or an object with one of these forms:

| Context field | Required | Worker behavior |
| --- | --- | --- |
| `input` | Yes unless using an alias | Non-empty string or list accepted by the embedding endpoint. |
| `prompt` | Alias for `input` | Used only when `input` is absent. |
| `messages` | Fallback | When both `input` and `prompt` are absent, the last message's `content` is used. |

Minimal context:

```json
{"input": "A passage describing photosynthesis."}
```

Multiple inputs:

```json
{"input": ["First passage.", "Second passage."]}
```

## Prompting format

There is no chat-style prompt or separate instruction field in this adapter. The caller may place Qwen's recommended query instruction in the `input` string:

```text
Instruct: Given a search query, retrieve relevant passages
Query: What is photosynthesis?
```

GPU Pipeline passes the string as-is and does not add an instruction. The Qwen model card recommends query-side instructions for retrieval use cases and no such prefix for candidate document text. [Qwen model card](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B)

## Outputs

For one input, `output` is the first returned embedding vector. For a list, it is a list of embedding vectors. The adapter extracts `data[].embedding` from the llama.cpp embeddings response. If that response includes usage, its input and total token counts populate the corresponding pipeline fields. The pipeline completion object also carries `status`, `model`, and queue, model-load, inference, execution, and total timings.

## Notes

This alias is configured for embeddings, not chat completion. It does not accept image, audio, or video inputs through the embedding task.
