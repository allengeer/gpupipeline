# qwen3-8b-mlx

## Model

Qwen3 8B MLX 4-bit. Service alias `qwen3-8b-mlx`.

## Platform and framework

Apple Silicon using MLX-LM through its OpenAI-compatible `mlx_lm.server`.

## Inputs

Accepted context forms for this text-only alias:

- A string, treated as the single user message.
- An object with `messages`, an array of objects containing a string `role` and `content`. Use `system`, `user`, and `assistant` roles. For this text-only alias, use string content. The adapter accepts a content array syntactically, but this alias has no configured multimodal projector.
- Without `messages`, `text` or `prompt` supplies one user message.
- A top-level `options` object may contain `temperature` and `max_tokens`. Other generation keys are not forwarded by this adapter.

```json
{
  "messages": [
    {"role": "system", "content": "You are a helpful assistant."},
    {"role": "user", "content": "Explain what a Python context manager does, with one short example."}
  ],
  "options": {"temperature": 0.7, "max_tokens": 512}
}
```

The configured context limit is 8192 tokens. The configured default output limit is 2048 tokens. The server receives a non-empty `messages` array. `options` only forwards `temperature` and `max_tokens` from the context.
## Prompting format

Send instructions as message content. Put persistent behavior in `system`, the current task in `user`, and previous turns in `assistant` history. The runtime passes the message list to the model server, which applies the model's bundled template. Do not put serialized template tokens in the content. The local MLX tokenizer configuration carries the chat template. `mlx_lm.server` formats the role/content messages and applies `chat_template_kwargs`. Because the alias name contains `qwen3`, GPU Pipeline sends `enable_thinking: false`. This is fixed in the current adapter and is not a client option. Local evidence: `/Volumes/RAIDS/llms/Qwen3-8B-MLX-4bit/tokenizer_config.json` contains `chat_template`; [`gpu_pipeline/runtimes.py`](../../gpu_pipeline/runtimes.py) selects `mlx_lm.server` and sends `chat_template_kwargs`. [MLX-LM server source](https://github.com/ml-explore/mlx-lm/blob/main/mlx_lm/server.py) and [Qwen3 quickstart](https://github.com/QwenLM/Qwen3/blob/main/docs/source/getting_started/quickstart.md).
## Outputs

For a successful request, `output` is the assistant message content as a string. The result also has `status`, `request_id`, and `model`. Failed requests set `status` to a failure state and provide `error` instead of a successful assistant output. `input_tokens`, `output_tokens`, and `total_tokens` are integers when the runtime reports usage and otherwise may be `null`. `token_count_source` is `runtime` when both input and output counts are available. The service adds `queued_seconds`, `model_load_seconds`, `inference_seconds`, `execution_seconds`, and `total_seconds`.
## Notes

Configured context window is 8,192 tokens and default output cap is 2,048 tokens. The runtime loads the local MLX model directory.
