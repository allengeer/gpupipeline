# Models advertised by GPU Pipeline 0.8.1

This Mac advertised 44 aliases in the 31 December 2026 snapshot. They include 13 FLUX Klein 9B LoRA presets sharing two model families. The scheduler loads a runtime on demand. Listing an alias does not confirm successful inference or current residency.

## Query your installation

Send `{"op":"models"}` followed by a newline over the service socket. Use `name` unchanged when submitting. For a compact listing with the installed Python client, run

```python
import asyncio
from gpu_pipeline import InferenceClient

async def show_models():
    client = InferenceClient()
    for model in await client.models():
        print(model["task"], model["name"], model["runtime"])
    print("Resident", (await client.status())["resident_models"])

asyncio.run(show_models())
```

## Reading the results

Images gives the advertised range of input image counts. A plus means the service supplies no upper count. Check `input_constraints` for reference support and byte limits before sending files. A summary contains metadata only. File results refer to local paths.

For a model picker, look up the adapter ID in `model.lora_samples`. For an adapter browser, use `adapters[].sample` from the `loras` operation. Prefer the verified bundled `preview`, then a readable local sample, then a placeholder. Compatible aliases share images. The catalog has 104 samples across 107 registered adapters, so adding the row counts would double-count them.

## 3d-reconstruction (1)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `SHARP-CoreML` | coreml | 1 | ply | 0 |

## chat (8)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `qwen3-8b` | llama.cpp | 0 | text | 0 |
| `gpt-oss-20b` | llama.cpp | 0 | text | 0 |
| `devstral-small-2-24b` | llama.cpp | 0 | text | 0 |
| `webthinker-r1-32b` | llama.cpp | 0 | text | 0 |
| `qwen3-coder-30b` | llama.cpp | 0 | text | 0 |
| `glm-4.7-flash` | llama.cpp | 0 | text | 0 |
| `qwen3-8b-mlx` | mlx | 0 | text | 0 |
| `v3` | mlx | 0 | text | 0 |

## controlled-generation (1)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `sdxl-union-promax` | sd-cli | 1 | image/png | 0 |

## depth-estimation (1)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `Depth-Anything-V2-Small-CoreML` | coreml | 1 | summary (shape, minimum, maximum, mean) | 0 |

## embedding (1)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `Qwen3-Embedding-0.6B` | llama.cpp | 0 | vectors | 0 |

## frame-interpolation (1)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `RIFE-4.25` | mlx-image | 2 | summary (shape, dtype, minimum, maximum) | 0 |

## image-generation (17)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `flux2-klein-mlx` | mflux | 0+ | image/png | 0 |
| `flux2-klein-gguf` | stable-diffusion.cpp | 0+ | image/png | 5 |
| `flux2-klein-pixel-art` | sd-cli | 0+ | image/png | 5 |
| `flux2-klein-9b-lora-impressionist-k9-2` | stable-diffusion.cpp | 0+ | image/png | 63 |
| `flux2-klein-9b-lora-hyperdetailedpencilperklein9b-000002000h1000` | stable-diffusion.cpp | 0+ | image/png | 63 |
| `flux2-klein-9b-lora-flux.2.klein-pixelart-redmond` | stable-diffusion.cpp | 0+ | image/png | 63 |
| `flux2-klein-9b-lora-v3-flux-klein` | stable-diffusion.cpp | 0+ | image/png | 63 |
| `flux2-klein-9b-lora-klein-slider-anime` | stable-diffusion.cpp | 0+ | image/png | 63 |
| `flux2-klein-9b-lora-anything2real-v1-f2k` | stable-diffusion.cpp | 0+ | image/png | 63 |
| `flux2-klein-9b-lora-nnegrat-illus-9b-3200` | stable-diffusion.cpp | 0+ | image/png | 63 |
| `flux2-klein-9b-lora-ck-nc-cyberpunk-9b-epoch-10` | stable-diffusion.cpp | 0+ | image/png | 63 |
| `flux2-klein-9b-lora-ck-shadow-circuit-klein-9b-epoch-20` | stable-diffusion.cpp | 0+ | image/png | 63 |
| `flux2-klein-base-9b-lora-flux2-klein-9b-real-slider-v2` | stable-diffusion.cpp | 0+ | image/png | 35 |
| `flux2-klein-base-9b-lora-klein-9b-realism-slider-v2` | stable-diffusion.cpp | 0+ | image/png | 35 |
| `flux2-klein-base-9b-lora-klein9b-mystic2realism-fixed` | stable-diffusion.cpp | 0+ | image/png | 35 |
| `flux2-klein-base-9b-lora-anime2real-v2` | stable-diffusion.cpp | 0+ | image/png | 35 |
| `sd_xl_base_1.0` | sd-cli | 0–1 | image/png | 1 |

## image-upscale (2)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `Real-ESRGAN-x4plus` | mlx-image | 1 | image/png | 0 |
| `Real-ESRGAN-x4plus-anime-6B` | mlx-image | 1 | image/png | 0 |

## ltx-encoder (1)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `Gemma4-12B-LTX25-Q4` | mlx | 0 | summary (sequence_length, hidden_size, layer_count, encoded_tokens) | 0 |

## material-maps (1)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `tatami-pbr` | sd-cli | 1 | basecolor, roughness, ao, height, normal | 0 |

## multimodal-chat (3)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `MiniCPM-o-4.5-vision` | llama.cpp | 0+ | text | 0 |
| `Qwen4-35B-A3B` | llama.cpp | 0+ | text | 0 |
| `Qwen4-35B-A3B-Heretic` | llama.cpp | 0+ | text | 0 |

## music-generation (1)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `Stable-Audio-3-Medium` | mlx-audio | 0 | summary (shape, sample_rate, duration_seconds) | 0 |

## rerank (1)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `Qwen3-Reranker-0.6B` | llama.cpp | 0 | scores | 0 |

## tts (2)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `Qwen3-TTS-Base-4bit` | mlx-audio | 0 | audio | 0 |
| `Qwen3-TTS-VoiceDesign-4bit` | mlx-audio | 0 | audio | 0 |

## video-generation (1)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `wan22-ti2v-5b` | sd-cli | 0–1 | video/mp4 | 0 |

## vision (2)

| Exact alias | Runtime | Images | Output | Samples |
|---|---|---|---|---:|
| `GLM-OCR-4bit` | mlx-vlm | 1+ | text | 0 |
| `SAM3-MXFP4` | mlx-vlm | 1 | summary (count, mask_shapes) | 0 |
