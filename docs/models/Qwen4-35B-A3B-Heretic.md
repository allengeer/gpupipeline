# Qwen4-35B-A3B-Heretic

## Model

Qwen4 35B A3B Heretic Q4_K_M. Service alias `Qwen4-35B-A3B-Heretic`.

## Platform and framework

Apple Silicon with llama.cpp and Metal through llama-server. The model uses its configured Qwen4 multimodal projector.

## Inputs

Accepted context forms for this configured text-and-image alias:

- A string, treated as a user text message.
- An object with `messages` containing role/content messages. Use a text string or a content array with text and image parts.
- Without `messages`, `text` or `prompt` supplies the text, and `image` or `images` supplies one or more local image paths. Image shorthand accepts a path string or a media object with `path`/`file`, `data`, or `url`. Data may be a data URL or base64 when `encoding` is `base64`. The same values can be used inside a `type: image` message part.
- A top-level `options` object may contain `temperature` and `max_tokens`. Other generation keys are not forwarded.

```json
{
  "messages": [
    {"role": "system", "content": "Describe visible details accurately."},
    {"role": "user", "content": [
      {"type": "text", "text": "What is in this picture?"},
      {"type": "image", "path": "/absolute/path/to/photo.png"}
    ]}
  ],
  "options": {"temperature": 0.2, "max_tokens": 256}
}
```

The configured context limit is 4096 tokens and the default output limit is 1024 tokens. The image is processed with this alias's configured `mmproj` file.
## Prompting format

Use a `system` message for instructions, a `user` message for the question and image part, and `assistant` messages only for prior turns. For an image request, keep the question and image together in the same user message as shown above. The service converts supported local image path/data parts to the llama.cpp image input format. It then sends role/content messages to llama-server. The exact GGUF includes `tokenizer.chat_template`, and llama-server applies that template automatically. Do not write serialized model tokens into the prompt. This modified local GGUF has a vision projector configured. Documented inputs for this alias are text and still images. The generic adapter can turn `video_frames` into image parts, but that path has not been validated for this modified quantization. Audio input is not configured. Local evidence: GGUF metadata checked with `llama-gguf`, the `mmproj_path` in `~/Library/Application Support/GPU Pipeline/config.json`, and [`gpu_pipeline/runtimes.py`](../../gpu_pipeline/runtimes.py). [Qwen4-35B-A3B model card](https://huggingface.co/Qwen/Qwen4-35B-A3B).
### Compare two still images

Use ordered content parts to keep each image beside its label. Specify what to compare and how to report uncertainty.

```json
{
  "messages": [
    {
      "role": "user",
      "content": [
        {
          "type": "text",
          "text": "A, original"
        },
        {
          "type": "image",
          "path": "/tmp/original.png"
        },
        {
          "type": "text",
          "text": "B, revision"
        },
        {
          "type": "image",
          "path": "/tmp/revised.png"
        },
        {
          "type": "text",
          "text": "Compare the bridge and roof in A and B. Give one line per feature. Say unclear if obscured."
        }
      ]
    }
  ]
}
```

This example illustrates adapter serialization. Multi-image accuracy has not been verified for this projector. If the runtime rejects the pair, ask the same question separately for each file. The answer is text. For a revised PNG use [FLUX GGUF](flux2-klein-gguf.md).

## Outputs

For a successful request, `output` is the assistant message content as a string. The image is input only. The result also has `status`, `request_id`, and `model`. Failed requests set `status` to a failure state and provide `error` instead of a successful assistant output. `input_tokens`, `output_tokens`, and `total_tokens` are integers when the runtime reports usage and otherwise may be `null`. `token_count_source` is `runtime` when both input and output counts are available. The service adds `queued_seconds`, `model_load_seconds`, `inference_seconds`, `execution_seconds`, and `total_seconds`.
## Notes

Configured task is `multimodal-chat`, context window 4,096 tokens, default output cap 1,024 tokens. The projector file is configured. Confirm modality support with a real request before treating audio/video as available.
