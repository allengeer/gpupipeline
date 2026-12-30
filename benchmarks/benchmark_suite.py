#!/usr/bin/env python3
"""Run a repeatable real-inference workload matrix against configured models."""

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


def stats(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    if not ordered:
        return {"count": 0, "mean_ms": 0, "p50_ms": 0, "p95_ms": 0, "min_ms": 0, "max_ms": 0}
    def percentile(fraction: float) -> float:
        position = (len(ordered) - 1) * fraction
        lower = math.floor(position)
        upper = math.ceil(position)
        return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)
    return {
        "count": len(values),
        "mean_ms": sum(values) / len(values) * 1000,
        "p50_ms": percentile(0.50) * 1000,
        "p95_ms": percentile(0.95) * 1000,
        "min_ms": ordered[0] * 1000,
        "max_ms": ordered[-1] * 1000,
    }


def make_prompt(base: str, characters: int) -> str:
    text = (base.strip() + " ")
    return (text * (characters // len(text) + 1))[:characters]


async def run_model(model: Any, args: argparse.Namespace, memory_budget: int) -> dict[str, Any]:
    config_path = args.config or default_paths()[0]
    backend = LocalRuntimeBackend([model], log_dir=args.output_dir / "runtime-logs")
    backend.memory_budget_bytes = memory_budget
    pipeline = InferencePipeline(backend)
    service_directory = tempfile.TemporaryDirectory(prefix="gpu-pipeline-suite-")
    socket_path = Path(service_directory.name) / "service.sock"
    service = PipelineService(pipeline, socket_path)
    server_task = asyncio.create_task(service.serve_forever())
    try:
        for _ in range(30000):
            if socket_path.exists():
                break
            if server_task.done():
                await server_task
            await asyncio.sleep(0.01)
        else:
            raise TimeoutError("benchmark service did not create its Unix socket")

        client = InferenceClient(socket_path, client_name="gpu-pipeline-benchmark-suite")

        def make_context(prompt: str, budget: int) -> dict[str, Any]:
            task = getattr(model, "task", "chat")
            if task == "chat":
                return {"messages": [{"role": "user", "content": prompt}],
                        "options": {"temperature": 0, "max_tokens": budget}}
            target_chars = max(80, budget * 4)
            repeated = (prompt + " ")
            text = (repeated * (target_chars // len(repeated) + 1))[:target_chars]
            if task == "embedding":
                return {"input": text}
            if task == "ltx-encoder":
                return {"input": text, "max_length": min(1024, max(32, budget))}
            if task == "rerank":
                per_document = max(40, target_chars // (args.rerank_candidates + 1))
                documents = []
                for index in range(args.rerank_candidates):
                    piece = f"Candidate {index}. {prompt} "
                    documents.append((piece * (per_document // len(piece) + 1))[:per_document])
                return {"query": prompt, "documents": documents}
            raise ValueError(f"Unsupported benchmark task {task!r} for {model.name}")

        async def request(prompt: str, budget: int) -> tuple[float, dict[str, Any]]:
            started = time.perf_counter()
            result = await client.infer(model.name, make_context(prompt, budget))
            return time.perf_counter() - started, result

        total_cases = len(args.prompt_chars) * len(args.max_tokens) * len(args.concurrency)
        total_calls = 1 + sum((args.warmup + args.repetitions) * concurrency
                              for _prompt in args.prompt_chars
                              for _budget in args.max_tokens
                              for concurrency in args.concurrency)
        total_measured = sum(args.repetitions * concurrency
                             for _prompt in args.prompt_chars
                             for _budget in args.max_tokens
                             for concurrency in args.concurrency)
        total_output_budget = args.max_tokens[0] + sum(
            (args.warmup + args.repetitions) * concurrency * budget
            for _prompt in args.prompt_chars
            for budget in args.max_tokens
            for concurrency in args.concurrency
        )
        print(f"[benchmark] {model.name}: starting cold request. Planned {total_cases} matrix cases, "
              f"{total_measured} measured requests, {total_calls} requests including warm-up/cold.",
              file=sys.stderr, flush=True)

        # Capture cold load once per model. This includes process startup and
        # initial model load, which are reported apart from matrix measurements.
        cold_wall, cold_result = await request(make_prompt(args.base_prompt, args.prompt_chars[0]), args.max_tokens[0])
        if cold_result.get("status") != "succeeded":
            raise RuntimeError(f"cold start failed: {cold_result.get('error')}")
        calls_done = 0
        observed_output_tokens = int(cold_result.get("output_tokens") or 0)
        observed_inference_seconds = float(cold_result.get("inference_seconds", 0))
        observed_measured_wall: list[float] = []
        observed_measured_queue: list[float] = []
        observed_measured_tokens = 0
        run_clock = time.perf_counter()

        def report_progress(case_index: int, label: str, phase: str,
                            newly_done: list[tuple[float, dict[str, Any]]] | None = None,
                            *, measured: bool = False) -> None:
            nonlocal calls_done, observed_output_tokens, observed_inference_seconds, observed_measured_tokens
            for elapsed, result in newly_done or []:
                calls_done += 1
                if measured:
                    observed_measured_wall.append(elapsed)
                    observed_measured_queue.append(float(result.get("queued_seconds", 0)))
                token_count = result.get("output_tokens")
                if token_count is not None:
                    observed_output_tokens += int(token_count)
                    observed_measured_tokens += int(token_count)
                observed_inference_seconds += float(result.get("inference_seconds", 0))
            if newly_done is None:
                calls_done += 1
            elapsed_total = time.perf_counter() - run_clock
            remaining_budget = max(0, total_output_budget - observed_output_tokens)
            token_rate = observed_output_tokens / observed_inference_seconds if observed_inference_seconds else 0
            if token_rate:
                eta_seconds = remaining_budget / token_rate
            elif calls_done > 0:
                eta_seconds = max(0, total_calls - calls_done) * (elapsed_total / calls_done)
            else:
                eta_seconds = 0
            eta_label = "<1s" if eta_seconds < 1 else f"{math.ceil(eta_seconds)}s"
            measured_count = len(observed_measured_wall)
            mean_wall_ms = sum(observed_measured_wall) / measured_count * 1000 if measured_count else 0
            p95_wall_ms = stats(observed_measured_wall)["p95_ms"] if measured_count else 0
            queue_p95_ms = stats(observed_measured_queue)["p95_ms"] if measured_count else 0
            print(f"[benchmark] {model.name} case {case_index}/{total_cases} {label} {phase} | "
                  f"calls {calls_done}/{total_calls}, measured {measured_count}/{total_measured}, "
                  f"elapsed {elapsed_total:.0f}s, ETA ~{eta_label} | "
                  f"scores so far wall mean/p95 {mean_wall_ms:.1f}/{p95_wall_ms:.1f}ms, "
                  f"queue p95 {queue_p95_ms:.1f}ms, output {token_rate:.1f} tok/s",
                  file=sys.stderr, flush=True)
        report_progress(0, "", "cold startup complete")
        cold = {
            "wall_ms": cold_wall * 1000,
            "queue_ms": cold_result.get("queued_seconds", 0) * 1000,
            "model_load_ms": cold_result.get("model_load_seconds", 0) * 1000,
            "inference_ms": cold_result.get("inference_seconds", 0) * 1000,
            "execution_ms": cold_result.get("execution_seconds", 0) * 1000,
            "output_characters": len(str(cold_result.get("output") or "")),
            "input_tokens": cold_result.get("input_tokens"),
            "output_tokens": cold_result.get("output_tokens"),
            "includes_runtime_startup_and_model_load": True,
        }

        cases: list[dict[str, Any]] = []
        all_wall: list[float] = []
        all_queue: list[float] = []
        all_execution: list[float] = []
        all_inference_seconds = 0.0
        all_output_chars = 0
        all_output_tokens = 0
        all_input_tokens = 0
        token_counted_requests = 0
        suite_started = time.perf_counter()
        case_index = 0
        for prompt_chars in args.prompt_chars:
            prompt = make_prompt(args.base_prompt, prompt_chars)
            for max_tokens in args.max_tokens:
                for concurrency in args.concurrency:
                    case_index += 1
                    case_label = f"prompt={prompt_chars} chars budget={max_tokens} concurrency={concurrency}"
                    print(f"[benchmark] {model.name} case {case_index}/{total_cases} {case_label} starting",
                          file=sys.stderr, flush=True)
                    for _ in range(args.warmup):
                        warm = await asyncio.gather(*(request(prompt, max_tokens) for _ in range(concurrency)))
                        if any(result.get("status") != "succeeded" for _, result in warm):
                            raise RuntimeError(f"warm-up failed for {prompt_chars}/{max_tokens}/{concurrency}")
                        report_progress(case_index, case_label, "warm-up complete", warm)

                    walls: list[float] = []
                    queues: list[float] = []
                    executions: list[float] = []
                    outputs: list[int] = []
                    output_tokens: list[int] = []
                    input_tokens: list[int] = []
                    model_loads: list[float] = []
                    inference_times: list[float] = []
                    token_sources: set[str] = set()
                    case_started = time.perf_counter()
                    for repetition in range(1, args.repetitions + 1):
                        batch = await asyncio.gather(*(request(prompt, max_tokens) for _ in range(concurrency)))
                        for elapsed, result in batch:
                            if result.get("status") != "succeeded":
                                raise RuntimeError(f"inference failed in case {prompt_chars}/{max_tokens}/{concurrency}: {result}")
                            walls.append(elapsed)
                            queues.append(float(result.get("queued_seconds", 0)))
                            executions.append(float(result.get("execution_seconds", 0)))
                            outputs.append(len(str(result.get("output") or "")))
                            model_loads.append(float(result.get("model_load_seconds", 0)))
                            inference_times.append(float(result.get("inference_seconds", 0)))
                            if result.get("output_tokens") is not None:
                                output_tokens.append(int(result["output_tokens"]))
                                token_counted_requests += 1
                                if result.get("token_count_source"):
                                    token_sources.add(str(result["token_count_source"]))
                            if result.get("input_tokens") is not None:
                                input_tokens.append(int(result["input_tokens"]))
                        report_progress(case_index, case_label,
                                        f"measured batch {repetition}/{args.repetitions} complete", batch,
                                        measured=True)
                    case_elapsed = time.perf_counter() - case_started
                    all_wall.extend(walls)
                    all_queue.extend(queues)
                    all_execution.extend(executions)
                    all_inference_seconds += sum(inference_times)
                    all_output_chars += sum(outputs)
                    all_output_tokens += sum(output_tokens)
                    all_input_tokens += sum(input_tokens)
                    cases.append({
                        "prompt_characters": prompt_chars,
                        "max_tokens": max_tokens,
                        "concurrency": concurrency,
                        "repetitions": args.repetitions,
                        "requests": len(walls),
                        "wall_latency": stats(walls),
                        "queue_latency": stats(queues),
                        "execution_latency": stats(executions),
                        "model_load_latency": stats(model_loads),
                        "inference_latency": stats(inference_times),
                        "output_characters_mean": sum(outputs) / len(outputs),
                        "input_tokens_mean": sum(input_tokens) / len(input_tokens) if input_tokens else None,
                        "input_tokens_per_second": sum(input_tokens) / sum(inference_times) if input_tokens and sum(inference_times) else None,
                        "output_tokens_mean": sum(output_tokens) / len(output_tokens) if output_tokens else None,
                        "output_token_rate": sum(output_tokens) / sum(inference_times) if output_tokens and sum(inference_times) else None,
                        "token_count_sources": sorted(token_sources),
                        "requests_per_second": len(walls) / case_elapsed if case_elapsed else 0,
                        "output_characters_per_second": sum(outputs) / case_elapsed if case_elapsed else 0,
                    })
                    print(f"[benchmark] {model.name} case {case_index}/{total_cases} complete | "
                          f"wall mean/p95 {stats(walls)['mean_ms']:.1f}/{stats(walls)['p95_ms']:.1f}ms, "
                          f"queue p95 {stats(queues)['p95_ms']:.1f}ms, "
                          f"output {sum(output_tokens) / sum(inference_times):.1f} tok/s"
                          if output_tokens and sum(inference_times) else
                          f"[benchmark] {model.name} case {case_index}/{total_cases} complete | token usage unavailable",
                          file=sys.stderr, flush=True)
        suite_elapsed = time.perf_counter() - suite_started
        return {
            "model": model.name,
            "runtime": model.runtime,
            "model_path": model.path,
            "cold_first_request": cold,
            "scenarios": cases,
            "requests_measured": len(all_wall),
            "steady_state_wall_latency": stats(all_wall),
            "queue_latency": stats(all_queue),
            "execution_latency": stats(all_execution),
            "output_tokens_reported": token_counted_requests,
            "output_tokens": all_output_tokens,
            "input_tokens": all_input_tokens,
            "inference_seconds_total": all_inference_seconds,
            "output_tokens_per_second": all_output_tokens / all_inference_seconds if all_output_tokens and all_inference_seconds else None,
            "completed_requests_per_second": len(all_wall) / suite_elapsed if suite_elapsed else 0,
            "output_characters_per_second": all_output_chars / suite_elapsed if suite_elapsed else 0,
            "suite_elapsed_seconds": suite_elapsed,
        }
    finally:
        server_task.cancel()
        try:
            await server_task
        except asyncio.CancelledError:
            pass
        service_directory.cleanup()


async def run_suite(args: argparse.Namespace) -> dict[str, Any]:
    config_path = args.config or default_paths()[0]
    models, memory_budget = load_runtime_config(config_path)
    if args.models == "all":
        selected = models
    else:
        requested = [name.strip() for name in args.models.split(",") if name.strip()]
        unknown = sorted(set(requested) - {model.name for model in models})
        if unknown:
            raise ValueError(f"Unknown model(s) {', '.join(unknown)} in {config_path}")
        selected = [model for model in models if model.name in requested]

    outcomes = []
    print(f"[benchmark] suite starting: {len(selected)} selected model(s), "
          f"{len(args.prompt_chars) * len(args.max_tokens) * len(args.concurrency)} cases/model, "
          f"{args.repetitions} measured batch(es) and {args.warmup} warm-up batch(es) per case.",
          file=sys.stderr, flush=True)
    for model_index, model in enumerate(selected, start=1):
        print(f"[benchmark] model {model_index}/{len(selected)}: {model.name} ({model.runtime})",
              file=sys.stderr, flush=True)
        llama_override = os.environ.get("LLAMA_SERVER")
        mlx_override = os.environ.get("MLX_LM_SERVER")
        ltx_python = os.environ.get("MLX_LTX_ENCODER_PYTHON", sys.executable)
        llama_available = bool(shutil.which(llama_override) or (llama_override and Path(llama_override).is_file())) if llama_override else bool(shutil.which("llama-server"))
        mlx_available = bool(shutil.which(mlx_override) or (mlx_override and Path(mlx_override).is_file())) if mlx_override else bool(shutil.which("mlx_lm.server"))
        if model.runtime == "llama.cpp" and not llama_available:
            outcomes.append({"model": model.name, "runtime": model.runtime, "status": "skipped", "error": "llama-server executable not found"})
            print(f"[benchmark] {model.name} skipped: llama-server executable not found",
                  file=sys.stderr, flush=True)
            continue
        if model.runtime == "mlx" and getattr(model, "task", "chat") == "ltx-encoder" and not Path(ltx_python).is_file():
            outcomes.append({"model": model.name, "runtime": model.runtime, "status": "skipped",
                             "error": f"LTX encoder Python executable not found: {ltx_python}"})
            print(f"[benchmark] {model.name} skipped: LTX encoder Python executable not found: {ltx_python}",
                  file=sys.stderr, flush=True)
            continue
        if model.runtime == "mlx" and getattr(model, "task", "chat") != "ltx-encoder" and not mlx_available:
            outcomes.append({"model": model.name, "runtime": model.runtime, "status": "skipped", "error": "mlx_lm.server executable not found"})
            print(f"[benchmark] {model.name} skipped: mlx_lm.server executable not found",
                  file=sys.stderr, flush=True)
            continue
        try:
            result = await run_model(model, args, memory_budget)
            outcomes.append({"status": "completed", **result})
        except Exception as exc:
            outcomes.append({"model": model.name, "runtime": model.runtime, "status": "failed",
                             "error": f"{type(exc).__name__}: {exc}"})
            print(f"[benchmark] {model.name} failed: {type(exc).__name__}: {exc}",
                  file=sys.stderr, flush=True)

    completed = [item for item in outcomes if item.get("status") == "completed"]
    suite_elapsed_total = sum(item.get("suite_elapsed_seconds", 0) for item in completed)
    requests_total = sum(item.get("requests_measured", 0) for item in completed)
    characters_total = sum(item.get("output_characters_per_second", 0) * item.get("suite_elapsed_seconds", 0)
                           for item in completed)
    def combined(field: str) -> dict[str, float]:
        raw = [item[field] for item in completed]
        if not raw:
            return stats([])
        # Weight mean by sample count, and report aggregate bounds using model
        # sample percentiles as a useful cross-model summary.
        count = sum(metric["count"] for metric in raw)
        mean = sum(metric["mean_ms"] * metric["count"] for metric in raw) / count
        return {"count": count, "mean_ms": mean,
                "p50_ms": sum(metric["p50_ms"] for metric in raw) / len(raw),
                "p95_ms": max(metric["p95_ms"] for metric in raw),
                "min_ms": min(metric["min_ms"] for metric in raw),
                "max_ms": max(metric["max_ms"] for metric in raw)}
    return {
        "benchmark": "gpu-pipeline-inference-suite",
        "mode": "real-runtime-suite",
        "model": ", ".join(model.name for model in selected),
        "runtime": "multiple" if len(selected) > 1 else (selected[0].runtime if selected else "none"),
        "config_path": str(config_path.expanduser()),
        "prompt_characters": args.prompt_chars,
        "max_tokens": args.max_tokens,
        "concurrency": args.concurrency,
        "warmup_iterations": args.warmup,
        "iterations": sum(item.get("requests_measured", 0) for item in completed),
        "matrix": {"models": [m.name for m in selected], "prompt_characters": args.prompt_chars,
                   "max_tokens": args.max_tokens, "concurrency": args.concurrency,
                   "repetitions": args.repetitions, "warmup_batches_per_case": args.warmup},
        "model_results": outcomes,
        "steady_state_wall_latency": combined("steady_state_wall_latency"),
        "queue_latency": combined("queue_latency"),
        "execution_latency": combined("execution_latency"),
        "completed_requests_per_second": requests_total / suite_elapsed_total if suite_elapsed_total else 0,
        "output_characters_per_second": characters_total / suite_elapsed_total if suite_elapsed_total else 0,
        "suite_elapsed_seconds": suite_elapsed_total,
        "output_tokens_per_second": (sum(item["output_tokens"] for item in completed if item.get("output_tokens_per_second") is not None)
                                     / sum(item["inference_seconds_total"] for item in completed if item.get("output_tokens_per_second") is not None)
                                     if any(item.get("output_tokens_per_second") is not None for item in completed) else None),
        "output_tokens_reported": sum(item.get("output_tokens_reported", 0) for item in completed),
        "input_tokens_per_second": (sum(item["input_tokens"] for item in completed)
                                    / sum(item["inference_seconds_total"] for item in completed)
                                    if sum(item["inference_seconds_total"] for item in completed) else None),
        "notes": "Full real-runtime matrix. Prompt size is measured in characters. Chat output and encoder input token rates use runtime usage when provided.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="runtime config (defaults to service config)")
    parser.add_argument("--models", default="first", help="first configured model, all, or comma-separated model names")
    parser.add_argument("--prompt-chars", type=int, nargs="+", default=[128, 1024, 4096])
    parser.add_argument("--max-tokens", type=int, nargs="+", default=[32, 128, 512])
    parser.add_argument("--concurrency", type=int, nargs="+", default=[1, 2, 4])
    parser.add_argument("--repetitions", type=int, default=3, help="measured batches per matrix cell")
    parser.add_argument("--warmup", type=int, default=1, help="discarded batches per matrix cell")
    parser.add_argument("--base-prompt", default="Explain how GPU inference pipelines schedule requests while controlling model memory and latency.")
    parser.add_argument("--rerank-candidates", type=int, default=5)
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parent / "results")
    args = parser.parse_args()
    if min(args.prompt_chars + args.max_tokens + args.concurrency) < 1 or args.repetitions < 1 or args.warmup < 0 or args.rerank_candidates < 1:
        parser.error("prompt sizes, token budgets, concurrency, and repetitions must be positive; warmup must be non-negative")
    if args.models == "first":
        # `first` keeps the default run practical. Use --models all for the full configured catalog.
        config_path = args.config or default_paths()[0]
        models, _ = load_runtime_config(config_path)
        if not models:
            parser.error(f"no models configured in {config_path}")
        args.models = models[0].name
    try:
        result = asyncio.run(run_suite(args))
    except Exception as exc:
        parser.exit(2, f"benchmark suite failed: {type(exc).__name__}: {exc}\n")
    history_path = args.output_dir / "history.json"
    html_path = args.output_dir / "index.html"
    recorded = append_run(history_path, result)
    render_html(load_history(history_path), html_path)
    print(json.dumps({**recorded, "history_file": str(history_path), "html_report": str(html_path)}, indent=2))


if __name__ == "__main__":
    main()
