"""Offline Stable Diffusion component and checkpoint inspection."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

PROFILES = {"sd15": ("sd15", "juggernaut-15"),
            "sdxl": ("sdxl", "juggernaut-xl", "illustrious", "pony")}
FAMILIES = tuple(v for profiles in PROFILES.values() for v in profiles)


def identify(path, *, tensor_names=False, details=False):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing checkpoint")
    with path.open("rb") as f:
        n = int.from_bytes(f.read(8), "little")
        if not 2 <= n <= 4 * 1024 * 1024:
            raise ValueError("invalid checkpoint header")
        data = json.loads(f.read(n))
    if not isinstance(data, dict):
        raise ValueError("invalid checkpoint metadata")
    limit = path.stat().st_size - n - 8
    widths = set()
    for key, item in data.items():
        if key == "__metadata__":
            continue
        offsets = item.get("data_offsets") if isinstance(item, dict) else None
        if not (isinstance(offsets, list) and len(offsets) == 2 and
                all(type(i) is int for i in offsets) and 0 <= offsets[0] <= offsets[1] <= limit):
            raise ValueError("incomplete or invalid tensor payload")
        if key.startswith("model.diffusion_model.") and key.endswith("attn2.to_k.weight"):
            shape = item.get("shape")
            if isinstance(shape, list) and len(shape) == 2 and type(shape[1]) is int:
                widths.add(shape[1])
    names = set(data) - {"__metadata__"}
    if not names or limit <= 0:
        raise ValueError("empty safetensors payload")
    if tensor_names:
        return names
    if not widths:
        if any("lora_" in k.lower() for k in data):
            return "adapter"
        if any(k.startswith(("encoder.", "decoder.")) for k in data):
            return "vae"
        return "unknown"
    if widths == {1280}:
        return "refiner"
    arch = "sdxl" if widths == {2048} else "sd15" if widths == {768} else None
    if not arch:
        raise ValueError("unsupported or conflicting attention dimensions")
    prefixes = ["first_stage_model.", "cond_stage_model."] if arch == "sd15" else [
        "first_stage_model.", "conditioner.embedders.0.", "conditioner.embedders.1."]
    if not all(any(k.startswith(prefix) for k in data) for prefix in prefixes):
        raise ValueError("missing VAE or text encoder in checkpoint")
    conv = data.get("model.diffusion_model.input_blocks.0.0.weight")
    role = "base"
    if conv is not None:
        shape = conv.get("shape")
        if not isinstance(shape, list) or len(shape) != 4 or shape[1] not in (4, 9):
            raise ValueError("unsupported checkpoint input channels")
        if shape[1] == 9:
            role = "inpainting"
    return (arch, role) if details else arch


def defaults(cfg):
    if not getattr(cfg, "sd_architecture", None):
        return None
    if getattr(cfg, "sd_profile", None) == "lightning":
        return dict(steps=6, guidance=2, sampler="dpm++2m")
    return dict(steps=24, guidance=7, sampler="euler")


def adapter_family(hint):
    text = hint.lower()
    xl = any(k in text for k in ("sdxl", "stable-diffusion-xl", "pony", "illustrious"))
    sd = any(k in text for k in ("sd_v1", "sd1.5", "sd15", "stable-diffusion-v1"))
    if xl == sd:
        return ""
    if "juggernaut" in text:
        return "juggernaut-xl" if xl else "juggernaut-15"
    if sd:
        return "sd15"
    if "pony" in text or "illustrious" in text:
        return "pony" if "pony" in text else "illustrious"
    return "" if "v0-9" in text else "sdxl"


def bundle(root):
    from .discovery import _metadata
    index = _metadata(root / "model_index.json")
    name = index.get("_class_name")
    if name not in ("StableDiffusionPipeline", "StableDiffusionXLPipeline"):
        raise ValueError("unsupported component pipeline")
    xl = name == "StableDiffusionXLPipeline"
    for part in ["unet", "vae", "text_encoder"] + (["text_encoder_2"] if xl else []):
        folder = root / part
        if folder.is_symlink():
            raise ValueError("linked component")
        config = _metadata(folder / "config.json")
        if part == "unet" and config.get("cross_attention_dim") != (2048 if xl else 768):
            raise ValueError("UNet architecture mismatch")
        indexes = list(folder.glob("*.safetensors.index.json"))
        if len(indexes) > 1:
            raise ValueError("ambiguous component index")
        if indexes:
            mapping = _metadata(indexes[0]).get("weight_map")
            if not isinstance(mapping, dict) or not mapping:
                raise ValueError("invalid component index")
            if not all(isinstance(v, str) and Path(v).name == v and v.endswith(".safetensors")
                       for v in mapping.values()):
                raise ValueError("invalid shard name")
            files = [folder / v for v in set(mapping.values())]
        else:
            files = list(folder.glob("*.safetensors"))
            if len(files) != 1 or "-of-" in files[0].name:
                raise ValueError(f"missing or ambiguous {part} weights")
        for file in files:
            tensors = identify(file, tensor_names=True)
            if indexes and tensors != {k for k,v in mapping.items() if v == file.name}:
                raise ValueError("component shard index mismatch")
    for part in ["tokenizer"] + (["tokenizer_2"] if xl else []):
        folder = root / part
        if folder.is_symlink() or not any(all((folder / f).is_file() and not (folder / f).is_symlink()
                                               for f in group) for group in (["tokenizer.json"], ["vocab.json", "merges.txt"])):
            raise ValueError(f"missing {part} assets")
    return "sdxl" if xl else "sd15"


def convert(root, converter):
    """Explicit operator-selected local Diffusers conversion script, never from a socket."""
    import sys
    root = Path(root).resolve()
    arch = bundle(root)
    if not converter or not Path(converter).is_file():
        raise ValueError("supply a trusted local Diffusers conversion script for " + arch)
    cache = Path.home() / "Library/Application Support/GPU Pipeline/converted"
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    files = list(root.rglob("*"))
    if any(f.is_symlink() for f in files):
        raise ValueError("linked component")
    if shutil.disk_usage(cache).free < 2 * sum(f.stat().st_size for f in files if f.is_file()):
        raise ValueError("insufficient conversion space")
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        dest = Path(tmp) / "model.safetensors"
        subprocess.run([sys.executable, str(Path(converter).resolve()), "--model_path", str(root),
                        "--checkpoint_path", str(dest), "--use_safetensors"], check=True, cwd=tmp)
        if identify(dest) != arch:
            raise ValueError("unexpected converted architecture")
        output = cache / (root.name + ".safetensors")
        os.link(dest, output)
        return output
