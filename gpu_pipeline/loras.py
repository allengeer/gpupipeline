"""Local adapter catalog. No client-supplied executable, weights path or prompt tag."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
from pathlib import Path

from .discovery import _private_file, adapter_files, inspect_adapter

FAMILIES = ("klein-4b", "klein-9b", "klein-base-9b")


def family(name):
    text = re.sub("[^a-z0-9]", "", name.lower())
    matches = [key for key in FAMILIES if key.replace("-", "") in text]
    return matches[0] if len(matches) == 1 else ""


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def matches_file(path, key):
    try:
        return not path.is_symlink() and path.is_file() and digest(path) == key
    except OSError:
        return False


def number(value, low, high, label):
    if type(value) not in (float, int) or not low <= value <= high or not math.isfinite(value):
        raise ValueError(f"{label} must be between {low} and {high}")
    return value


def supported(cfg):
    return (cfg.task == "image-generation" and cfg.runtime in ("sd-cli", "stable-diffusion.cpp")
            and family(Path(cfg.path).name))


class Catalog:
    def __init__(self, models, path):
        self.path = path
        self.lock = threading.RLock()
        self.models = {m.name: m for m in models if supported(m)}
        self.rows = None
        self.defaults = {}

    def _read(self):
        if self.rows is not None:
            return
        self._original = self.path.read_bytes() if self.path.exists() else None
        rows = json.loads(self._original) if self._original is not None else {}
        for model in self.models.values():
            if not model.lora_path:
                continue
            path = Path(model.lora_path).expanduser()
            try:
                entry = inspect_adapter(path)
                if not entry:
                    continue
                key = digest(path)
            except (OSError, ValueError, RecursionError):
                continue
            self.defaults[model.name] = key
            rows.setdefault(key, dict(entry, id=key, family=supported(model), strength=model.lora_scale))
        for row in rows.values():
            row.setdefault("negative", False)
        self.rows = rows

    def snapshot(self):
        with self.lock:
            self._read()
            return dict(self.rows)

    def query(self, roots=(), changes=None, revision=None):
        with self.lock:
            current = self.snapshot()
            rows = dict(current)
            warnings = []
            for path in adapter_files(roots):
                try:
                    entry = inspect_adapter(path)
                    if not entry:
                        continue
                    key = digest(path)
                    if key in rows:
                        previous = Path(rows[key]["path"])
                        if previous != path and not matches_file(previous, key):
                            rows[key] = dict(rows[key], path=str(path))
                            warnings.append(f"Moved: {path}")
                        continue
                    hint = family(entry["hint"])
                    # A generic 9B label cannot distinguish distilled from base.
                    target = hint if hint in ("klein-4b", "klein-base-9b") else ""
                    rows[key] = dict(entry, id=key, family=target, strength=1.0, negative=False)
                except (OSError, ValueError, RecursionError) as exc:
                    warnings.append(f"{path}: {exc}")
            token = hashlib.sha256(json.dumps([current, rows], sort_keys=True).encode()).hexdigest()
            if changes is not None:
                if not revision or revision != token:
                    raise ValueError("Catalog or files changed. Preview again.")
                saved = dict(current)
                for patch in changes:
                    if not isinstance(patch, dict) or patch.get("id") not in rows or patch.keys() - {
                            "id", "category", "family", "name", "strength", "trigger", "negative"}:
                        raise ValueError("Invalid adapter update")
                    key = patch["id"]
                    row = rows[key] | patch
                    if row["family"] not in (*FAMILIES, ""):
                        raise ValueError("Unknown checkpoint family")
                    for field in ("name", "category", "trigger"):
                        value = row[field]
                        if not isinstance(value, str) or len(value) > 256 or (field != "trigger" and not value.strip()):
                            raise ValueError(f"Invalid {field}")
                    if type(row["negative"]) is not bool:
                        raise ValueError("negative must indicate confirmed negative strength support")
                    number(row["strength"], -2 if row["negative"] else 0, 2, "Default strength")
                    saved[key] = row
                temp = _private_file(self.path, json.dumps(saved, indent=2).encode(), ".new-")
                try:
                    original = self.path.read_bytes() if self.path.exists() else None
                    if self.path.is_symlink() or original != self._original:
                        raise ValueError("Adapter catalog changed externally. Restart the service and rescan.")
                    if original is not None:
                        _private_file(self.path, original, ".bak-")
                    self._original = temp.read_bytes()
                    try:
                        os.replace(temp, self.path)
                    except OSError:
                        self._original = original
                        raise
                finally:
                    temp.unlink(missing_ok=True)
                self.rows = saved
                return self.query()
            models = [dict(name=m.name, family=supported(m), default_id=self.defaults.get(m.name),
                           default_strength=m.lora_scale)
                      for m in self.models.values()]
            return dict(revision=token, warnings=warnings, models=models,
                        adapters=[dict(r, missing=not matches_file(Path(r["path"]), r["id"])) for r in rows.values()])

    def resolve(self, cfg, context, *, verify_files=True):
        rows = self.snapshot()
        items = context.get("loras")
        if "loras" not in context:
            if cfg.name not in self.defaults:
                raise ValueError("Configured LoRA missing or invalid")
            items = [dict(id=self.defaults[cfg.name], strength=cfg.lora_scale)]
        if not isinstance(items, list):
            raise ValueError("loras must be an ordered array")
        selected = []
        seen = set()
        for item in items:
            if not isinstance(item, dict) or item.keys() - {"id", "strength", "enabled", "use_trigger"}:
                raise ValueError("Unsupported LoRA parameter")
            key = item.get("id")
            if not isinstance(key, str) or key not in rows or key in seen:
                raise ValueError("Unknown or repeated adapter ID")
            seen.add(key)
            row = rows[key]
            enabled, trigger = item.get("enabled", True), item.get("use_trigger", False)
            if type(enabled) is not bool or type(trigger) is not bool:
                raise ValueError("Expected boolean enabled and use_trigger")
            scale = number(item.get("strength", row["strength"]), -2 if row["negative"] else 0, 2, "LoRA strength")
            if not enabled or not scale:
                continue
            if not supported(cfg) or row["family"] != supported(cfg):
                raise ValueError(f"Confirm compatibility of {row['name']} with {cfg.name}")
            source = Path(row["path"])
            if source.is_symlink() or not source.is_file() or (verify_files and digest(source) != key):
                raise ValueError(f"Missing or changed LoRA: {row['name']}. Rescan.")
            selected.append(dict(id=key, path=str(source), strength=scale,
                                 trigger=row["trigger"] if trigger else ""))
        return selected
