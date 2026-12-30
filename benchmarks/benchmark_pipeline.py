#!/usr/bin/env python3
"""Benchmark real configured inference by default, with explicit synthetic mode."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import statistics
import math
import tempfile
import time
from pathlib import Path
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gpu_pipeline import InferenceClient, InferencePipeline, InferenceRequest, ModelSpec, PipelineService
from history import append_run, load_history, render_html
from gpu_pipeline.runtimes import LocalRuntimeBackend, load_runtime_config
from gpu_pipeline.service import default_paths


class BenchmarkBackend:
    memory_budget_bytes = 1 << 40

    def __init__(self, inference_delay: float):
        self.inference_delay = inference_delay
        self.loads = 0
        self.unloads = 0

    def model_spec(self, model: str) -> ModelSpec:
        return ModelSpec(model, 1, load_seconds=0)

    async def load_model(self, model: str) -> None:
        self.loads += 1

    async def unload_model(self, model: str) -> None:
        self.unloads += 1

    async def infer(self, model: str, context):
        if self.inference_delay:
            await asyncio.sleep(self.inference_delay)
        return context


def summary(samples: list[float]) -> dict[str, float]:
    ordered = sorted(samples)
    def percentile(p: float) -> float:
        position = (len(ordered) - 1) * p
        lower = math.floor(position)
        upper = math.ceil(position)
        return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)
    return {
        "count": len(samples),
        "mean_ms": statistics.fmean(samples) * 1000,
        "p50_ms": percentile(0.50) * 1000,
        "p95_ms": percentile(0.95) * 1000,
        "min_ms": ordered[0] * 1000,
        "max_ms": ordered[-1] * 1000,
    }


async def run(args: argparse.Namespace) -> dict:
    backend = BenchmarkBackend(args.inference_delay_ms / 1000)
    pipeline = InferencePipeline(backend)
    pipeline_samples: list[float] = []
    for index in range(args.warmup + args.iterations):
        started = time.perf_counter()
        await pipeline.submit(InferenceRequest("benchmark", index))
        elapsed = time.perf_counter() - started
        if index >= args.warmup:
            pipeline_samples.append(elapsed)

    socket_samples: list[float] = []
    with tempfile.TemporaryDirectory(prefix="gpu-pipeline-bench-") as directory:
        socket_path = Path(directory) / "service.sock"
        # Service model listing uses the concrete runtime catalog shape.
        backend.models = {"benchmark": type("Model", (), {
            "runtime": "fake", "path": "", "memory_bytes": 1, "context_size": 1,
        })()}
        service = PipelineService(pipeline, socket_path)
        server_task = asyncio.create_task(service.serve_forever())
        for _ in range(1000):
            if socket_path.exists():
                break
            await asyncio.sleep(0.001)
        client = InferenceClient(socket_path, client_name="benchmark")
        try:
            for index in range(args.warmup + args.iterations):
                started = time.perf_counter()
                result = await client.infer("benchmark", index)
                elapsed = time.perf_counter() - started
                if result["status"] != "succeeded":
                    raise RuntimeError(f"benchmark request failed: {result}")
                if index >= args.warmup:
                    socket_samples.append(elapsed)
        finally:
            server_task.cancel()
            try:
                await server_task
            except asyncio.CancelledError:
                pass

    await pipeline.close(unload_models=True)
    return {
        "benchmark": "gpu-pipeline-overhead",
        "mode": "synthetic",
        "model": "synthetic",
        "backend": "in-process fake backend",
        "inference_delay_ms": args.inference_delay_ms,
        "warmup_iterations": args.warmup,
        "iterations": args.iterations,
        "pipeline_submit": summary(pipeline_samples),
        "unix_socket_client_round_trip": summary(socket_samples),
        "backend_model_loads": backend.loads,
        "backend_model_unloads": backend.unloads,
        "notes": "Synthetic backend results measure orchestration overhead, not GPU/model performance.",
    }


def metric_summary(samples: list[float]) -> dict[str, float]:
    """Summarize seconds as milliseconds for each observed request metric."""
    if not samples:
        return {"count": 0, "mean_ms": 0, "p50_ms": 0, "p95_ms": 0, "min_ms": 0, "max_ms": 0}
    return summary(samples)


async def run_real(args: argparse.Namespace) -> dict:
    config_path = args.config or default_paths()[0]
    models, memory_budget = load_runtime_config(config_path)
    selected = next((model for model in models if model.name == args.model), None) if args.model else models[0]
    if selected is None:
        raise ValueError(f"Model {args.model!r} is not configured in {config_path}")
    backend = LocalRuntimeBackend([selected], log_dir=args.output_dir / "runtime-logs")
    backend.memory_budget_bytes = memory_budget
    pipeline = InferencePipeline(backend)
    prompt = args.prompt
    context = {
        "messages": [{"role": "user", "content": prompt}],
        "options": {"temperature": 0, "max_tokens": args.max_tokens},
    }
    service_directory = tempfile.TemporaryDirectory(prefix="gpu-pipeline-real-bench-")
    socket_path = Path(service_directory.name) / "service.sock"
    service = PipelineService(pipeline, socket_path)
    server_task = asyncio.create_task(service.serve_forever())
    for _ in range(30000):
        if socket_path.exists():
            break
        if server_task.done():
            await server_task
        await asyncio.sleep(0.01)
    else:
        server_task.cancel()
        raise TimeoutError("benchmark service did not create its Unix socket")

    client = InferenceClient(socket_path, client_name="gpu-pipeline-benchmark")
    async def one_request() -> tuple[float, dict]:
        started = time.perf_counter()
        response = await client.infer(selected.name, context)
        return time.perf_counter() - started, response

    try:
        # Keep the first completion separate because it includes runtime process
        # startup and model loading. Warm-up and measured requests are reported
        # independently so cold-start cost is visible instead of hidden.
        cold_wall, cold = await one_request()
        if cold.get("status") != "succeeded":
            raise RuntimeError(f"cold benchmark request failed: {cold}")
        for _ in range(args.warmup):
            _, result = await one_request()
            if result.get("status") != "succeeded":
                raise RuntimeError(f"warm-up request failed: {result}")

        measured: list[tuple[float, dict]] = []
        measurement_started = time.perf_counter()
        remaining = args.iterations
        while remaining:
            width = min(args.concurrency, remaining)
            batch = await asyncio.gather(*(one_request() for _ in range(width)))
            measured.extend(batch)
            remaining -= width
        measurement_window = time.perf_counter() - measurement_started
        for _, result in measured:
            if result.get("status") != "succeeded":
                raise RuntimeError(f"measured request failed: {result}")
    finally:
        server_task.cancel()
        try:
            await server_task
        except asyncio.CancelledError:
            pass
        service_directory.cleanup()

    wall = [elapsed for elapsed, _ in measured]
    queued = [float(result.get("queued_seconds", 0)) for _, result in measured]
    execution = [float(result.get("execution_seconds", 0)) for _, result in measured]
    chars = [len(str(result.get("output") or "")) for _, result in measured]
    total_wall = measurement_window
    return {
        "benchmark": "gpu-pipeline-inference",
        "mode": "real-runtime",
        "model": selected.name,
        "runtime": selected.runtime,
        "model_path": selected.path,
        "config_path": str(config_path.expanduser()),
        "prompt_characters": len(prompt),
        "max_tokens": args.max_tokens,
        "warmup_iterations": args.warmup,
        "iterations": args.iterations,
        "concurrency": args.concurrency,
        "cold_first_request": {
            "wall_ms": cold_wall * 1000,
            "queue_ms": float(cold.get("queued_seconds", 0)) * 1000,
            "model_load_ms": float(cold.get("model_load_seconds", 0)) * 1000,
            "inference_ms": float(cold.get("inference_seconds", 0)) * 1000,
            "execution_ms": float(cold.get("execution_seconds", 0)) * 1000,
            "output_characters": len(str(cold.get("output") or "")),
            "input_tokens": cold.get("input_tokens"),
            "output_tokens": cold.get("output_tokens"),
            "includes_runtime_startup_and_model_load": True,
        },
        "steady_state_wall_latency": metric_summary(wall),
        "queue_latency": metric_summary(queued),
        "execution_latency": metric_summary(execution),
        "completed_requests_per_second": args.iterations / total_wall if total_wall else 0,
        "output_characters_per_second": sum(chars) / total_wall if total_wall else 0,
        "output_tokens": sum(int(result["output_tokens"]) for _, result in measured if result.get("output_tokens") is not None),
        "output_token_rate": (sum(int(result["output_tokens"]) for _, result in measured if result.get("output_tokens") is not None)
                              / sum(float(result.get("inference_seconds", 0)) for _, result in measured if result.get("output_tokens") is not None)
                              if any(result.get("output_tokens") is not None for _, result in measured) else None),
        "token_counted_requests": sum(result.get("output_tokens") is not None for _, result in measured),
        "mean_output_characters": statistics.fmean(chars) if chars else 0,
        "notes": "Token throughput uses runtime-reported output token counts when available. Character throughput is retained as a fallback.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument("--inference-delay-ms", type=float, default=0.0)
    parser.add_argument("--synthetic", action="store_true", help="benchmark only scheduler/socket overhead")
    parser.add_argument("--config", type=Path, help="runtime config (defaults to the service config)")
    parser.add_argument("--model", help="configured model name (defaults to the first configured model)")
    parser.add_argument("--prompt", default="Write a concise explanation of why GPU inference systems batch requests. Include three practical tradeoffs.")
    parser.add_argument("--max-tokens", type=int, default=128)
    parser.add_argument("--concurrency", type=int, default=1,
                        help="requests submitted together; service still serializes GPU inference")
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parent / "results",
                        help="directory for history.json and index.html (default: benchmarks/results)")
    args = parser.parse_args()
    if args.iterations < 1 or args.warmup < 0 or args.inference_delay_ms < 0 or args.concurrency < 1 or args.max_tokens < 1:
        parser.error("iterations, concurrency, and max-tokens must be positive; warmup and delay must be non-negative")
    try:
        result = asyncio.run(run(args) if args.synthetic else run_real(args))
    except Exception as exc:
        parser.exit(2, f"benchmark failed: {type(exc).__name__}: {exc}\n")
    history_path = args.output_dir / "history.json"
    html_path = args.output_dir / "index.html"
    recorded = append_run(history_path, result)
    render_html(load_history(history_path), html_path)
    print(json.dumps({**recorded, "history_file": str(history_path), "html_report": str(html_path)}, indent=2))


if __name__ == "__main__":
    main()
