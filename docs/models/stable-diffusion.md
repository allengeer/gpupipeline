# Local SD 1.5 and SDXL

Use a completed, trusted checkpoint with embedded text encoder and VAE. Discovery reads bounded headers recursively and checks tensor payload boundaries. A filename alone cannot identify a Pony, Juggernaut or Illustrious training lineage. Confirm one checkpoint per scan, for example when the only new checkpoint is the official SDXL Base.

```sh
gpu-pipeline discover /Volumes/RAIDS/llms/image-models/checkpoints
gpu-pipeline discover /Volumes/RAIDS/llms/image-models/checkpoints --sd-family sdxl --apply
```

Review the additions before typing yes. The control route is independent. Supported configuration pairs are sd15 with sd15 or juggernaut-15, and sdxl with sdxl, juggernaut-xl, pony or illustrious. Set revision to the checkpoint version. Unconfirmed families support base inference only. Use explicit family verification before saving adapters. For exceptional SDXL combinations the administrator must record a previously validated adapter SHA-256 to checkpoint SHA-256 mapping in verified_sd_pairs and the caller must explicitly enable allow_cross_lineage. Never certify a pairing from its filename.

A supported component layout can be converted with `gpu-pipeline convert-sd FOLDER --converter /absolute/trusted-converter.py`. Supply the architecture-specific local Diffusers conversion script and its Python dependencies. The script must accept --model_path, --checkpoint_path and --use_safetensors. This runs operator-provided Python locally. Inspect the resulting file under the private converted directory and discover it separately. Never run downloaded model repository code as a converter.

Submit a context like the following to the discovered alias.

```json
{"prompt":"A stone garden pavilion beside a pond","negative_prompt":"blur","width":512,"height":512,"steps":24,"guidance":7,"seed":42,"sampler":"euler","loras":[]}
```

For an edit add image_paths with one absolute image path and strength from 0 to 1. For a masked edit add mask_path. Both source and mask must be PNGs matching output dimensions. Use white for the area to regenerate. This is guided diffusion and does not guarantee pixel-identical preservation. Dimensions must be multiples of 16 between 256 and 1024. Samplers include euler, euler_a, heun, dpm2 and dpm++2m. Steps range from 1 to 100. CFG guidance ranges from 0 to 30. Each enabled LoRA uses its catalog ID and strength. The output includes path, dimensions, applied layers and recipe. Check the returned result before using it.
