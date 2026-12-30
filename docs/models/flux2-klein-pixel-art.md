# flux2-klein-pixel-art

## Model

FLUX.2 Klein distilled 4B GGUF with the [Limbicnation pixel-art LoRA](https://huggingface.co/Limbicnation/pixel-art-lora) at scale 1.0. Task `image-generation`.

## Platform and framework

stable-diffusion.cpp on Metal. This alias loads one style adapter into its own model process. The original MLX alias remains available for ordinary generation.

## Inputs

Supply a nonempty `prompt` or `text` in a context object. Dimensions default to 512 × 512 and must be multiples of 16 from 256 to 1024. Sampling uses four steps and CFG 1.0. References and per-request LoRA changes are unsupported.

## Prompting format

Start with the trigger phrase, describe a single subject and silhouette, then choose a simple background.

```json
{"prompt":"pixel art sprite, a tiny blue lighthouse with a golden roof, plain cream background"}
```

## Outputs

Read the PNG from `output.path`. The response also includes type, MIME type, dimensions, and a zero reference count. Transparency and fixed palette size are not guaranteed.

## Notes

This adapter provides a visual style. It does not preserve a specific character identity across scenes. Keep the downloaded license and model card alongside the weights.

To add a different compatible adapter, duplicate this alias with a new name, set `lora_path` to its local safetensors file and adjust `lora_scale`. The worker supplies the LoRA tag internally.
