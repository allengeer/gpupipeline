# 0.8.0 Wan and masks
Status: accepted by user for Wan and mask extension
Use the SD checkpoint plan files plus gpu_pipeline/wan.py, tests/test_wan.py, World Studio video controls and WAN-PIPELINE.md. Run Wan 2.2 TI2V 5B with local GGUF UMT5 and Wan 2.2 VAE via the shared one-shot sd-cli scheduler. Support prompt and optional first frame, bounded dimensions and frame counts, cancellation and validated video artifacts. Exclude Animate 14B from generation until a compatible motion workflow exists. Support SD masked editing with initial image and same-size mask. Keep unrelated routes unchanged. Add read-only component diagnostics.
## Proof
Fixture validation, cancellation, Python and Swift CI, local two-mode video renders and masked SD test. Inspect frames and timing. Verify signed upgrade and rollback before publishing. Preserve user configuration. Do not expose failed profiles as verified.
