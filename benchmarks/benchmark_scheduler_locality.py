#!/usr/bin/env python3
"""Compare FIFO and residency-aware dispatch on a six-model inference workload."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gpu_pipeline import InferenceClient, InferencePipeline, PipelineService
from gpu_pipeline.runtimes import LocalRuntimeBackend, load_runtime_config
from gpu_pipeline.service import default_paths
from history import append_run, load_history, render_html


class FIFOPipeline(InferencePipeline):
    """Control scheduler that dispatches queued requests in arrival order."""

    def _choose_next(self):
        return min(self._queue, key=lambda item: item.request.submitted_at)


def queued_case(case: str, names: list[str], resident: str) -> list[dict[str, Any]]:
    others = [name for name in names if name != resident]
    if case == "resident-last":
        sequence = [(name, 0) for name in others] + [(resident, 0)]
    elif case == "resident-first":
        sequence = [(resident, 0)] + [(name, 0) for name in others]
    elif case == "priority-override":
        sequence = [(others[0], 1)] + [(name, 0) for name in others[1:]] + [(resident, 0)]
    elif case == "hot-model-reuse":
        sequence = [(others[0], 0), (others[1], 0), (others[0], 0)]
        sequence.extend((name, 0) for name in others[2:])
        sequence.append((resident, 0))
    else:
        raise ValueError(f"Unknown queue case {case!r}")
    return [{"request_index": index, "model": name, "priority": priority}
            for index, (name, priority) in enumerate(sequence)]


def summarize(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    if not ordered:
        return {"count": 0, "mean_ms": 0, "p50_ms": 0, "p95_ms": 0, "min_ms": 0, "max_ms": 0}
    def percentile(p: float) -> float:
        position = (len(ordered) - 1) * p
        lower, upper = int(position), min(len(ordered) - 1, int(position + 0.999999))
        return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)
    return {"count": len(ordered), "mean_ms": sum(ordered) / len(ordered) * 1000,
            "p50_ms": percentile(.5) * 1000, "p95_ms": percentile(.95) * 1000,
            "min_ms": ordered[0] * 1000, "max_ms": ordered[-1] * 1000}


async def wait_for_socket(path: Path, server_task: asyncio.Task) -> None:
    for _ in range(30000):
        if path.exists():
            return
        if server_task.done():
            await server_task
        await asyncio.sleep(.01)
    raise TimeoutError("benchmark service did not create its Unix socket")


async def run_trial(models: list[Any], memory_budget: int, resident: str,
                    policy: str, scenario: str, args: argparse.Namespace, repetition: int) -> dict[str, Any]:
    config_path = args.config or default_paths()[0]
    backend = LocalRuntimeBackend(models, log_dir=args.output_dir / "runtime-logs")
    backend.memory_budget_bytes = memory_budget
    pipeline = FIFOPipeline(backend) if policy == "fifo" else InferencePipeline(backend)
    directory = tempfile.TemporaryDirectory(prefix="gpu-pipeline-locality-")
    socket_path = Path(directory.name) / "service.sock"
    server_task = asyncio.create_task(PipelineService(pipeline, socket_path).serve_forever())
    try:
        await wait_for_socket(socket_path, server_task)
        client = InferenceClient(socket_path, client_name=f"scheduler-locality-{policy}")

        def make_context(model: Any, units: int, tag: str) -> dict[str, Any]:
            task = getattr(model, "task", "chat")
            prompt = args.prompt + " " + tag
            if task == "chat":
                return {"messages": [{"role": "user", "content": prompt}],
                        "options": {"temperature": 0, "max_tokens": units}}
            char_target = max(80, units * 4)
            base = prompt + " "
            text = (base * (char_target // len(base) + 1))[:char_target]
            if task == "embedding":
                return {"input": text}
            if task == "ltx-encoder":
                return {"input": text, "max_length": min(1024, max(32, units))}
            if task == "rerank":
                per_document = max(40, char_target // (args.rerank_candidates + 1))
                documents = []
                for index in range(args.rerank_candidates):
                    piece = f"Candidate {index}. " + prompt
                    documents.append((piece + " ") * (per_document // len(piece) + 1))
                return {"query": prompt, "documents": [document[:per_document] for document in documents]}
            raise ValueError(f"Unsupported benchmark task {task!r} for {model.name}")

        model_by_name = {model.name: model for model in models}
        async def infer(model_name: str, units: int, prompt_tag: str) -> dict[str, Any]:
            model = model_by_name[model_name]
            return await client.infer(model_name, make_context(model, units, prompt_tag))

        learned_load_seconds: dict[str, float] = {}
        for model in models:
            print(f"[locality] {policy} run {repetition}: calibrating load/inference for {model.name}",
                  file=sys.stderr, flush=True)
            result = await infer(model.name, args.calibration_tokens, f"calibration model {model.name}")
            if result.get("status") != "succeeded":
                raise RuntimeError(f"calibration failed for {model.name}: {result.get('error')}")
            learned_load_seconds[model.name] = float(result.get("model_load_seconds", 0))

        if models[-1].name != resident:
            result = await infer(resident, args.calibration_tokens, "set final resident model")
            if result.get("status") != "succeeded":
                raise RuntimeError(f"could not make {resident} resident")

        queued = queued_case(scenario, [model.name for model in models], resident)
        # Begin a long request on the already-resident model. While it is
        # executing, place three different nonresident models before a later
        # request for the resident model in FIFO arrival order.
        anchor = await client.submit(resident, make_context(model_by_name[resident], args.anchor_tokens,
                                                             "anchor inference"))
        for _ in range(3000):
            state = await client.get(anchor.request_id)
            if state.get("status") == "running":
                break
            await asyncio.sleep(.005)
        else:
            raise TimeoutError("anchor inference did not enter running state")

        queue_burst_started = time.perf_counter()
        queued_handles = []
        submitted_at: dict[str, float] = {}
        for item in queued:
            name = item["model"]
            handle = await client.submit(name, make_context(model_by_name[name], args.queued_tokens,
                                                             f"queued inference {item['request_index'] + 1}"),
                                          priority=item["priority"])
            queued_handles.append((item, handle))
            submitted_at[handle.request_id] = time.perf_counter()

        for _ in range(3000):
            status = await client.status()
            if status.get("queued", 0) >= len(queued_handles):
                break
            await asyncio.sleep(.005)
        else:
            raise TimeoutError(f"{len(queued_handles)} requests did not reach the scheduler queue")

        async def collect(item: dict[str, Any], handle) -> tuple[float, dict[str, Any], dict[str, Any]]:
            result = await handle.result()
            return time.perf_counter(), item, result

        anchor_task = asyncio.create_task(anchor.result())
        completed = await asyncio.gather(*(collect(item, handle) for item, handle in queued_handles))
        await anchor_task
        completed.sort(key=lambda item: item[0])
        dispatched = []
        for order, (finished_at, queued_item, result) in enumerate(completed, start=1):
            name = queued_item["model"]
            if result.get("status") != "succeeded":
                raise RuntimeError(f"queued inference for {name} failed: {result.get('error')}")
            dispatched.append({
                "dispatch_position": order,
                "model": name,
                "request_index": queued_item["request_index"],
                "requested_position": queued_item["request_index"] + 1,
                "priority": queued_item["priority"],
                "queue_ms": float(result.get("queued_seconds", 0)) * 1000,
                "model_load_ms": float(result.get("model_load_seconds", 0)) * 1000,
                "inference_ms": float(result.get("inference_seconds", 0)) * 1000,
                "total_ms": float(result.get("total_seconds", result.get("execution_seconds", 0))) * 1000,
                "input_tokens": result.get("input_tokens"),
                "output_tokens": result.get("output_tokens"),
                "output_characters": len(str(result.get("output") or "")),
                "token_count_source": result.get("token_count_source"),
                "wall_ms": (finished_at - submitted_at[queued_handles[queued_item["request_index"]][1].request_id]) * 1000,
            })
        switch_seconds = sum(item["model_load_ms"] for item in dispatched) / 1000
        queue_burst_elapsed = time.perf_counter() - queue_burst_started
        resident_position = next((item["dispatch_position"] for item in dispatched if item["model"] == resident), None)
        queue_stats = summarize([item["queue_ms"] / 1000 for item in dispatched])
        result = {
            "policy": policy,
            "scenario": scenario,
            "repetition": repetition,
            "resident_model": resident,
            "submitted_order": [{"model": item["model"], "priority": item["priority"]} for item in queued],
            "dispatch_order": [item["model"] for item in dispatched],
            "resident_request_requested_position": next(
                item["requested_position"] for item in dispatched if item["model"] == resident
            ),
            "resident_request_dispatch_position": resident_position,
            "resident_request_reordered_earlier": resident_position == 1,
            "queued_items": dispatched,
            "switch_load_count": sum(item["model_load_ms"] > 1 for item in dispatched),
            "switch_load_seconds": switch_seconds,
            "learned_model_load_seconds": learned_load_seconds,
            "queue_latency": queue_stats,
            "queue_latency_mean_ms": queue_stats["mean_ms"],
            "wall_latency": summarize([item["wall_ms"] / 1000 for item in dispatched]),
            "inference_latency": summarize([item["inference_ms"] / 1000 for item in dispatched]),
            "output_tokens": sum(int(item["output_tokens"] or 0) for item in dispatched),
            "input_tokens": sum(int(item["input_tokens"] or 0) for item in dispatched),
            "output_token_rate": (sum(int(item["output_tokens"] or 0) for item in dispatched)
                                  / (sum(item["inference_ms"] for item in dispatched) / 1000)
                                  if sum(item["inference_ms"] for item in dispatched) else None),
            "input_token_rate": (sum(int(item["input_tokens"] or 0) for item in dispatched)
                                 / (sum(item["inference_ms"] for item in dispatched) / 1000)
                                 if sum(item["inference_ms"] for item in dispatched) else None),
            "queue_burst_elapsed_seconds": queue_burst_elapsed,
        }
        print(f"[locality] {policy} run {repetition} {scenario}: requested "
              f"{[item['model'] for item in queued]}, "
              f"dispatched {result['dispatch_order']}, loads {result['switch_load_count']} "
              f"({switch_seconds:.2f}s), resident request position {resident_position}/{len(queued)}",
              file=sys.stderr, flush=True)
        return result
    finally:
        server_task.cancel()
        try:
            await server_task
        except asyncio.CancelledError:
            pass
        directory.cleanup()


async def run_benchmark(args: argparse.Namespace) -> dict[str, Any]:
    config_path = args.config or default_paths()[0]
    all_models, memory_budget = load_runtime_config(config_path)
    names = [name.strip() for name in args.models.split(",") if name.strip()]
    if len(names) != 6 or len(set(names)) != 6:
        raise ValueError("exactly six distinct model names are required via --models")
    lookup = {model.name: model for model in all_models}
    missing = [name for name in names if name not in lookup]
    if missing:
        raise ValueError(f"not configured in {config_path}: {', '.join(missing)}. Add all six models to the selected catalog.")
    models = [lookup[name] for name in names]
    for model in models:
        if not Path(model.path).expanduser().exists():
            raise FileNotFoundError(f"Model path for {model.name} does not exist: {model.path}")
        if model.runtime == "llama.cpp" and not shutil.which(os.environ.get("LLAMA_SERVER", "llama-server")):
            raise FileNotFoundError("llama-server executable is unavailable")
        mlx_override = os.environ.get("MLX_LM_SERVER")
        mlx_executable = shutil.which(mlx_override) if mlx_override else shutil.which("mlx_lm.server")
        if model.runtime == "mlx" and getattr(model, "task", "chat") == "ltx-encoder":
            encoder_python = os.environ.get("MLX_LTX_ENCODER_PYTHON", sys.executable)
            if not Path(encoder_python).is_file():
                raise FileNotFoundError(f"LTX encoder Python executable is unavailable: {encoder_python}")
        elif model.runtime == "mlx" and not (mlx_executable
                                            or (mlx_override and Path(mlx_override).is_file())
                                            ):
            raise FileNotFoundError("mlx_lm.server is unavailable. Install mlx-lm or set MLX_LM_SERVER.")
        if getattr(model, "task", "chat") not in ("chat", "embedding", "rerank", "ltx-encoder"):
            raise ValueError(f"Unsupported task {model.task!r} for {model.name}")
    resident = args.resident_model or names[0]
    if resident not in names:
        raise ValueError("--resident-model must be one of the six --models")
    policies = []
    total_trials = args.repetitions * 4 * 2
    started = time.perf_counter()
    for repetition in range(1, args.repetitions + 1):
        for scenario_index, scenario in enumerate(("resident-last", "resident-first",
                                                    "priority-override", "hot-model-reuse")):
            # Alternate pair order to reduce systematic first/second-run cache bias.
            order = ["locality", "fifo"] if (repetition + scenario_index) % 2 else ["fifo", "locality"]
            for policy in order:
                trial = await run_trial(models, memory_budget, resident, policy, scenario, args, repetition)
                policies.append(trial)
                elapsed = time.perf_counter() - started
                remaining = total_trials - len(policies)
                eta_seconds = elapsed / len(policies) * remaining
                print(f"[locality] progress {len(policies)}/{total_trials} trials, "
                      f"elapsed {elapsed:.0f}s, ETA ~{math.ceil(eta_seconds)}s, "
                      f"{policy}/{scenario} switches={trial['switch_load_count']} "
                      f"load={trial['switch_load_seconds']:.2f}s "
                      f"resident dispatch position={trial['resident_request_dispatch_position']}",
                      file=sys.stderr, flush=True)
    locality_runs = [item for item in policies if item["policy"] == "locality"]
    fifo_runs = [item for item in policies if item["policy"] == "fifo"]
    all_items = [item for trial in policies for item in trial["queued_items"]]
    all_wall = [item["wall_ms"] / 1000 for item in all_items]
    all_queue = [item["queue_ms"] / 1000 for item in all_items]
    all_inference = [item["inference_ms"] / 1000 for item in all_items]
    def mean(runs: list[dict[str, Any]], key: str) -> float:
        return sum(float(item[key]) for item in runs) / len(runs) if runs else 0.0
    locality_saved = mean(fifo_runs, "switch_load_seconds") - mean(locality_runs, "switch_load_seconds")
    case_summaries = []
    for scenario in ("resident-last", "resident-first", "priority-override", "hot-model-reuse"):
        locality_case = [item for item in locality_runs if item["scenario"] == scenario]
        fifo_case = [item for item in fifo_runs if item["scenario"] == scenario]
        case_summaries.append({
            "scenario": scenario,
            "locality_resident_first_rate": (sum(item["resident_request_dispatch_position"] == 1 for item in locality_case)
                                              / len(locality_case)) if locality_case else 0,
            "fifo_resident_first_rate": (sum(item["resident_request_dispatch_position"] == 1 for item in fifo_case)
                                          / len(fifo_case)) if fifo_case else 0,
            "mean_switch_load_seconds_saved": mean(fifo_case, "switch_load_seconds") - mean(locality_case, "switch_load_seconds"),
            "mean_queue_latency_ms_locality": mean(locality_case, "queue_latency_mean_ms"),
            "mean_queue_latency_ms_fifo": mean(fifo_case, "queue_latency_mean_ms"),
            "locality_dispatch_orders": [item["dispatch_order"] for item in locality_case],
            "fifo_dispatch_orders": [item["dispatch_order"] for item in fifo_case],
        })
    return {
        "benchmark": "gpu-pipeline-scheduler-locality",
        "mode": "scheduler-locality",
        "model": ", ".join(names),
        "runtime": "multiple",
        "config_path": str(config_path.expanduser()),
        "models": [{"name": model.name, "runtime": model.runtime,
                    "task": getattr(model, "task", "chat"), "path": model.path} for model in models],
        "resident_model": resident,
        "iterations": len(all_items),
        "repetitions": args.repetitions,
        "anchor_tokens": args.anchor_tokens,
        "queued_tokens": args.queued_tokens,
        "queue_arrival_order": [name for name in names if name != resident] + [resident],
        "policy_results": policies,
        "steady_state_wall_latency": summarize(all_wall),
        "queue_latency": summarize(all_queue),
        "execution_latency": summarize(all_inference),
        "output_tokens_per_second": sum(int(item["output_tokens"] or 0) for item in all_items)
                                    / (sum(item["inference_ms"] for item in all_items) / 1000)
                                    if sum(item["inference_ms"] for item in all_items) else None,
        "input_tokens_per_second": sum(int(item["input_tokens"] or 0) for item in all_items)
                                   / (sum(item["inference_ms"] for item in all_items) / 1000)
                                   if sum(item["inference_ms"] for item in all_items) else None,
        "input_tokens_per_second": sum(int(item["input_tokens"] or 0) for item in all_items)
                                   / (sum(item["inference_ms"] for item in all_items) / 1000)
                                   if sum(item["inference_ms"] for item in all_items) else None,
        "completed_requests_per_second": len(all_items) / sum(
            trial["queue_burst_elapsed_seconds"] for trial in policies
        ) if policies else 0,
        "output_characters_per_second": sum(item["output_characters"] for item in all_items) / sum(
            trial["queue_burst_elapsed_seconds"] for trial in policies
        ) if policies else 0,
        "summary": {
            "locality_resident_first_runs": sum(item["resident_request_reordered_earlier"] for item in locality_runs),
            "locality_runs": len(locality_runs),
            "fifo_resident_first_runs": sum(item["resident_request_reordered_earlier"] for item in fifo_runs),
            "fifo_runs": len(fifo_runs),
            "mean_switch_load_seconds_locality": mean(locality_runs, "switch_load_seconds"),
            "mean_switch_load_seconds_fifo": mean(fifo_runs, "switch_load_seconds"),
            "mean_switch_load_seconds_saved": locality_saved,
            "mean_output_tokens_per_second_locality": mean(locality_runs, "output_token_rate"),
            "mean_output_tokens_per_second_fifo": mean(fifo_runs, "output_token_rate"),
            "mean_input_tokens_per_second_locality": mean(locality_runs, "input_token_rate"),
            "mean_input_tokens_per_second_fifo": mean(fifo_runs, "input_token_rate"),
            "mean_queue_latency_ms_locality": mean(locality_runs, "queue_latency_mean_ms"),
            "mean_queue_latency_ms_fifo": mean(fifo_runs, "queue_latency_mean_ms"),
            "by_scenario": case_summaries,
        },
        "notes": "Real inference locality comparison. FIFO is a benchmark control. GPU token rates are sensitive to other active processes.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="service config path")
    parser.add_argument("--models", required=True, help="exactly six comma-separated configured model names")
    parser.add_argument("--resident-model", help="which model is warm/resident; defaults to the first model")
    parser.add_argument("--repetitions", type=int, default=1, help="paired FIFO/locality trials per queue case")
    parser.add_argument("--calibration-tokens", type=int, default=16)
    parser.add_argument("--anchor-tokens", type=int, default=512)
    parser.add_argument("--queued-tokens", type=int, default=128)
    parser.add_argument("--rerank-candidates", type=int, default=5)
    parser.add_argument("--prompt", default="Explain the trade-offs in GPU inference scheduling, request latency, model switching, and memory residency.")
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parent / "results")
    args = parser.parse_args()
    if min(args.repetitions, args.calibration_tokens, args.anchor_tokens, args.queued_tokens,
           args.rerank_candidates) < 1:
        parser.error("repetitions, token budgets, and rerank candidate count must be positive")
    try:
        result = asyncio.run(run_benchmark(args))
    except Exception as exc:
        parser.exit(2, f"scheduler locality benchmark failed: {type(exc).__name__}: {exc}\n")
    history = args.output_dir / "history.json"
    report = args.output_dir / "index.html"
    recorded = append_run(history, result)
    render_html(load_history(history), report)
    print(json.dumps({**recorded, "history_file": str(history), "html_report": str(report)}, indent=2))


if __name__ == "__main__":
    main()
