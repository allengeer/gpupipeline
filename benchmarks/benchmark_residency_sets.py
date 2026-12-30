#!/usr/bin/env python3
"""Benchmark queue timing with one-model and memory-bounded multi-model residency.

This is a deterministic scheduler benchmark. It uses configured model memory,
load, and inference estimates with a scaled fake backend. It does not start
model runtimes or claim to measure Metal throughput.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gpu_pipeline import InferencePipeline
from gpu_pipeline.backend import ModelSpec
from gpu_pipeline.runtimes import load_runtime_config
from gpu_pipeline.types import InferenceOutput, InferenceRequest
from history import append_run, load_history, render_html


class TimedBackend:
    """Scaled delay backend that exercises the real scheduler and eviction code."""

    def __init__(self, specs: list[ModelSpec], budget: int, slots: int, scale: float):
        self.specs = {item.name: item for item in specs}
        self.memory_budget_bytes = budget
        self.max_resident_models = slots
        self.scale = scale
        self.loaded: set[str] = set()
        self.inference_started = asyncio.Event()

    def model_spec(self, model: str) -> ModelSpec:
        return self.specs[model]

    def is_model_loaded(self, model: str) -> bool:
        return model in self.loaded

    async def load_model(self, model: str) -> None:
        await asyncio.sleep(self.specs[model].load_seconds * self.scale)
        self.loaded.add(model)

    async def unload_model(self, model: str) -> None:
        self.loaded.discard(model)

    async def infer(self, model: str, context: Any) -> InferenceOutput:
        if context.get("anchor"):
            self.inference_started.set()
        await asyncio.sleep(self.specs[model].inference_seconds * self.scale)
        return InferenceOutput(text=f"synthetic result for {model}")


class FIFOPipeline(InferencePipeline):
    def _choose_next(self):
        return min(self._queue, key=lambda item: item.request.submitted_at)


def summarize(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean_seconds": 0.0, "p50_seconds": 0.0, "p95_seconds": 0.0}
    ordered = sorted(values)
    def percentile(fraction: float) -> float:
        pos = (len(ordered) - 1) * fraction
        low = int(pos)
        high = min(len(ordered) - 1, low + 1)
        return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)
    return {"mean_seconds": statistics.fmean(ordered),
            "p50_seconds": percentile(.5), "p95_seconds": percentile(.95)}


async def run_trial(specs: list[ModelSpec], budget: int, slots: int, scale: float,
                    sequence: list[str], anchor: str, policy: str) -> dict[str, Any]:
    backend = TimedBackend(specs, budget, slots, scale)
    pipeline = FIFOPipeline(backend) if policy == "fifo" else InferencePipeline(backend)
    await pipeline.start()
    async def submit(model: str, index: int = -1):
        return await pipeline.submit(InferenceRequest(model, {"index": index}))

    # The anchor holds the worker while the entire measured burst is enqueued.
    anchor_task = asyncio.create_task(pipeline.submit(
        InferenceRequest(anchor, {"anchor": True})
    ))
    await backend.inference_started.wait()
    burst_start = time.perf_counter()
    tasks = [asyncio.create_task(submit(name, index)) for index, name in enumerate(sequence)]
    while pipeline.queued_count < len(tasks):
        await asyncio.sleep(.001)
    results = await asyncio.gather(*tasks)
    await anchor_task
    elapsed = time.perf_counter() - burst_start
    await pipeline.close(unload_models=True)
    if any(result.status.value != "succeeded" for result in results):
        raise RuntimeError("synthetic queue request failed")
    queue = [result.queued_seconds for result in results]
    total = [result.total_seconds for result in results]
    loads = [result.model_load_seconds for result in results]
    return {
        "slots": slots,
        "policy": policy,
        "requested_order": sequence,
        "dispatch_order": [result.model for result in sorted(results, key=lambda r: r.queued_seconds)],
        "wall_seconds": elapsed,
        "estimated_unscaled_wall_seconds": elapsed / scale,
        "model_load_count": sum(value > .001 * scale for value in loads),
        "model_load_seconds": sum(loads) / scale,
        "queue_latency": {key: value / scale for key, value in summarize(queue).items()},
        "request_total_latency": {key: value / scale for key, value in summarize(total).items()},
    }


async def run(args: argparse.Namespace) -> dict[str, Any]:
    config_models, configured_budget = load_runtime_config(args.config)
    configured = {item.name: item for item in config_models}
    selected = [*args.pair_models, args.solo_model]
    missing = [name for name in selected if name not in configured]
    if missing:
        raise ValueError(f"models missing from config: {', '.join(missing)}")
    specs = [ModelSpec(item.name, item.memory_bytes, item.load_seconds, item.inference_seconds)
             for item in (configured[name] for name in selected)]
    by_name = {item.name: item for item in specs}
    pair_bytes = sum(by_name[name].memory_bytes for name in args.pair_models)
    budget = args.memory_budget_bytes or configured_budget
    if budget <= 0:
        raise ValueError("set a positive memory_budget_bytes in the config or pass --memory-budget-bytes")
    for name in selected:
        if by_name[name].memory_bytes > budget:
            raise ValueError(f"{name} needs {by_name[name].memory_bytes} bytes, exceeding budget {budget}")
    if pair_bytes > budget:
        raise ValueError(f"pair uses {pair_bytes} bytes, exceeding budget {budget}")
    if pair_bytes + by_name[args.solo_model].memory_bytes <= budget:
        print("note: the solo model also fits beside the pair, so this config will not force its eviction", file=sys.stderr)

    pair = args.pair_models
    solo = args.solo_model
    pair_queue = (pair * args.pair_repetitions)
    mixed_queue = [pair[0], pair[1], solo, pair[0], pair[1], solo, *pair]
    scenarios = {"pair_reuse": pair_queue, "pair_with_solo_interference": mixed_queue}
    scenario_results = []
    for scenario, sequence in scenarios.items():
        trials = []
        for repetition in range(args.repetitions):
            print(f"[{scenario}] repetition {repetition + 1}/{args.repetitions}", file=sys.stderr, flush=True)
            for policy, slots in (("fifo", 1), ("locality-aware", 1), ("fifo", 2), ("locality-aware", 2)):
                trials.append({"repetition": repetition + 1,
                               **await run_trial(specs, budget, slots, args.time_scale,
                                                 sequence, solo, policy)})
        scenario_results.append({"scenario": scenario, "requested_order": sequence, "trials": trials})
    return {
        "benchmark": "gpu-pipeline-residency-set-queue",
        "mode": "simulated-residency-set",
        "measurement_kind": "scaled synthetic backend using configured load and inference estimates",
        "config": str(args.config),
        "memory_budget_bytes": budget,
        "pair_models": [{"name": name, "memory_bytes": by_name[name].memory_bytes,
                         "load_seconds": by_name[name].load_seconds,
                         "inference_seconds": by_name[name].inference_seconds} for name in pair],
        "solo_model": {"name": solo, "memory_bytes": by_name[solo].memory_bytes,
                       "load_seconds": by_name[solo].load_seconds,
                       "inference_seconds": by_name[solo].inference_seconds},
        "pair_memory_bytes": pair_bytes,
        "time_scale": args.time_scale,
        "scenarios": scenario_results,
        "notes": ["No model weights were loaded and no Metal timing was collected.",
                  "Estimated unscaled times divide synthetic wall time by --time-scale.",
                  "Use real-runtime benchmarks after multi-model runtime residency is implemented to measure hardware behavior."],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="runtime catalog config JSON")
    parser.add_argument("--pair-models", nargs=2, required=True, metavar=("MODEL_A", "MODEL_B"))
    parser.add_argument("--solo-model", required=True, help="individually fitting model in mixed queue")
    parser.add_argument("--memory-budget-bytes", type=int, default=0)
    parser.add_argument("--pair-repetitions", type=int, default=4)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--time-scale", type=float, default=.1,
                        help="multiply configured timing estimates by this factor during simulation")
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parent / "results" / "residency-sets")
    args = parser.parse_args()
    if args.pair_repetitions < 1 or args.repetitions < 1 or args.time_scale <= 0:
        parser.error("repetitions must be positive and time-scale must be greater than zero")
    try:
        result = asyncio.run(run(args))
        history_path = args.output_dir / "history.json"
        html_path = args.output_dir / "index.html"
        recorded = append_run(history_path, result)
        render_html(load_history(history_path), html_path)
    except Exception as exc:
        parser.exit(2, f"benchmark failed: {type(exc).__name__}: {exc}\n")
    print(json.dumps({**recorded, "history_file": str(history_path), "html_report": str(html_path)}, indent=2))


if __name__ == "__main__":
    main()
