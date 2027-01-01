"""Describe and resolve the prompt and image inputs a model adapter consumes."""
from __future__ import annotations

from pathlib import Path
from typing import Any

IMAGE_FIELDS = ("image", "images", "image_paths", "reference_images")
CHAT_TASKS = {"chat", "multimodal-chat"}
PROMPT_FIELDS = ("prompt", "text")
_IMAGE_LIMIT = 128 * 1024 * 1024


def constraints(model) -> dict[str, Any]:
    task = getattr(model, "task", "chat")
    runtime = model.runtime
    accepts_prompt = task in CHAT_TASKS or task in {"vision", "video", "image-generation", "video-generation",
                              "controlled-generation", "tts", "music-generation",
                              "embedding", "rerank", "ltx-encoder"}
    required = task in {"image-generation", "video-generation", "controlled-generation"}
    minimum, maximum = 0, 0
    if task == "video-generation":
        maximum = 1
    elif task == "image-generation" and runtime in {"stable-diffusion.cpp", "mflux"}:
        maximum = None
    elif task == "image-generation" and runtime == "sd-cli":
        from .loras import supported
        if getattr(model, "sd_architecture", None):
            maximum = 1
            if getattr(model, "sd_role", None) == "inpainting":
                minimum = 1
        elif supported(model):
            maximum = None
    elif task in {"vision", "video"}:
        minimum = 1
        maximum = 1 if "sam3" in Path(model.path).name.lower() else None
    elif task == "multimodal-chat" or (task == "chat" and (
            {"image", "image-input"}.intersection(getattr(model, "modalities", ()))
            or getattr(model, "mmproj_path", None))):
        maximum = None
    elif task in {"image-upscale", "depth-estimation", "3d-reconstruction",
                  "controlled-generation", "material-maps"}:
        minimum = maximum = 1
    elif task == "frame-interpolation":
        minimum = maximum = 2
    cap = getattr(model, "max_reference_images", None)
    if cap is not None:
        if type(cap) is not int or cap < minimum:
            raise ValueError(f"invalid max_reference_images for {model.name}")
        maximum = cap if maximum is None else min(cap, maximum)
    return dict(requires_mask=getattr(model, "sd_role", None) == "inpainting", accepts_prompt=accepts_prompt, requires_prompt=required,
                min_images=minimum, max_images=maximum,
                accepts_reference_images=maximum != 0,
                accepts_inline_images=maximum != 0 and task in CHAT_TASKS | {"vision", "video", "depth-estimation", "3d-reconstruction"},
                max_reference_bytes=_IMAGE_LIMIT if maximum != 0 and task == "image-generation" else None)


def _list(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def resolve_inputs(model, context: Any, pending: dict | None = None) -> Any:
    """During validation count mapped references without opening future files."""
    task = getattr(model, "task", "chat")
    rules = constraints(model)
    if not isinstance(context, dict):
        if rules["requires_prompt"] and (not isinstance(context, str) or not context.strip()):
            raise ValueError("expected a non-empty prompt")
        if task in ("video-generation", "image-generation") and isinstance(context, str):
            context = {"prompt": context}
        elif task in {"image-upscale", "depth-estimation", "3d-reconstruction"} and isinstance(context, str):
            context = {"image": context}
        elif rules["min_images"]:
            raise ValueError(f"{task} requires image input")
        else:
            return context
    if "loras" in context:
        from .loras import supported
        if not supported(model):
            raise ValueError("LoRAs require a supported checkpoint")
    result = context.copy()
    pending = pending or {}
    prompt = result.get("prompt", result.get("text"))
    if rules["requires_prompt"] and not (pending.keys() & set(PROMPT_FIELDS)):
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError(f"{task} requires a non-empty prompt")
    if task == "controlled-generation" and "text" in result and "prompt" not in result:
        result["prompt"] = result.pop("text")
    if task == "image-generation":
        for key in ("width", "height"):
            value = int(result.get(key, 512))
            if not 256 <= value <= 1024 or value % 16:
                raise ValueError(f"{key} must be a multiple of 16 between 256 and 1024")
    fields = IMAGE_FIELDS
    if task in {"frame-interpolation", "image-upscale"}:
        fields += ("frame1", "frame2")
    refs = [item for key in fields for item in _list(result.get(key))]
    count = len(refs) + sum(len(_list(pending.get(k))) for k in fields)
    nested = []
    if task in CHAT_TASKS | {"vision", "video"}:
        frames = result.get("video_frames", [])
        if not isinstance(frames, list):
            raise ValueError("video_frames must be an array")
        nested.extend(frames)
        count += len(frames) + len(_list(pending.get("video_frames")))
    if task in CHAT_TASKS and result.get("messages") is not None:
        if count:
            raise ValueError("use typed image parts inside messages or send prompt and images together")
        for message in _list(result["messages"]):
            for part in _list(message.get("content")) if isinstance(message, dict) else []:
                if not isinstance(part, dict):
                    continue
                if part.get("type") in {"image", "image_url"}:
                    nested.append(part)
                elif part.get("type") == "video":
                    frames = part.get("frames")
                    if not isinstance(frames, list) or not frames:
                        raise ValueError("video input requires a non-empty frames array")
                    nested.extend(frames)
        count += len(nested)
    if rules["requires_mask"] and "mask_path" not in pending:
        mask = result.get("mask_path")
        if not isinstance(mask, str) or not Path(mask).expanduser().is_file():
            raise ValueError("Inpainting requires a local mask_path")
    if count < rules["min_images"]:
        raise ValueError(f"{task} requires at least {rules['min_images']} image(s)")
    if not count:
        return result
    if rules["max_images"] is not None and count > rules["max_images"]:
        raise ValueError(f"{model.name} accepts at most {rules['max_images']} reference image(s)")
    if not rules["accepts_prompt"] and (result.keys() | pending.keys()) & set(PROMPT_FIELDS):
        raise ValueError(f"{model.name} does not accept a prompt with images")
    refs = [dict(item, path=item["file"]) if isinstance(item, dict) and "file" in item
            and "path" not in item else item for item in refs]
    total = 0
    for item in refs + nested:
        if task in CHAT_TASKS and isinstance(item, dict) and (item.get("url") or item.get("image_url")):
            continue
        if isinstance(item, dict) and item.get("data") and rules["accepts_inline_images"]:
            continue
        raw = item.get("path", item.get("file")) if isinstance(item, dict) else item
        if not isinstance(raw, str) or not Path(raw).expanduser().is_file():
            raise ValueError(f"{model.name} requires an existing reference image path")
        total += Path(raw).expanduser().stat().st_size
    if rules["max_reference_bytes"] and total > rules["max_reference_bytes"]:
        raise ValueError("reference images exceed the 128 MiB request limit")
    if pending or not refs:
        return result
    for key in fields:
        result.pop(key, None)
    if task in ("image-generation", "video-generation"):
        result["image_paths"] = [str(Path(i.get("path", i.get("file")) if isinstance(i, dict) else i)
                                     .expanduser().resolve()) for i in refs]
    elif task in CHAT_TASKS | {"vision", "video"}:
        result["images"] = refs
    elif task == "frame-interpolation":
        result["frame1"], result["frame2"] = refs
    else:
        result["image"] = refs[0]
    return result
