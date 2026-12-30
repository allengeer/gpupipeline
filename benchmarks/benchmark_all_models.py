#!/usr/bin/env python3
"""Discover the local llms catalog and benchmark supported model interfaces.

Every top-level model bundle is represented in the output. Runtime gaps are
reported as explicit unsupported entries rather than silently omitted.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gpu_pipeline import InferenceClient, InferencePipeline, PipelineService
from gpu_pipeline.runtimes import LocalRuntimeBackend, RuntimeModel
from benchmarks.history import append_run, load_history, render_html


def _png_fixture(path: Path) -> None:
    """Write a tiny valid RGB PNG without external image dependencies."""
    width = height = 8
    raw = b"".join(b"\0" + bytes(channel for x in range(width)
                                  for channel in (80 + x * 10, 100 + y * 8, 180))
                  for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    path.write_bytes(data)


def discover_catalog(llms_dir: Path) -> list[dict[str, Any]]:
    """Inspect top-level files and bundles, assigning task-aware interfaces."""
    entries: list[dict[str, Any]] = []
    root_gguf = sorted(llms_dir.glob("*.gguf"))
    for path in root_gguf:
        entries.append(_gguf_entry(path.stem, path, llms_dir))

    for directory in sorted(path for path in llms_dir.iterdir()
                            if path.is_dir() and not path.name.startswith(".")):
        name = directory.name
        ggufs = sorted(directory.glob("*.gguf"))
        if ggufs:
            if name == "MiniCPM-o-4.5":
                main_model = directory / "MiniCPM-o-4_5-Q4_K_M.gguf"
                for modality, component in (("vision", "vision/MiniCPM-o-4_5-vision-F16.gguf"),
                                            ("audio", "audio/MiniCPM-o-4_5-audio-F16.gguf")):
                    sidecar = directory / component
                    item = _gguf_entry(f"{name}-{modality}", main_model, llms_dir, mmproj=sidecar)
                    item["modalities"] = ["text", modality]
                    item["memory_bytes"] = main_model.stat().st_size + sidecar.stat().st_size
                    if modality == "audio":
                        item["support"] = "unsupported"
                        item["reason"] = "The installed llama.cpp multimodal projector loader rejects this MiniCPM audio encoder GGUF."
                    entries.append(item)
                continue
            # Pick the principal model weights. Projectors and MTP heads are
            # associated with their owning model rather than benchmarked alone.
            primary = [path for path in ggufs if not path.name.lower().startswith(("mmproj-", "mtp-"))]
            if not primary:
                continue
            first_split = next((path for path in primary if "-00001-of-" in path.name), None)
            model_path = first_split or max(primary, key=lambda path: path.stat().st_size)
            mmproj = next(iter(directory.glob("mmproj-*.gguf")), None)
            entries.append(_gguf_entry(name, model_path, llms_dir, mmproj=mmproj))
            continue

        if name == "Wan-Video":
            models = sorted((directory / "diffusion_models").glob("*.gguf"))
            for model_path in models:
                entries.append(_unsupported(model_path.stem, model_path, "video generation",
                                            "Wan diffusion pipeline runtime is not integrated with gpu-pipeline."))
            entries.append(_unsupported("Wan-Video asset pack", directory, "video generation",
                                        "The local folder contains pipeline components and needs a Wan runtime."))
            continue
        if name == "image-models":
            entries.append(_unsupported(name, directory, "image-generation assets",
                                        "This folder is a collection of diffusion checkpoints, LoRAs, VAE, and ControlNet assets, not a complete runnable model."))
            continue

        safetensors = sorted(directory.glob("*.safetensors"))
        coreml = list(directory.glob("*.mlpackage"))
        if coreml:
            if name.startswith("Depth-Anything-"):
                entries.append({"name": name, "runtime": "coreml", "task": "depth-estimation",
                                "path": str(coreml[0]), "format": "coreml-package",
                                "modalities": ["image"], "support": "supported",
                                "memory_bytes": max(1, _directory_size(coreml[0]))})
            elif name == "SHARP-CoreML":
                entries.append({"name": name, "runtime": "coreml", "task": "3d-reconstruction",
                                "path": str(coreml[0]), "format": "coreml-package",
                                "modalities": ["image", "3d-output"], "support": "supported",
                                "memory_bytes": max(1, _directory_size(coreml[0]))})
            else:
                entries.append(_unsupported(name, coreml[0], "image input",
                                            "This Core ML model needs its model-specific preprocessing and output adapter."))
        elif safetensors:
            if name.startswith("Gemma4-"):
                entries.append({"name": name, "runtime": "mlx", "task": "ltx-encoder",
                                "path": str(directory), "format": "mlx-safetensors",
                                "modalities": ["text"], "support": "supported",
                                "memory_bytes": _directory_size(directory)})
            elif name.startswith("Qwen3-8B-MLX"):
                entries.append({"name": name, "runtime": "mlx", "task": "chat",
                                "path": str(directory), "format": "mlx-safetensors",
                                "modalities": ["text"], "support": "supported",
                                "memory_bytes": _directory_size(directory)})
            elif name.startswith("GLM-OCR-") or name.startswith("SAM3-"):
                entries.append({"name": name, "runtime": "mlx-vlm", "task": "vision",
                                "path": str(directory), "format": "mlx-safetensors",
                                "modalities": ["image", "text"], "support": "supported",
                                "memory_bytes": _directory_size(directory)})
            elif name.startswith("Qwen3-TTS-"):
                entries.append({"name": name, "runtime": "mlx-audio", "task": "tts",
                                "path": str(directory), "format": "mlx-safetensors",
                                "modalities": ["text", "audio-output"], "support": "supported",
                                "memory_bytes": _directory_size(directory)})
            elif name.startswith("ACE-Step-") or name.startswith("Stable-Audio-"):
                if name.startswith("ACE-Step-"):
                    entries.append(_unsupported(name, directory, "text, audio-output",
                                                "The installed mlx-audio runtime does not register this ACE-Step checkpoint's `acestep` model type."))
                else:
                    entries.append({"name": name, "runtime": "mlx-audio", "task": "music-generation",
                                    "path": str(directory), "format": "mlx-safetensors",
                                    "modalities": ["text", "audio-output"], "support": "supported",
                                    "memory_bytes": _directory_size(directory)})
            elif name.startswith("Real-ESRGAN-"):
                entries.append({"name": name, "runtime": "mlx-image", "task": "image-upscale",
                                "path": str(directory), "format": "mlx-safetensors",
                                "modalities": ["image", "image-output"], "support": "supported",
                                "memory_bytes": _directory_size(directory)})
            elif name.startswith("RIFE-"):
                entries.append({"name": name, "runtime": "mlx-image", "task": "frame-interpolation",
                                "path": str(directory), "format": "mlx-safetensors",
                                "modalities": ["video-frames", "image-output"], "support": "supported",
                                "memory_bytes": _directory_size(directory)})
            else:
                modalities, task = _specialty(name)
                entries.append(_unsupported(name, directory, ", ".join(modalities),
                                            f"The {task} model needs its model-family runtime adapter."))
        elif name not in (".hf-hub", ".download-env", ".xet-cache", ".runtimes"):
            entries.append(_unsupported(name, directory, "unknown",
                                        "No recognized runnable model weights or runtime manifest were found."))
    return entries


def _directory_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def _specialty(name: str) -> tuple[list[str], str]:
    lower = name.lower()
    if "ocr" in lower:
        return ["image", "text"], "image OCR"
    if "tts" in lower:
        return ["text", "audio-output"], "text-to-speech"
    if "audio" in lower or "ace-step" in lower:
        return ["text", "audio-output"], "audio generation"
    if "demucs" in lower:
        return ["audio", "audio-output"], "audio separation"
    if "sam3" in lower:
        return ["image", "text", "structured-output"], "segmentation"
    if "esrgan" in lower:
        return ["image", "image-output"], "image upscaling"
    if "rife" in lower:
        return ["video", "image-output"], "video frame interpolation"
    if "ltx-2.5" in lower:
        return ["text", "image", "audio", "video-output"], "video generation"
    return ["image"], "vision inference"


def _unsupported(name: str, path: Path, modalities: str, reason: str) -> dict[str, Any]:
    return {"name": name, "path": str(path), "runtime": None, "task": None,
            "format": "model-bundle", "modalities": modalities.split(", "),
            "support": "unsupported", "reason": reason}


def _gguf_entry(name: str, path: Path, llms_dir: Path, *, mmproj: Path | None = None) -> dict[str, Any]:
    lower = name.lower()
    task = "embedding" if "embedding" in lower else "rerank" if "reranker" in lower else "multimodal-chat" if mmproj else "chat"
    modalities = ["text", "image"] if mmproj else ["text"]
    size = path.stat().st_size
    if "qwen4" in lower and "mtp" not in path.name.lower():
        size = sum(p.stat().st_size for p in path.parent.glob(path.name.split("-00001")[0] + "*.gguf"))
    return {"name": name, "runtime": "llama.cpp", "task": task, "path": str(path),
            "format": "gguf", "modalities": modalities, "support": "supported",
            "memory_bytes": max(size, 1), "mmproj_path": str(mmproj) if mmproj else None}


def make_context(entry: dict[str, Any], image_path: Path, audio_path: Path,
                 prompt: str, max_tokens: int) -> dict[str, Any]:
    task = entry["task"]
    if task == "chat":
        return {"text": prompt, "options": {"temperature": 0, "max_tokens": max_tokens}}
    if task == "multimodal-chat":
        if "audio" in entry["modalities"]:
            return {"text": "Transcribe and briefly describe the audio input.",
                    "audio": {"path": str(audio_path), "mime_type": "audio/wav"},
                    "options": {"temperature": 0, "max_tokens": max_tokens}}
        return {"text": "Describe the attached image in one short sentence.",
                "image": {"path": str(image_path), "mime_type": "image/png"},
                "options": {"temperature": 0, "max_tokens": max_tokens}}
    if task == "vision":
        prompt = "Read the text in this image." if "ocr" in entry["name"].lower() else "Describe the objects in this image."
        return {"text": prompt, "image": {"path": str(image_path), "mime_type": "image/png"},
                "options": {"temperature": 0, "max_tokens": max_tokens}}
    if task == "depth-estimation":
        return {"image": {"path": str(image_path), "mime_type": "image/png"}}
    if task == "3d-reconstruction":
        return {"image": {"path": str(image_path), "mime_type": "image/png"}, "decimation": 0.5}
    if task == "image-upscale":
        return {"image": {"path": str(image_path), "mime_type": "image/png"}}
    if task == "frame-interpolation":
        return {"frame1": {"path": str(image_path)}, "frame2": {"path": str(image_path)}, "timestep": 0.5}
    if task == "tts":
        payload = {"text": "This is a short local speech synthesis benchmark.", "max_tokens": max_tokens}
        if "voicedesign" in entry["name"].lower():
            payload["instruct"] = "A calm, clear, friendly voice speaking at a natural pace."
        return payload
    if task == "music-generation":
        return {"text": "A short gentle instrumental tone with soft piano.",
                "duration_seconds": 2, "steps": 4, "seed": 1}
    if task == "embedding":
        return {"input": prompt}
    if task == "rerank":
        return {"query": "Which document describes a benchmark?",
                "documents": ["A report of inference latency and model load times.",
                              "A recipe for vegetable soup."]}
    if task == "ltx-encoder":
        return {"input": prompt, "max_length": min(1024, max(32, max_tokens))}
    raise ValueError(f"No input builder for {entry['name']} task {task!r}")


async def run_supported(entry: dict[str, Any], args: argparse.Namespace,
                        image_path: Path, audio_path: Path) -> dict[str, Any]:
    model = RuntimeModel(name=entry["name"], runtime=entry["runtime"], path=entry["path"],
                         memory_bytes=int(entry["memory_bytes"]), context_size=args.context_size,
                         gpu_layers=99, load_seconds=5.0, inference_seconds=2.0,
                         startup_timeout=args.startup_timeout, max_tokens=args.max_tokens,
                         task=entry["task"], mmproj_path=entry.get("mmproj_path"),
                         modalities=tuple(entry["modalities"]))
    backend = LocalRuntimeBackend([model], log_dir=args.output_dir / "runtime-logs")
    try:
        total_memory = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip())
    except Exception:
        total_memory = 16 * 1024**3
    backend.memory_budget_bytes = max(1, total_memory - 4 * 1024**3)
    directory = tempfile.TemporaryDirectory(prefix="gpu-pipeline-all-models-")
    socket_path = Path(directory.name) / "service.sock"
    pipeline = InferencePipeline(backend)
    server_task = asyncio.create_task(PipelineService(pipeline, socket_path).serve_forever())
    try:
        for _ in range(30000):
            if socket_path.exists():
                break
            if server_task.done():
                await server_task
            await asyncio.sleep(.01)
        else:
            raise TimeoutError("benchmark service did not create its Unix socket")
        client = InferenceClient(socket_path, client_name="gpu-pipeline-all-models")
        context = make_context(entry, image_path, audio_path, args.prompt, args.max_tokens)
        started = time.perf_counter()
        result = await client.infer(model.name, context)
        wall_seconds = time.perf_counter() - started
        if result.get("status") != "succeeded":
            return {**entry, "status": "failed", "error": result.get("error"),
                    "wall_ms": wall_seconds * 1000, "context_type": _context_type(context)}
        output = result.get("output")
        output_text = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False, default=str)
        return {**entry, "status": "completed", "context_type": _context_type(context),
                "model_load_ms": float(result.get("model_load_seconds", 0)) * 1000,
                "inference_ms": float(result.get("inference_seconds", 0)) * 1000,
                "wall_ms": wall_seconds * 1000,
                "input_tokens": result.get("input_tokens"), "output_tokens": result.get("output_tokens"),
                "output_characters": len(output_text), "output_preview": output_text[:500]}
    finally:
        server_task.cancel()
        try:
            await server_task
        except asyncio.CancelledError:
            pass
        directory.cleanup()


def _context_type(context: dict[str, Any]) -> str:
    parts = [name for name in ("text", "image", "audio", "video_frames") if name in context]
    if "input" in context:
        parts = ["text"]
    if "duration_seconds" in context:
        parts = ["text"]
    if "frame1" in context:
        parts = ["video-frames"]
    if "documents" in context:
        parts = ["query+documents"]
    return "+".join(parts) or "typed"


async def run(args: argparse.Namespace) -> dict[str, Any]:
    catalog = discover_catalog(args.llms_dir.expanduser().resolve())
    if args.models != "all":
        names = {item.strip() for item in args.models.split(",") if item.strip()}
        missing = names - {entry["name"] for entry in catalog}
        if missing:
            raise ValueError(f"models not found in llms directory: {', '.join(sorted(missing))}")
        catalog = [entry for entry in catalog if entry["name"] in names]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="gpu-pipeline-media-fixtures-") as fixture_dir:
        image_path = Path(fixture_dir) / "benchmark.png"
        _png_fixture(image_path)
        audio_path = Path(fixture_dir) / "benchmark.wav"
        import wave
        with wave.open(str(audio_path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(b"\0\0" * 1600)
        results: list[dict[str, Any]] = []
        started = time.perf_counter()
        supported = [entry for entry in catalog if entry["support"] == "supported"]
        print(f"[all-models] discovered {len(catalog)} bundles, {len(supported)} currently runnable; "
              f"each runnable model gets one cold load and one typed inference request.",
              file=sys.stderr, flush=True)
        for index, entry in enumerate(catalog, 1):
            print(f"[all-models] {index}/{len(catalog)} {entry['name']} "
                  f"({entry['task'] or entry['modalities']}) starting", file=sys.stderr, flush=True)
            if entry["support"] != "supported":
                result = {**entry, "status": "unsupported"}
            else:
                try:
                    result = await run_supported(entry, args, image_path, audio_path)
                except Exception as exc:
                    result = {**entry, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
            results.append(result)
            elapsed = time.perf_counter() - started
            left = len(catalog) - len(results)
            eta = elapsed / len(results) * left if results else 0
            print(f"[all-models] {index}/{len(catalog)} {entry['name']} {result['status']} "
                  f"elapsed={elapsed:.1f}s ETA~{eta:.1f}s "
                  f"load={result.get('model_load_ms', 0):.0f}ms inference={result.get('inference_ms', 0):.0f}ms",
                  file=sys.stderr, flush=True)
    completed = [item for item in results if item["status"] == "completed"]
    failed = [item for item in results if item["status"] == "failed"]
    unsupported = [item for item in results if item["status"] == "unsupported"]
    wall_values = [float(item["wall_ms"]) for item in completed]
    load_values = [float(item["model_load_ms"]) for item in completed]
    inference_values = [float(item["inference_ms"]) for item in completed]

    def stats(values: list[float]) -> dict[str, float | int | None]:
        if not values:
            return {"count": 0, "mean_ms": None, "p50_ms": None, "p95_ms": None}
        values.sort()
        def percentile(q: float) -> float:
            pos = (len(values) - 1) * q
            low, high = math.floor(pos), math.ceil(pos)
            return values[low] + (values[high] - values[low]) * (pos - low)
        return {"count": len(values), "mean_ms": sum(values) / len(values),
                "p50_ms": percentile(.5), "p95_ms": percentile(.95)}

    return {"benchmark": "gpu-pipeline-all-local-models", "mode": "all-local-models",
            "llms_dir": str(args.llms_dir), "catalog_count": len(catalog),
            "completed_count": len(completed), "failed_count": len(failed),
            "unsupported_count": len(unsupported), "model_results": results,
            "steady_state_wall_latency": stats(wall_values),
            "model_load_latency": stats(load_values), "inference_latency": stats(inference_values),
            "suite_elapsed_seconds": time.perf_counter() - started,
            "notes": "One model load and one inference per runnable bundle. Unsupported means a model-family runtime is not integrated; failed means the configured runtime was attempted and returned an error."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llms-dir", type=Path, default=Path("/Volumes/RAIDS/llms"))
    parser.add_argument("--models", default="all", help="all or comma-separated discovered names")
    parser.add_argument("--prompt", default="Return a concise benchmark readiness check.")
    parser.add_argument("--max-tokens", type=int, default=32)
    parser.add_argument("--context-size", type=int, default=4096)
    parser.add_argument("--startup-timeout", type=float, default=900)
    parser.add_argument("--output-dir", type=Path, default=Path("benchmarks/results/all-models"))
    args = parser.parse_args()
    result = asyncio.run(run(args))
    saved = append_run(args.output_dir / "history.json", result)
    render_html(load_history(args.output_dir / "history.json"), args.output_dir / "index.html")
    print(json.dumps({**saved, "history_file": str(args.output_dir / "history.json"),
                      "html_report": str(args.output_dir / "index.html")}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
