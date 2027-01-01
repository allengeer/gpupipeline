"""Offline catalog discovery. Inspect metadata and file sizes, never tensors."""

from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import re
import stat
import struct
import tempfile
from typing import Any

from .runtimes import RuntimeModel

_METADATA_LIMIT = 4 * 1024 * 1024
_CORE = {".mlpackage", ".mlmodel", ".mlmodelc"}


def _metadata(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing regular {path.name}")
    with path.open("rb") as file:
        raw = file.read(_METADATA_LIMIT + 1)
    if len(raw) > _METADATA_LIMIT:
        raise ValueError(f"{path.name} metadata too large")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError(f"invalid {path.name}")
    return value


def _gguf(path: Path) -> str:
    """Read leading scalar GGUF metadata, stopping before tokenizer arrays."""
    values = {}
    with path.open("rb") as file:
        def read(n: int) -> bytes:
            if file.tell() + n > _METADATA_LIMIT:
                raise ValueError("oversized GGUF metadata")
            data = file.read(n)
            if len(data) != n:
                raise ValueError("truncated GGUF metadata")
            return data

        def string() -> str:
            return read(int.from_bytes(read(8), "little")).decode()

        magic, version, tensors, fields = struct.unpack("<4sIQQ", read(24))
        if magic != b"GGUF" or version not in (2, 3) or not tensors:
            raise ValueError("invalid or unsupported GGUF header")
        for _ in range(min(fields, 256)):
            key = string()
            kind = int.from_bytes(read(4), "little")
            if kind == 8:
                values[key] = string().lower()
            elif kind == 9 or kind > 12:
                break
            else:
                read((1, 1, 2, 2, 4, 4, 4, 1, 0, 0, 8, 8, 8)[kind])

    arch = values.get("general.architecture")
    identity = f"{path.stem} {values.get('general.name', '')}".lower()
    if values.get("general.type", "model") != "model" or arch in {"clip", "t5encoder", "whisper"}:
        raise ValueError("component or adapter requires a compatible base model")
    if re.search(r"mmproj|projector|adapter|lora|encoder|diffusion|vae|flux|tts|vocoder|token2wav|\d+-of-\d+", identity):
        raise ValueError("component or split model requires manual configuration")
    if not arch:
        raise ValueError("uncertain GGUF architecture")
    if "rerank" in identity:
        return "rerank"
    if "embed" in identity:
        return "embedding"
    if arch not in {"llama", "mistral", "qwen2", "qwen3", "qwen3moe", "gemma", "gemma2", "gemma3",
                    "phi3", "mixtral", "deepseek2", "gptoss", "gpt-oss", "granite", "starcoder2"}:
        raise ValueError(f"uncertain task for {arch}")
    return "chat"


def _mlx(path: Path, files: dict[str, int]) -> tuple[str, str, list[str]]:
    config = _metadata(path / "config.json")
    if "adapter_config.json" in files or "adapter_type" in config:
        raise ValueError("adapter requires a compatible base model")
    if not any(name.endswith(".safetensors") and size for name, size in files.items()):
        raise ValueError("missing model weights")
    if "model.safetensors.index.json" in files:
        index = _metadata(path / "model.safetensors.index.json")
        shards = index.get("weight_map")
        if not isinstance(shards, dict) or not shards or any(
            not isinstance(name, str) or not files.get(name) for name in shards.values()
        ):
            raise ValueError("missing or invalid weight shards")
    elif any(re.search(r"\d+-of-\d+\.safetensors$", name) for name in files):
        raise ValueError("split weights need a model.safetensors.index.json")
    if not (files.get("tokenizer.json") or files.get("tokenizer.model")):
        raise ValueError("missing tokenizer.json or tokenizer.model")
    if not config.get("model_type"):
        raise ValueError("missing model_type")
    architectures = config.get("architectures", [])
    if config["model_type"] == "gemma4_unified" and "ltx" in path.name.lower():
        return "mlx", "ltx-encoder", ["text"]
    if "vision_config" in config:
        if not files.get("preprocessor_config.json") and not files.get("processor_config.json"):
            raise ValueError("missing vision processor configuration")
        return "mlx-vlm", "vision", ["text", "image"]
    if not isinstance(architectures, list) or not any(
        str(a).endswith("ForCausalLM") for a in architectures
    ):
        raise ValueError("uncertain MLX task or architecture")
    return "mlx", "chat", ["text"]


def _coreml(path: Path, files: dict[str, int]) -> str:
    if path.suffix.lower() == ".mlmodelc":
        raise ValueError("compiled Core ML bundle requires manual runtime selection")
    if path.suffix.lower() == ".mlpackage":
        manifest = _metadata(path / "Manifest.json")
        entries = manifest.get("itemInfoEntries")
        root = manifest.get("rootModelIdentifier")
        if not isinstance(entries, dict) or not isinstance(root, str) or root not in entries:
            raise ValueError("missing Core ML root model")
        for item in entries.values():
            relative = item.get("path") if isinstance(item, dict) else None
            if not isinstance(relative, str) or not any(
                size and (name == f"Data/{relative}" or name.startswith(f"Data/{relative}/"))
                for name, size in files.items()
            ):
                raise ValueError(f"missing Core ML component {relative}")
    if path.name == "sharp.mlpackage":
        return "3d-reconstruction"
    if "depth" in path.stem.lower():
        return "depth-estimation"
    raise ValueError("uncertain Core ML task, verify image input and output")


def _gguf_magic(path):
    with path.open("rb") as handle:
        return handle.read(4) == b"GGUF"


def _scan(roots: list[Path], models: list[dict]) -> tuple[list[dict], dict]:
    """Return preview rows and file identities used to detect stale previews."""
    rows: dict[Path, dict[str, Any]] = {}
    identities = {}
    scanned = set()

    def problem(path: Path, message: str) -> None:
        rows[path] = dict(path=str(path), status="review", reason=message)

    def inspect(path: Path, files: list[Path], runtime: str) -> None:
        alias = re.sub(r"[^\w.-]+", "-", path.stem if runtime != "mlx" else path.name).strip(".-")
        row = rows[path] = dict(name=alias, path=str(path), runtime=runtime, task="unknown")
        try:
            sizes = {}
            for file in files:
                info = file.lstat()
                if not stat.S_ISREG(info.st_mode) or not os.access(file, os.R_OK):
                    raise ValueError(f"unreadable or non-regular file {file}")
                identities[file] = info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns
                sizes[str(file if runtime == "wan" else file.relative_to(path))] = info.st_size
            total = sum(sizes.values())
            row["memory_bytes"] = (total * 5 + 3) // 4
            if not total or not alias:
                raise ValueError("empty model or alias")
            if runtime == "wan":
                if not all(sizes.values()) or not all(_gguf_magic(f) for f in files[:2]):
                    raise ValueError("Incomplete Wan model or UMT5")
                row.update(name="wan22-ti2v-5b", runtime="sd-cli", task="video-generation",
                           sdcpp_llm_path=str(files[1]), sdcpp_vae_path=str(files[2]),
                           memory_bytes=20 << 30, max_reference_images=1,
                           modalities=["text","image-input","video-output"])
            elif runtime == "sd-cli":
                from .sd_checkpoints import identify, PROFILES
                info = identify(path, details=True)
                if not isinstance(info, tuple):
                    raise ValueError(f"{info} is not a standalone SD checkpoint")
                arch, role = info
                if arch not in PROFILES:
                    raise ValueError(f"{arch} is not a standalone SD checkpoint")
                row.update(task="image-generation", sd_architecture=arch, sd_family=None, sd_role=role,
                           modalities=["text", "image-input", "image-output"], max_reference_images=1,
                           memory_bytes=max(8 if arch == "sd15" else 16, (total * 2) >> 30) << 30)
            elif runtime == "llama.cpp":
                row["task"] = _gguf(path)
            elif runtime == "coreml":
                row.update(task=_coreml(path, sizes), modalities=["image"])
            else:
                runtime, task, modalities = _mlx(path, sizes)
                row.update(runtime=runtime, task=task, modalities=modalities)
            row["status"] = "add"
        except (OSError, ValueError, RecursionError) as exc:
            row.update(status="review", reason=str(exc))

    def onerror(exc: OSError) -> None:
        problem(Path(exc.filename or "."), str(exc))

    for root in roots:
        root = root.expanduser().absolute()
        if (not root.is_symlink() and root.is_file() and root.suffix.lower() == ".safetensors"
                and not any(part in (".hotmodel-partials", ".cache") or part.endswith(".incomplete")
                            for part in root.resolve().parts)):
            path = root.resolve()
            inspect(path, [path], "sd-cli")
            continue
        if root.is_symlink() or not root.is_dir():
            problem(root, "choose a readable folder, not a symlink")
            continue
        root = root.resolve()
        scanned.add(root)
        for base, dirs, names in os.walk(root, onerror=onerror):
            folder = Path(base)
            dirs[:] = sorted(d for d in dirs if not (folder / d).is_symlink()
                             and d not in (".hotmodel-partials", ".cache") and not d.endswith(".incomplete"))
            if folder.suffix.lower() in _CORE:
                dirs.clear()
                bundle = []
                for sub, _, components in os.walk(folder, onerror=onerror):
                    bundle.extend(Path(sub) / name for name in components)
                inspect(folder, bundle, "coreml")
                continue
            files = [folder / name for name in sorted(names) if not (folder / name).is_symlink()]
            if "model_index.json" in names:
                from .sd_checkpoints import bundle
                try:
                    arch = bundle(folder)
                    problem(folder, f"Complete {arch} Diffusers components. Use convert-sd with a local converter.")
                except (ValueError, OSError, RecursionError) as exc:
                    problem(folder, str(exc))
                dirs[:] = [d for d in dirs if d not in {"unet", "vae", "text_encoder", "text_encoder_2",
                                                          "tokenizer", "tokenizer_2", "scheduler"}]
            single = "config.json" not in names and "model.safetensors.index.json" not in names
            for file in files:
                if single and file.suffix.lower() == ".safetensors":
                    inspect(file, [file], "sd-cli")
                elif file.name.lower().startswith("wan2.2-ti2v-5b") and file.suffix.lower() == ".gguf":
                    base = file.parent.parent
                    encoder = base / "text_encoders/umt5-xxl-encoder-Q4_K_M.gguf"
                    vae = base / "split_files/vae/wan2.2_vae.safetensors"
                    if not base.is_relative_to(root):
                        problem(file, "Select the Wan bundle root including encoder and VAE")
                    elif any(p.is_symlink() for p in [encoder.parent, vae.parent, vae.parent.parent]):
                        problem(file, "Linked Wan component folder")
                    else:
                        inspect(file, [file, encoder, vae], "wan")
                elif file.suffix.lower() == ".gguf" and file.name.lower().startswith(("wan2.2-", "umt5-")):
                    problem(file, "Specialized video component or unsupported motion workflow")
                elif file.suffix.lower() == ".gguf":
                    inspect(file, [file], "llama.cpp")
                elif file.suffix.lower() == ".mlmodel":
                    inspect(file, [file], "coreml")
            has_weights = any(p.suffix == ".safetensors" or p.name == "model.safetensors.index.json" for p in files)
            if (has_weights and not single) or ("config.json" in names and "tokenizer.json" in names):
                inspect(folder, [p for p in files if p.suffix in {".safetensors", ".json", ".model"}
                                 and p.is_file()], "mlx")

    known = {Path(m["path"]).expanduser().resolve(): m["name"] for m in models if m.get("task") != "controlled-generation"}
    absent = [p for p in known if not p.exists()]
    missing = {p.name.casefold(): p for p in absent}
    for path in absent:
        if any(path.is_relative_to(root) for root in scanned):
            problem(path, "catalog path missing or moved, existing entry retained")
            rows[path]["name"] = known[path]
    aliases = {m["name"].casefold() for m in models}
    counts = Counter(row["name"].casefold() for p, row in rows.items()
                     if row["status"] == "add" and p not in known)
    for path, row in rows.items():
        if path in known and row["status"] == "add":
            row.update(status="existing", name=known[path])
        elif path not in known and path.name.casefold() in missing:
            row.update(status="review", reason=f"possible move from {missing[path.name.casefold()]}")
        elif row["status"] == "add":
            alias = row["name"].casefold()
            if alias in aliases or counts[alias] > 1:
                row.update(status="review", reason="alias conflict")
    return [rows[p] for p in sorted(rows)], identities


def _private_file(config: Path, data: bytes, label: str) -> Path:
    with tempfile.NamedTemporaryFile(dir=config.parent, prefix=config.name + label, delete=False) as f:
        path = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except OSError:
            path.unlink()
            raise
    return path


def discover_cli(config: Path, roots: list[Path], apply: bool, sd_family=None, sd_profile=None) -> None:
    if not roots:
        raise ValueError("select at least one folder")
    config = config.expanduser()
    if config.is_symlink():
        raise ValueError("use the real catalog path")
    original = config.read_bytes() if config.exists() else None
    catalog = json.loads(original) if original is not None else {}
    if not isinstance(catalog, dict) or not isinstance(catalog.setdefault("models", []), list):
        raise ValueError("expected a catalog with a models array")
    models = catalog["models"]
    for model in models:
        if not isinstance(model, dict) or not all(isinstance(model.get(k), str) for k in ("name", "path")):
            raise ValueError("invalid catalog entry")
    preview = _scan(roots, models)
    print(json.dumps(preview[0], indent=2))
    additions = [{k: v for k, v in row.items() if k != "status"}
                 for row in preview[0] if row["status"] == "add"]
    if not apply or not additions:
        return
    if sd_family or sd_profile:
        targets = [entry for entry in additions if entry.get("sd_architecture")]
        if len(targets) != 1:
            raise ValueError("Confirm one SD checkpoint at a time")
        targets[0]["sd_family"] = sd_family
        targets[0]["sd_profile"] = sd_profile
        print(f"Confirming {sd_family} profile={sd_profile} for {targets[0]['name']}")
    for entry in additions:
        RuntimeModel(**entry)
    if input(f"Add {len(additions)} model(s) to {config}? Type yes to confirm: ").strip() != "yes":
        return
    if _scan(roots, models) != preview:
        raise ValueError("model files changed after preview, rescan")
    save_additions(config, original, catalog, additions)
    print(f"Saved {config}. Restart GPU Pipeline to reload the model catalog.")


def save_additions(config, original, catalog, additions):
    config.parent.mkdir(parents=True, exist_ok=True)
    catalog["models"].extend(additions)
    updated = (json.dumps(catalog, indent=2) + "\n").encode()
    temp = _private_file(config, updated, ".new-")
    try:
        if original is None:
            # A concurrent create must fail instead of replacing someone else's file.
            os.link(temp, config)
        else:
            import fcntl
            with config.open("rb") as current:
                fcntl.flock(current, fcntl.LOCK_EX)
                if (config.is_symlink()
                        or not os.path.samestat(os.fstat(current.fileno()), config.stat())
                        or current.read() != original):
                    raise ValueError("catalog changed after preview, rescan")
                backup = _private_file(config, original, ".bak-")
                print(f"Backup: {backup}")
                os.replace(temp, config)
    finally:
        temp.unlink(missing_ok=True)


def inspect_adapter(path: Path) -> dict | None:
    """Read only the safetensors header. A filename alone cannot establish a LoRA."""
    if path.suffix.lower() != ".safetensors" or path.is_symlink() or not path.is_file():
        return None
    with path.open("rb") as stream:
        length = int.from_bytes(stream.read(8), "little")
        if not 2 <= length <= _METADATA_LIMIT:
            raise ValueError("unreadable or oversized safetensors header")
        header = json.loads(stream.read(length))
    if not isinstance(header, dict):
        raise ValueError("invalid safetensors header")
    keys = {k.lower() for k in header if k != "__metadata__"}
    pairs = {"lora_a": "lora_b", "lora_down": "lora_up", "lora.down": "lora.up", "lora.a": "lora.b"}
    down = [(key, tag) for key in keys for tag in pairs if tag + "." in key]
    if not down:
        return None
    if any(key.replace(tag + ".", pairs[tag] + ".") not in keys for key, tag in down):
        raise ValueError("incomplete LoRA tensor pair")
    meta = header.get("__metadata__", {})
    if not isinstance(meta, dict):
        raise ValueError("invalid adapter metadata")
    identity = " ".join(str(meta.get(k, "")) for k in
                        ("ss_base_model_version", "modelspec.architecture", "base_model"))
    sidecar = path.parent / "adapter_config.json"
    if path.stem == "adapter_model" and sidecar.exists():
        config = _metadata(sidecar)
        identity += " " + str(config.get("base_model_name_or_path", ""))
    label = path.parent.name if path.stem == "adapter_model" else path.stem
    words = (label + " " + str(meta.get("modelspec.tags", ""))).lower()
    categories = [
        ("Utility sliders", "slider"), ("Pixel art", "pixel"), ("Cyberpunk", "cyberpunk|shadow.circuit"),
        ("Photography & realism", "realism|photo|2real"), ("Anime", "anime|manga"),
        ("Pencil & sketch", "pencil|sketch"), ("Illustration & painting", "impression|paint|illus"),
    ]
    category = next((name for name, pattern in categories if re.search(pattern, words)), "Uncategorized")
    trigger = meta.get("modelspec.trigger_phrase", meta.get("trigger_words", ""))
    return dict(name=label, category=category, trigger=str(trigger)[:256],
                hint=identity.strip()[:256], path=str(path.absolute()))


def adapter_files(roots):
    for root in roots:
        folder = Path(root).expanduser()
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError(f"Select a local folder: {folder}")
        def fail(exc):
            raise exc
        for parent, dirs, files in os.walk(folder.resolve(), onerror=fail):
            dirs[:] = sorted(d for d in dirs if not (Path(parent) / d).is_symlink())
            for name in sorted(files):
                if name.lower().endswith(".safetensors"):
                    yield Path(parent) / name
