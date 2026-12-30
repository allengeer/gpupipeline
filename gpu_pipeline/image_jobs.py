"""One-shot Metal jobs. Each invocation owns its model and output directory."""
import os
import subprocess
import uuid
from pathlib import Path

HOME = Path.home() / "Library/Application Support/GPU Pipeline"
MAPS = ("basecolor", "roughness", "ao", "height", "normal")


def executable():
    binary = Path(os.environ.get("SD_SERVER", HOME / "runtimes/stable-diffusion.cpp/sd-server")).with_name("sd-cli")
    if not os.access(binary, os.X_OK):
        raise FileNotFoundError(binary)
    return str(binary)


def _execute(cmd, *, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=1800, stdin=subprocess.DEVNULL)


def run(cfg, context, *, runner=_execute):
    if not isinstance(context, dict):
        raise ValueError("Expected an image job object")
    if cfg.task == "image-generation":
        return styled(cfg, context, runner=runner)
    source = context.get("image")
    if isinstance(source, dict):
        source = source.get("path")
    if not isinstance(source, str) or not Path(source).expanduser().is_file():
        raise ValueError("image must be a readable local file")
    source = Path(source).expanduser().resolve()
    model = Path(cfg.path).expanduser().resolve()
    job = HOME / "generated-images" / uuid.uuid4().hex
    out = job / "output"
    cmd = [executable(), "--mmap", "--max-vram", "6"]
    if cfg.task == "material-maps":
        if model.name != "qwen_image_edit_2509_int8_convrot.safetensors":
            raise ValueError("Tatami requires the configured Qwen Image Edit 2509 INT8 checkpoint")
        cmd += ["--lora-apply-mode", "forward", "-M", "dgl", "--script", str(Path(__file__).with_name("tatami.dgl"))]
    elif cfg.task == "controlled-generation":
        kind = context.get("control_type")
        if kind not in ("openpose", "depth", "scribble", "canny", "normal", "segment", "tile"):
            raise ValueError("Supply a supported control_type and a prepared control image")
        prompt = context.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt is required")
        strength = float(context.get("strength", 0.9))
        steps = int(context.get("steps", 20))
        if not 0 <= strength <= 1 or not 1 <= steps <= 50:
            raise ValueError("Expected strength 0–1 and steps 1–50")
        if not cfg.control_path or not Path(cfg.control_path).is_file():
            raise ValueError("Missing SDXL Union control weights")
        cmd += ["-m", str(model), "--control-net", cfg.control_path, "--control-image", str(source),
                "--control-type", kind, "--control-strength", str(strength), "-p", prompt,
                "--steps", str(steps), "-W", "512", "-H", "512", "-o", str(out / "result.png")]
    else:
        raise ValueError("Unknown sd-cli task")
    out.mkdir(parents=True)
    if cfg.task == "material-maps":
        (job / "models").symlink_to(model.parent.parent)
        (job / "input").mkdir()
        (job / "input/texture.png").symlink_to(source)
    try:
        completed = runner(cmd, cwd=job)
    finally:
        (job / "models").unlink(missing_ok=True)
        (job / "input/texture.png").unlink(missing_ok=True)
    if completed.returncode:
        raise RuntimeError((completed.stdout + completed.stderr)[-1000:].decode(errors="replace"))
    def artifact(pattern):
        files = list(out.glob(pattern))
        if len(files) != 1 or not files[0].stat().st_size:
            raise RuntimeError(f"Missing or ambiguous output {pattern}")
        return str(files[0])
    if cfg.task == "material-maps":
        maps = {key: artifact(f"comfy-tatami-{key}*.png") for key in MAPS}
        return {"type": "material-maps", "maps": maps, "height_npy": artifact("*.npy")}
    return {"type": "image", "path": artifact("result.png"), "mime_type": "image/png",
            "width": 512, "height": 512, "control_type": kind}


def styled(cfg, context, *, runner=_execute):
    prompt = context.get("prompt", context.get("text"))
    if not isinstance(prompt, str) or not prompt.strip() or "<lora:" in prompt.lower():
        raise ValueError("Supply a plain prompt without LoRA tags")
    if any(context.get(k) for k in ("images", "image_paths", "image")):
        raise ValueError("Use flux2-klein-gguf for reference edits")
    w, h = (int(context.get(k, 512)) for k in ("width", "height"))
    if any(n % 16 or not 256 <= n <= 1024 for n in (w, h)):
        raise ValueError("Expected multiples of 16 from 256 to 1024")
    lora = Path(cfg.lora_path or "").expanduser()
    if not lora.is_file() or lora.name.startswith("comfy_tatami_"):
        raise ValueError("Expected a compatible Klein LoRA")
    job = HOME / "generated-images" / uuid.uuid4().hex
    job.mkdir(parents=True)
    path = job / "result.png"
    cmd = [executable(), "--diffusion-model", cfg.path, "--vae", cfg.sdcpp_vae_path,
           "--llm", cfg.sdcpp_llm_path, "--lora-model-dir", str(lora.parent),
           "--lora-apply-mode", "forward", "-p", f"{prompt} <lora:{lora.stem}:{cfg.lora_scale}>",
           "--steps", "4", "--cfg-scale", "1", "-W", str(w), "-H", str(h), "-o", str(path)]
    result = runner(cmd, cwd=job)
    if result.returncode or not path.is_file() or b"LoRA tensors have been applied" not in result.stdout + result.stderr:
        raise RuntimeError("Klein LoRA application or image generation failed")
    return {"type": "image", "path": str(path), "mime_type": "image/png",
            "width": w, "height": h, "reference_count": 0}
