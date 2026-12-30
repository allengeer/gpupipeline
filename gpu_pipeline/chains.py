"""Version 1 linear workflows. References select data, never Python expressions."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

from .inputs import IMAGE_FIELDS, resolve_inputs

CHAIN_VERSION = 1
_MAX_STEPS = 64
_IMAGE_TASKS = {"image-generation", "image-upscale", "frame-interpolation"}
_FILE_KEYS = {"image", "frame1", "frame2", "audio", "video"}
_TEXT_KEYS = {"prompt", "text", "query"}


@dataclass(frozen=True)
class Step:
    name: str
    model: str
    context: dict[str, Any]
    inputs: dict[str, str | list[str]]

    def resolve(self, outputs: dict[str, Any]) -> dict[str, Any]:
        context = self.context.copy()
        def select(key, reference):
            source, _, *fields = reference.split(".")
            value = outputs[source]
            for field in fields:
                if isinstance(value, dict) and field in value:
                    value = value[field]
                elif isinstance(value, list) and field.isdecimal() and int(field) < len(value):
                    value = value[int(field)]
                else:
                    raise ValueError(f"{self.name}: missing {reference}")
            if value is None:
                raise ValueError(f"{self.name}: empty {reference}")
            if key in _FILE_KEYS:
                path = value.get("path") if isinstance(value, dict) else value
                if not isinstance(path, str) or not Path(path).expanduser().is_file():
                    raise ValueError(f"{self.name}: missing artifact at {reference}")
            if key in _TEXT_KEYS and not isinstance(value, str):
                raise ValueError(f"{self.name}: expected text from {reference}")
            return value

        for key, ref in self.inputs.items():
            context[key] = [select(key, r) for r in ref] if isinstance(ref, list) else select(key, ref)
        return context


def validate_chain(message: dict, models: dict) -> list[Step]:
    if type(message.get("version")) is not int or message["version"] != CHAIN_VERSION:
        raise ValueError("submit_chain requires version 1")
    raw = message.get("steps")
    if not isinstance(raw, list) or not 1 <= len(raw) <= _MAX_STEPS:
        raise ValueError(f"expected 1 to {_MAX_STEPS} steps")
    steps = []
    tasks = {}
    for item in raw:
        if not isinstance(item, dict) or item.keys() - {"name", "model", "context", "inputs"}:
            raise ValueError("invalid chain step")
        name, model = item.get("name"), item.get("model")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][\w-]{0,63}", name) or name in tasks:
            raise ValueError("expected a unique step name without dots")
        if not isinstance(model, str) or model not in models:
            raise ValueError(f"{name}: unknown model {model!r}")
        context, inputs = item.get("context", {}), item.get("inputs", {})
        if not isinstance(context, dict) or not isinstance(inputs, dict) or context.keys() & inputs.keys():
            raise ValueError(f"{name}: context and inputs must be objects with disjoint keys")
        task = getattr(models[model], "task", "chat")
        if ({"text", "prompt"} & inputs.keys()) and len({"text", "prompt"} & (inputs.keys() | context.keys())) > 1:
            raise ValueError(f"{name}: use a single prompt or text mapping")
        if "loras" in inputs:
            raise ValueError(f"{name}: specify adapters by catalog ID in context")
        references = []
        for key, value in inputs.items():
            if isinstance(value, list):
                if key not in IMAGE_FIELDS or not value:
                    raise ValueError(f"{name}: only image inputs accept a list of references")
                references.extend((key, r) for r in value)
            else:
                references.append((key, value))
        for key, ref in references:
            parts = ref.split(".") if isinstance(ref, str) else []
            if (not key or len(parts) < 2 or not all(parts) or parts[1] != "output"
                    or parts[0] not in tasks):
                raise ValueError(f"{name}: reference must select an earlier step.output")
            source = tasks[parts[0]]
            if (key in _FILE_KEYS or key in IMAGE_FIELDS) and source in {"chat", "multimodal-chat", "embedding", "rerank", "frame-interpolation"}:
                raise ValueError(f"{name}: {source} does not produce a file")
            if source == "frame-interpolation" and parts[2:3] == ["path"]:
                raise ValueError(f"{name}: frame interpolation returns metadata only")
            if source in _IMAGE_TASKS:
                if (key in IMAGE_FIELDS or key in {"frame1", "frame2"}) and parts[2:] not in ([], ["path"]):
                    raise ValueError(f"{name}: use the image output or its path")
                if key in _TEXT_KEYS and len(parts) == 2:
                    raise ValueError(f"{name}: image output is not text")
            if source == "chat" and len(parts) > 2:
                raise ValueError(f"{name}: chat output has no fields")
        resolve_inputs(models[model], context, inputs)
        for key in _TEXT_KEYS & context.keys():
            if not isinstance(context[key], str):
                raise ValueError(f"{name}: {key} must be text")
        steps.append(Step(name, model, context, inputs))
        tasks[name] = task
    return steps
