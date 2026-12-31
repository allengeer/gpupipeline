"""Describe routes without loading models. Evidence lasts for one daemon session."""
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

from .inputs import constraints
from .image_jobs import MAPS, HOME

_IMAGES = {"image-generation", "image-upscale", "controlled-generation"}
_SUMMARIES = {
    "depth-estimation": ("shape", "minimum", "maximum", "mean"),
    "frame-interpolation": ("shape", "dtype", "minimum", "maximum"),
    "ltx-encoder": ("sequence_length", "hidden_size", "layer_count", "encoded_tokens"),
    "music-generation": ("shape", "sample_rate", "duration_seconds"),
}


def descriptor(cfg):
    task = getattr(cfg, "task", "chat")
    if task == "video-generation":
        return dict(kind="file", field="path", mime_type="video/mp4",
                    fields=["width", "height", "frames", "fps", "duration_seconds"])
    if task in _IMAGES:
        return dict(kind="file", field="path", mime_type="image/png", fields=["width", "height"])
    if task == "material-maps":
        return dict(kind="files", field="maps", keys=list(MAPS), fields=["height_npy"])
    if task == "3d-reconstruction":
        return dict(kind="file", field="path", format="ply")
    if task == "tts":
        return dict(kind="file", field="path", fields=["bytes"], format="audio")
    if task in _SUMMARIES:
        return dict(kind="summary", fields=list(_SUMMARIES[task]))
    if task == "vision" and "sam3" in Path(cfg.path).name.lower():
        return dict(kind="summary", fields=["count", "mask_shapes"])
    if task in ("embedding", "rerank"):
        return dict(kind="structured", format="vectors" if task == "embedding" else "scores")
    if task in ("chat", "multimodal-chat", "vision", "video"):
        return dict(kind="text")
    return dict(kind="unknown")


def modalities(cfg):
    rules = constraints(cfg)
    values = list(getattr(cfg, "modalities", ("text",)))
    if not rules["accepts_prompt"]:
        values = [v for v in values if v != "text"]
    if rules["accepts_reference_images"] and not {"image", "image-input"}.intersection(values):
        values.append("image-input")
    task = getattr(cfg, "task", "chat")
    if task in _IMAGES | {"material-maps"}:
        values.append("image-output")
    elif task == "video-generation":
        values.append("video-output")
    elif task == "tts":
        values.append("audio-output")
    elif task == "3d-reconstruction":
        values.append("3d-output")
    return list(dict.fromkeys(values))


def _runtime(cfg):
    search = f"{Path(sys.executable).parent}:/opt/homebrew/bin:/usr/local/bin:" + os.getenv("PATH", "")
    if cfg.runtime == "llama.cpp":
        return os.getenv("LLAMA_SERVER") or shutil.which("llama-server", path=search)
    if cfg.runtime in ("stable-diffusion.cpp", "sd-cli"):
        server = Path(os.getenv("SD_SERVER", HOME / "runtimes/stable-diffusion.cpp/sd-server"))
        if cfg.runtime == "sd-cli" or cfg.lora_path:
            return server.with_name("sd-cli")
        if "SD_SERVER" not in os.environ and not server.is_file():
            return "/Volumes/RAIDS/llms/.runtimes/stable-diffusion.cpp/build-metal/bin/sd-server"
        return server
    if cfg.runtime == "mlx" and cfg.task != "ltx-encoder":
        server = os.getenv("MLX_LM_SERVER") or shutil.which("mlx_lm.server", path=search)
        if server:
            return server
    env = {"mlx-vlm": "MLX_VLM_PYTHON", "mlx-image": "MLX_IMAGE_PYTHON",
           "mlx-audio": "MLX_AUDIO_PYTHON", "coreml": "COREML_PYTHON",
           "mflux": "MFLUX_PYTHON", "mlx": "MLX_LTX_ENCODER_PYTHON" if cfg.task == "ltx-encoder"
           else "MLX_LM_PYTHON"}.get(cfg.runtime)
    if env:
        fallback = sys.executable if cfg.runtime in ("coreml", "mflux") else os.getenv("MLX_LTX_ENCODER_PYTHON", sys.executable)
        return os.getenv(env, fallback)
    return None


def snapshot(cfg):
    try:
        return _snapshot(cfg)
    except (OSError, ValueError):
        return None, "unreadable_component"


