# GPU Pipeline model catalog

[0.9.0 release candidate](../release-0.9.0.md) · Tested SDXL checkpoints and sampling defaults

The [0.8.1 socket snapshot](catalog.md) lists all 44 configured aliases on the reference Mac. The guides below cover individual models and shared workflows. Pages describe model-specific context fields, platform/framework, prompting format, result shape, and limitations.

Use the service alias in `InferenceClient.infer(model:context:)` or `InferenceClient.submit(model:context:)`. Common completion fields such as `status`, `error`, token counts, and queue/load/inference timings are documented in [app adoption](../app-adoption.md). The model list is local configuration, so an alias may be unavailable on another machine until its weights and runtime dependencies are configured there.

## Chat and multimodal chat

| Alias | Reference |
| --- | --- |
| `qwen3-8b` | [Qwen3 8B](qwen3-8b.md) |
| `qwen3-8b-mlx` | [Qwen3 8B MLX](qwen3-8b-mlx.md) |
| `gpt-oss-20b` | [GPT-OSS 20B](gpt-oss-20b.md) |
| `devstral-small-2-24b` | [Devstral Small 2 24B](devstral-small-2-24b.md) |
| `webthinker-r1-32b` | [WebThinker R1 32B](webthinker-r1-32b.md) |
| `qwen3-coder-30b` | [Qwen3 Coder 30B](qwen3-coder-30b.md) |
| `glm-4.7-flash` | [GLM 4.7 Flash](glm-4.7-flash.md) |
| `MiniCPM-o-4.5-vision` | [MiniCPM-o 4.5 Vision](MiniCPM-o-4.5-vision.md) |
| `Qwen4-35B-A3B` | [Qwen4 35B A3B](Qwen4-35B-A3B.md) |
| `Qwen4-35B-A3B-Heretic` | [Qwen4 35B A3B Heretic](Qwen4-35B-A3B-Heretic.md) |

## Images and vision

The JSON examples on each page are the value of `context`. Replace sample paths with files readable by the service. Check for `status == "succeeded"` before reading `output`.

| Goal | What to send | What comes back |
| --- | --- | --- |
| [Create variations](flux2-klein-mlx.md#compare-revisions) | Description, seed and sampling controls | PNG path and generation settings |
| [Edit or combine images](flux2-klein-gguf.md#combine-references) | Edit instruction and ordered local references | PNG path and reference count |
| [Read a document](glm-ocr-4bit.md#choose-a-recognition-task) | Image and recognition instruction | Text |
| [Locate objects](sam3-mxfp4.md#find-one-category-per-request) | One image and object phrase | Boxes, scores and mask dimensions |
| [Interpolate](rife-4-25.md#insert-frames-between-two-exposures) | Two frames and a fractional position | Array statistics only |
| [Condition SDXL](sdxl-union-promax.md) | Control image, control type and prompt | PNG path |
| [Extract PBR maps](tatami-pbr.md) | Material texture | Five PNG paths and height array |
| Upscale | One image | 4× PNG and statistics |
| Estimate depth | One image | Array statistics only |
| [Reconstruct a scene](sharp-coreml.md#export-a-single-view) | One image and optional decimation | Temporary PLY path |

For general scene composition see the [FLUX.2 overview](https://docs.bfl.ai/flux_2/flux2_overview). The individual pages list the controls exposed locally.

### Image model aliases

| Alias | Reference |
| --- | --- |
| `flux2-klein-gguf` | [FLUX.2 Klein GGUF](flux2-klein-gguf.md) |
| `flux2-klein-mlx` | [FLUX.2 Klein MLX](flux2-klein-mlx.md) |
| `flux2-klein-pixel-art` | [Pixel art](flux2-klein-pixel-art.md) |
| `sdxl-union-promax` | [Controlled generation](sdxl-union-promax.md) |
| `tatami-pbr` | [Material maps](tatami-pbr.md) |
| `Depth-Anything-V2-Small-CoreML` | [Depth Anything V2 Small Core ML](depth-anything-v2-small-coreml.md) |
| `GLM-OCR-4bit` | [GLM OCR 4-bit](glm-ocr-4bit.md) |
| `SAM3-MXFP4` | [SAM3 MXFP4](sam3-mxfp4.md) |
| `SHARP-CoreML` | [SHARP Core ML](sharp-coreml.md) |
| `Real-ESRGAN-x4plus` | [Real-ESRGAN x4plus](real-esrgan-x4plus.md) |
| `Real-ESRGAN-x4plus-anime-6B` | [Real-ESRGAN x4plus anime 6B](real-esrgan-x4plus-anime-6b.md) |
| `RIFE-4.25` | [RIFE 4.25](rife-4-25.md) |

## Audio and specialist models

| Alias | Reference |
| --- | --- |
| `Qwen3-TTS-Base-4bit` | [Qwen3 TTS Base 4-bit](qwen3-tts-base-4bit.md) |
| `Qwen3-TTS-VoiceDesign-4bit` | [Qwen3 TTS VoiceDesign 4-bit](qwen3-tts-voicedesign-4bit.md) |
| `Stable-Audio-3-Medium` | [Stable Audio 3 Medium](stable-audio-3-medium.md) |
| `Qwen3-Embedding-0.6B` | [Qwen3 Embedding 0.6B](qwen3-embedding-0-6b.md) |
| `Qwen3-Reranker-0.6B` | [Qwen3 Reranker 0.6B](qwen3-reranker-0-6b.md) |
| `Gemma4-12B-LTX25-Q4` | [Gemma 4 LTX 2.5 Q4](gemma4-12b-ltx25-q4.md) |
