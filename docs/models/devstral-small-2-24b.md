# devstral-small-2-24b

## Model

Devstral Small 2 24B Instruct Q4_K_M. Service alias `devstral-small-2-24b`.

## Platform and framework

llama.cpp on Apple Silicon with Metal through llama-server. The configured alias requests 99 GPU layers.

## Inputs

Accepted context forms for this text-only alias:

- A string, treated as the single user message.
- An object with `messages`, an array of objects containing a string `role` and `content`. Use `system`, `user`, and `assistant` roles. For this text-only alias, use string content. The adapter accepts a content array syntactically, but this alias has no configured multimodal projector.
- Without `messages`, `text` or `prompt` supplies one user message.
- A top-level `options` object may contain `temperature` and `max_tokens`. Other generation keys are not forwarded by this adapter.

```json
{
  "messages": [
    {"role": "system", "content": "You are helping with a software change. Explain assumptions before proposing edits."},
    {"role": "user", "content": "Review this function for edge cases and suggest a patch:\n\n```python\ndef first(items):\n    return items[0]\n```"}
  ],
  "options": {"temperature": 0.7, "max_tokens": 512}
}
```

The configured context limit is 8192 tokens. The configured default output limit is 2048 tokens. The server receives a non-empty `messages` array. `options` only forwards `temperature` and `max_tokens` from the context.
## Prompting format

Send instructions as message content. Put persistent behavior in `system`, the current task in `user`, and previous turns in `assistant` history. The runtime passes the message list to the model server, which applies the model's bundled template. Do not put serialized template tokens in the content. The GGUF carries the model chat template, which llama-server applies. The GPU Pipeline chat request does not pass a `tools` schema, so send coding instructions and material as message content rather than expecting a tool call to execute. Local evidence: this alias's GGUF has a `tokenizer.chat_template` metadata field (checked with `llama-gguf`), and [`gpu_pipeline/runtimes.py`](../../gpu_pipeline/runtimes.py) starts llama-server without a custom template. [Devstral Small 2 model card](https://huggingface.co/mistralai/Devstral-Small-2-24B-Instruct-2512).
## Outputs

For a successful request, `output` is the assistant message content as a string. The result also has `status`, `request_id`, and `model`. Failed requests set `status` to a failure state and provide `error` instead of a successful assistant output. `input_tokens`, `output_tokens`, and `total_tokens` are integers when the runtime reports usage and otherwise may be `null`. `token_count_source` is `runtime` when both input and output counts are available. The service adds `queued_seconds`, `model_load_seconds`, `inference_seconds`, `execution_seconds`, and `total_seconds`.
## Notes

Configured context window is 8,192 tokens and the default output cap is 2,048 tokens.