def _snapshot(cfg):
    """Return file identities and a blocking reason. Never read weight contents."""
    required = {"weights": cfg.path, "runtime": _runtime(cfg)}
    for key in ("mmproj_path", "lora_path", "control_path", "sdcpp_llm_path", "sdcpp_vae_path"):
        if getattr(cfg, key, None):
            required[key] = getattr(cfg, key)
    if not cfg.sd_architecture and cfg.task == "image-generation" and cfg.runtime in ("sd-cli", "stable-diffusion.cpp"):
        required.update(sdcpp_vae_path=cfg.sdcpp_vae_path, sdcpp_llm_path=cfg.sdcpp_llm_path)
    if cfg.task == "video-generation":
        from .wan import tool
        required.update(umt5=cfg.sdcpp_llm_path, wan_vae=cfg.sdcpp_vae_path,
                        ffmpeg=tool("ffmpeg"), ffprobe=tool("ffprobe"))
    if cfg.task == "controlled-generation":
        required["control_path"] = cfg.control_path
    if cfg.task == "material-maps":
        script = Path(__file__).with_name("tatami.dgl")
        for name in re.findall(r'"models/([^"]+)"', script.read_text()):
            required[name] = Path(cfg.path).parent.parent / name
    identity = [repr(cfg)]
    for label, value in required.items():
        if not value:
            return None, "missing_" + label
        path = Path(value).expanduser()
        if label == "runtime" and not os.access(path, os.X_OK):
            return None, "missing_runtime"
        files = sorted(path.rglob("*")) if label == "weights" and path.is_dir() else [path]
        if not files:
            return None, "missing_" + label
        for file in files:
            try:
                stat = file.stat()
            except OSError:
                return None, "missing_" + label
            if not os.access(file, os.R_OK) or (file == path and not file.is_file()):
                return None, "unreadable_" + label
            identity.append((str(file), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    return hash(tuple(identity)), None


def _file(value, prefix):
    if not isinstance(value, str) or not Path(value).is_file():
        return False
    with open(value, "rb") as stream:
        return stream.read(len(prefix)) == prefix


def _png(path, expected=None):
    if not _file(path, b"\x89PNG\r\n\x1a\n"):
        return False
    with open(path, "rb") as stream:
        header = stream.read(24)
        if len(header) != 24 or header[12:16] != b"IHDR":
            return False
        dimensions = tuple(int.from_bytes(header[i:i+4], "big") for i in (16, 20))
        if not all(dimensions) or (expected and expected != dimensions):
            return False
        stream.seek(-12, 2)
        if stream.read() != b"\0\0\0\0IEND\xaeB\x60\x82":
            return False
    # Force a pixel decode with the system image tool, without changing the source.
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "probe.png"
        proc = subprocess.run(["/usr/bin/sips", "-Z", "32", "-s", "format", "png",
                               str(Path(path).absolute()), "--out", str(target)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        return proc.returncode == 0 and target.is_file() and target.stat().st_size > 32


def validated(cfg, output):
    desc = descriptor(cfg)
    kind = desc["kind"]
    if kind == "text":
        return isinstance(output, str) and bool(output.strip())
    if kind == "structured":
        if not isinstance(output, list) or not output:
            return False
        if cfg.task == "rerank":
            return all(isinstance(item, dict) and "index" in item and "relevance_score" in item for item in output)
        vectors = output if isinstance(output[0], list) else [output]
        return all(isinstance(row, list) and row and all(type(x) in (float, int) and math.isfinite(x)
                                                         for x in row) for row in vectors)
    if not isinstance(output, dict) or any(output.get(k) is None for k in desc.get("fields", [])):
        return False
    if kind == "summary":
        return True
    if kind == "files":
        return all(_png(output["maps"][k]) for k in MAPS) and _file(output["height_npy"], b"\x93NUMPY")
    if kind != "file":
        return False
    path = output.get("path")
    if cfg.task == "video-generation":
        if not _file(path, b""):
            return False
        with open(path, "rb") as stream:
            return stream.read(8)[4:] == b"ftyp" and output["frames"] > 0
    if cfg.task == "tts":
        if not _file(path, b"RIFF"):
            return False
        with wave.open(path) as audio:
            return audio.getnframes() > 0 and bool(audio.readframes(1))
    if cfg.task == "3d-reconstruction":
        return _file(path, b"ply\n") and output.get("gaussian_count", 0) > 0
    return _png(path, (output["width"], output["height"]))


class Evidence:
    def __init__(self):
        self.records = {}

    def describe(self, cfg):
        identity, reason = snapshot(cfg)
        record = self.records.get(cfg.name)
        if reason:
            return dict(state="blocked", reason=reason)
        if record and record[0] == identity:
            return dict(state="verified", checked_at=record[1], scope="configured_route")
        return dict(state="unverified", reason="configuration_changed" if record else "no_matching_run")

    def observe(self, cfg, before, output):
        try:
            self._observe(cfg, before, output)
        except (KeyError, TypeError, ValueError, OSError, EOFError, wave.Error, OverflowError, subprocess.TimeoutExpired):
            # Tracking must never turn a completed inference into an error.
            return

    def _observe(self, cfg, before, output):
        if before is None or not validated(cfg, output):
            return
        if cfg.lora_path:
            from .loras import digest
            ids = [layer["id"] for layer in output.get("applied", [])]
            if ids != [digest(Path(cfg.lora_path).expanduser())]:
                return
        elif isinstance(output, dict) and output.get("applied"):
            return
        if snapshot(cfg)[0] == before:
            self.records[cfg.name] = before, time.time()
