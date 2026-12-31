# Wan 2.2 TI2V 5B

Use `gpu-pipeline discover /Volumes/RAIDS/llms/Wan-Video --apply` after reviewing a scan without --apply. Select the full bundle root. This route expects diffusion_models/Wan2.2-TI2V-5B*.gguf, text_encoders/umt5-xxl-encoder-Q4_K_M.gguf and split_files/vae/wan2.2_vae.safetensors. Install ffmpeg with ffprobe and libx264. The service uses its own Metal sd-cli worker. Animate 14B needs separate motion conditioning and stays out of this picker.

Send a single socket request. Omit image_paths for text-to-video or supply one local first frame.

```json
{"op":"submit","model":"wan22-ti2v-5b","context":{"prompt":"A quiet lake with small ripples","width":640,"height":384,"frames":17,"fps":16,"steps":20,"guidance":5,"seed":42}}
```

Width and height are multiples of 32 from 256 to 1280. Frame count is 5 to 81 in increments of four. The total pixel-frame budget is 832 × 480 × 81. FPS is 1 to 30. Steps are 1 to 60, guidance 1 to 15. Optional negative_prompt is a string. The worker decodes the resulting silent MP4 to count frames, then publishes a path, MIME type, dimensions, frame count, FPS, duration and recipe. A failed encoder or invalid clip is an error. Cancel with the original request ID.
