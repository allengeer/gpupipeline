"""Wan 2.2 TI2V 5B, owned by the same cancellable sd-cli worker as images."""
import json
import shutil
import tempfile
from pathlib import Path

from .image_jobs import HOME, executable
from .loras import number


def tool(name):
    return shutil.which(name) or shutil.which(name, path="/opt/homebrew/bin:/usr/local/bin")


def settings(context):
    allowed = {"prompt", "text", "negative_prompt", "image_paths", "width", "height",
               "frames", "fps", "steps", "guidance", "seed"}
    if set(context) - allowed:
        raise ValueError("Unsupported Wan parameter")
    values = {}
    for key, default, low, high, stride in (
        ("width", 640, 256, 1280, 32), ("height", 384, 256, 1280, 32),
        ("frames", 17, 5, 81, 4), ("fps", 16, 1, 30, 1), ("steps", 20, 1, 60, 1),
        ("seed", 42, 0, 2147483647, 1)):
        value = context.get(key, default)
        if type(value) is not int or not low <= value <= high or (value-low) % stride:
            raise ValueError(f"{key} must be {low}–{high} in increments of {stride}")
        values[key] = value
    if values["width"] * values["height"] * values["frames"] > 832*480*81:
        raise ValueError("Reduce Wan resolution or frame count")
    values["guidance"] = number(context.get("guidance", 5), 1, 15, "guidance")
    for k in ("prompt", "negative_prompt"):
        v = context.get(k, context.get("text") if k == "prompt" else "")
        if not isinstance(v, str) or (k == "prompt" and not v.strip()) or "<lora:" in v.lower():
            raise ValueError(f"Invalid {k}")
        values[k] = v
    return values


def render(cfg, context, runner):
    from .inputs import resolve_inputs
    context = resolve_inputs(cfg, context)
    v = settings(context)
    refs = context.get("image_paths", [])
    for path in (cfg.path, cfg.sdcpp_vae_path, cfg.sdcpp_llm_path):
        if not path or not Path(path).expanduser().is_file():
            raise ValueError("Wan TI2V needs diffusion weights, UMT5 and the Wan 2.2 VAE")
    if not tool("ffmpeg") or not tool("ffprobe"):
        raise ValueError("Install ffmpeg including ffprobe")
    root = HOME / "generated-videos"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp)
        raw, clip = folder / "render.avi", folder / "clip.mp4"
        cmd = [executable(), "-M", "vid_gen", "--diffusion-model", str(Path(cfg.path).expanduser()),
               "--vae", str(Path(cfg.sdcpp_vae_path).expanduser()), "--t5xxl", str(Path(cfg.sdcpp_llm_path).expanduser()),
               "-p", v["prompt"], "-n", v["negative_prompt"], "--sampling-method", "euler",
               "--vae-tiling", "--offload-to-cpu", "--max-vram", "10", "--disable-image-metadata",
               "-o", str(raw)]
        for flag, key in [("-W","width"),("-H","height"),("--steps","steps"),("--seed","seed"),
                          ("--fps","fps"),("--video-frames","frames"),("--cfg-scale","guidance")]:
            cmd.extend([flag, str(v[key])])
        if refs:
            cmd.extend(["-i", refs[0]])
        if runner(cmd, cwd=folder).returncode or not raw.is_file():
            raise RuntimeError("Wan TI2V failed to render. Check weights, encoder, VAE and memory.")
        if runner([tool("ffmpeg"), "-v", "error", "-xerror", "-i", str(raw), "-an", "-c:v", "libx264",
                   "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(clip)], cwd=folder).returncode:
            raise RuntimeError("Wan MP4 encoding failed")
        probe = runner([tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-count_frames",
                        "-show_entries", "stream=width,height,nb_read_frames,avg_frame_rate", "-of", "json",
                        str(clip)], cwd=folder)
        if probe.returncode:
            raise RuntimeError("Wan video verification failed")
        from fractions import Fraction
        stream = json.loads(probe.stdout)["streams"][0]
        if (stream["width"], stream["height"], int(stream["nb_read_frames"]), Fraction(stream["avg_frame_rate"])) != (
                v["width"], v["height"], v["frames"], v["fps"]):
            raise RuntimeError("Wan output differs from requested dimensions, frames or FPS")
        path = root / (folder.name + ".mp4")
        clip.replace(path)
        return dict(type="video", path=str(path), mime_type="video/mp4", width=v["width"],
                    height=v["height"], frames=v["frames"], fps=v["fps"], duration_seconds=v["frames"]/v["fps"],
                    reference_count=len(refs), recipe=dict(v, image_paths=refs))
