# Qwen3-TTS-VoiceDesign-4bit

## Model

- **Pipeline alias:** `Qwen3-TTS-VoiceDesign-4bit`
- **Task:** Text-to-speech (`tts`)
- **Configured runtime:** `mlx-audio`

## Platform and framework

Runs on Apple Silicon through MLX and MLX-Audio. The model is loaded from the configured local model directory by the MLX-Audio TTS loader.

## Inputs

Pass a string or object as the GPU Pipeline `context`.

| Context field | Required | Worker behavior |
| --- | --- | --- |
| `text` | One of `text` or `prompt` | Text to synthesize. The worker trims it and rejects an empty value. |
| `prompt` | One of `text` or `prompt` | Alias used only when `text` is absent. |
| `instruct` | Yes for this model | Passed to MLX-Audio as the VoiceDesign voice description. The model raises an error if it is missing or empty. |
| `max_tokens` | No | Integer forwarded to MLX-Audio. Worker default is `256`. |
| `voice` | No | Accepted and forwarded by the worker, but ignored by this VoiceDesign generation path. |

Minimal context:

```json
{"text": "Hello there.", "instruct": "A warm, clear adult narrator speaking slowly."}
```

## Prompting format

`text` or `prompt` is the speech content. `instruct` is a separate natural-language description of the voice. It is required by the VoiceDesign model. Do not combine the voice description into a special token format. The worker does not pass reference audio or reference text.

## Outputs

The model output is an object with `type: "audio"`, `path`, and `bytes`. The worker adds `sample_rate`, `channels`, and `duration_seconds` only when the saved file has a `.wav` extension. The pipeline completion object separately carries `status`, `model`, any available token counts, and `queued_seconds`, `model_load_seconds`, `inference_seconds`, `execution_seconds`, and `total_seconds`.

## Notes

The worker saves audio under the operating system temporary directory in `gpu-pipeline-audio-output`. It does not accept attached audio or image references as synthesis inputs.
