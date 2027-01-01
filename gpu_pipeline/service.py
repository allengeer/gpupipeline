from __future__ import annotations

import asyncio
import json
import os
import signal
import socket
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .capabilities import descriptor, modalities
from .chains import Step, validate_chain
from .inputs import constraints, resolve_inputs
from .queue_store import QueueStore
from .metrics import SystemMetrics
from .pipeline import InferencePipeline, PipelineConfig
from .runtimes import LocalRuntimeBackend, load_runtime_config
from .types import InferenceRequest, RequestResult, RequestStatus

MAX_MESSAGE_BYTES = 16 * 1024 * 1024


@dataclass(slots=True)
class _Job:
    request_id: str
    model: str
    status: str
    submitted_at: float
    result: RequestResult | None = None
    task: asyncio.Task[RequestResult] | None = None
    cancel_requested: bool = False
    steps: list[dict] | None = None


def _result_dict(result: RequestResult) -> dict[str, Any]:
    data = asdict(result)
    data["status"] = result.status.value
    return data


class PipelineService:
    """Per-user Unix-socket service for multiple local client applications."""

    def __init__(self, pipeline: InferencePipeline, socket_path: str | Path, *, durable: bool = False):
        self.durable = durable
        self.store = None
        self.pipeline = pipeline
        self.socket_path = Path(socket_path).expanduser()
        self.jobs: dict[str, _Job] = {}
        self._server: asyncio.AbstractServer | None = None
        self._lock = asyncio.Lock()
        self._closing = False
        self._handoff_until = 0.0
        self._catalog_writes = 0
        self._storage_error = None

    def _models(self):
        from .sd_checkpoints import defaults
        evidence = getattr(self.pipeline.backend, "evidence", None)
        catalog = getattr(self.pipeline.backend, "loras", None)
        samples = catalog.model_samples() if hasattr(catalog, "model_samples") else {}
        return [
            dict(name=name, lora_samples=samples.get(name, {}), input_constraints=constraints(cfg), runtime=cfg.runtime, path=cfg.path,
                 task=getattr(cfg, "task", "chat"), modalities=modalities(cfg),
                 memory_bytes=cfg.memory_bytes, context_size=cfg.context_size,
                 architecture=getattr(cfg, "sd_architecture", None), family=getattr(cfg, "sd_family", None),
                 checkpoint_role=getattr(cfg, "sd_role", None), generation_defaults=defaults(cfg),
                 revision=getattr(cfg, "revision", None), result=descriptor(cfg), verification=evidence.describe(cfg) if evidence else
                 dict(state="unverified", reason="no_matching_run"))
            for name, cfg in self.pipeline.backend.models.items()
        ]

    async def serve_forever(self) -> None:
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        if self.durable:
            self.store = QueueStore(Path(str(self.socket_path) + ".sqlite3"))
        try:
            await self._serve()
        finally:
            if self.store:
                self.store.close()

    async def _serve(self):
        if self.socket_path.exists() or self.socket_path.is_socket():
            if not self.socket_path.is_socket():
                raise RuntimeError(f"Refusing to replace non-socket path {self.socket_path}")
            probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                active = probe.connect_ex(str(self.socket_path)) == 0
            finally:
                probe.close()
            if active:
                raise RuntimeError(f"GPU Pipeline is already listening at {self.socket_path}")
            self.socket_path.unlink()
        self._server = await asyncio.start_unix_server(
            self._handle, path=str(self.socket_path), limit=MAX_MESSAGE_BYTES, start_serving=False
        )
        os.chmod(self.socket_path, 0o600)
        await self.pipeline.start()
        expiry = None
        try:
            if self.store:
                await self._restore()
                expiry = asyncio.create_task(self._expire())
            async with self._server:
                try:
                    await self._server.serve_forever()
                except asyncio.CancelledError:
                    if self._storage_error:
                        raise RuntimeError("Queue persistence failed") from self._storage_error
                    raise
        finally:
            self._closing = True
            if expiry:
                expiry.cancel()
            self._server.close()
            await self._server.wait_closed()
            running = [job.task for job in self.jobs.values() if job.task and not job.task.done()]
            if running:
                await asyncio.gather(*running, return_exceptions=True)
            await self.pipeline.close(unload_models=True)
            try:
                self.socket_path.unlink()
            except FileNotFoundError:
                pass

    async def _read_message(self, reader: asyncio.StreamReader) -> dict[str, Any]:
        line = await reader.readline()
        if not line:
            raise EOFError("client closed before sending a request")
        if len(line) > MAX_MESSAGE_BYTES:
            raise ValueError("request is too large")
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError("request must be a JSON object")
        return value

    async def _send(self, writer: asyncio.StreamWriter, data: dict[str, Any]) -> None:
        writer.write(json.dumps(data, ensure_ascii=False).encode() + b"\n")
        await writer.drain()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            message = await self._read_message(reader)
            op = message.get("op")
            if op == "ping":
                await self._send(writer, {"ok": True, "service": "gpu-pipeline"})
            elif op == "prepare_update":
                async with self._lock:
                    busy = (self._closing or self._catalog_writes > 0 or self._handoff_until > time.monotonic()
                            or self.pipeline.queued_count or self.pipeline.active_model or self.pipeline.loading_model
                            or any(j.task and not j.task.done() for j in self.jobs.values()))
                    if not busy:
                        self._handoff_until = time.monotonic() + 60
                await self._send(writer, {"ready": not busy, "retryable": bool(busy)})
            elif op == "loras":
                catalog = getattr(self.pipeline.backend, "loras", None)
                if catalog is None:
                    raise ValueError("LoRA catalog unavailable")
                roots = message.get("roots", [])
                if not isinstance(roots, list) or not all(isinstance(r, str) and r for r in roots):
                    raise ValueError("roots must be a list of folders")
                writing = message.get("changes") is not None
                if writing and self._handoff_until > time.monotonic():
                    return await self._send(writer, {"error": "update in progress", "retryable": True})
                self._catalog_writes += int(writing)
                try:
                    result = await asyncio.to_thread(catalog.query, roots, message.get("changes"),
                                                     message.get("revision"))
                finally:
                    self._catalog_writes -= int(writing)
                await self._send(writer, result)
            elif op == "models":
                await self._send(writer, {"models": await asyncio.to_thread(self._models)})
            elif op == "status":
                model_specs = self.pipeline.backend.models
                await self._send(writer, {
                    **self.pipeline.measurements(),
                    "queued": self.pipeline.queued_count,
                    "resident_models": list(self.pipeline.resident_models),
                    "jobs": len(self.jobs),
                    "service_version": os.getenv("GPU_PIPELINE_RELEASE"),
                    "handoff_supported": True,
                    "memory_budget_bytes": self.pipeline.backend.memory_budget_bytes,
                    "active_model": self.pipeline.active_model,
                    "loading_model": self.pipeline.loading_model,
                    "models": [
                        {"name": name, "runtime": spec.runtime, "path": spec.path,
                         "task": getattr(spec, "task", "chat"), "modalities": modalities(spec),
                         "memory_bytes": spec.memory_bytes, "context_size": spec.context_size}
                        for name, spec in model_specs.items()
                    ],
                    "queue": [
                        {"request_id": job.request_id, "model": job.model, "status": job.status}
                        for job in self.jobs.values() if job.status == RequestStatus.QUEUED.value
                    ],
                })
            elif op in ("submit", "submit_chain"):
                await self._submit(message, writer)
            elif op in ("get", "wait", "cancel"):
                await self._get(message, writer, wait=(op != "get"))
            else:
                raise ValueError("op must be ping, loras, models, status, submit, submit_chain, cancel, get, or wait")
        except EOFError:
            pass
        except Exception as exc:
            try:
                await self._send(writer, {"error": f"{type(exc).__name__}: {exc}"})
            except (ConnectionError, BrokenPipeError):
                pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (ConnectionError, BrokenPipeError):
                pass

    async def _expire(self):
        while True:
            await asyncio.sleep(3600)
            self.store.purge()

    async def _restore(self):
        for message, progress, cancelled in self.store.pending():
            key = message["request_id"]
            model = message.get("model") or message["steps"][0]["model"]
            if cancelled:
                result = RequestResult(key, RequestStatus.CANCELLED, model=model)
            else:
                try:
                    job, req, steps = await self._prepare(message, progress)
                except (ValueError, KeyError, OSError, TypeError, RuntimeError, OverflowError) as exc:
                    result = RequestResult(key, RequestStatus.FAILED, model=model,
                                           error=str(exc), error_code="recovery_input_invalid")
                else:
                    if progress:
                        job.steps = progress
                    self._start(job, req, steps)
                    continue
            if progress:
                for step in progress:
                    if step["status"] == "pending":
                        step["status"] = "skipped"
                result.steps = progress
            self._save(result, model)

    def _save(self, result, model):
        self.store.finish(result.request_id, dict(request_id=result.request_id, model=model,
                          status=result.status.value, result=_result_dict(result)))

    async def _prepare(self, message, progress=None):
        steps = None
        if message["op"] == "submit_chain":
            if progress:
                # This chain already passed admission. Consumed input files may
                # be gone. Resolve each remaining step against its current model.
                steps = [Step(row["name"], row["model"], row.get("context", {}),
                              row.get("inputs", {})) for row in message["steps"]]
            else:
                steps = await asyncio.to_thread(validate_chain, message, self.pipeline.backend.models)
            model, context = steps[0].model, None
        else:
            model = message.get("model")
            if not isinstance(model, str) or not model:
                raise ValueError("submit requires a model name")
            self.pipeline.backend.model_spec(model)
            context = message.get("context")
            if context is None:
                raise ValueError("submit requires context")
            cfg = getattr(self.pipeline.backend, "models", {}).get(model)
            if cfg is not None:
                context = await asyncio.to_thread(resolve_inputs, cfg, context)
        # Check all adapter IDs before executing even the first stage. The worker
        # rechecks file content immediately before using each enabled adapter.
        catalog = getattr(self.pipeline.backend, "loras", None)
        if catalog:
            stages = [(s.name, s.model, s.context) for s in steps] if steps else [(model, model, context)]
            completed = {row["name"] for row in progress or [] if row["status"] == "succeeded"}
            for label, alias, settings in stages:
                if label in completed:
                    continue
                spec = self.pipeline.backend.models[alias]
                if isinstance(settings, dict) and ("loras" in settings or getattr(spec, "lora_path", None)):
                    try:
                        await asyncio.to_thread(catalog.resolve, spec, settings, verify_files=False)
                    except ValueError as exc:
                        raise ValueError(f"{label}: {exc}") from exc
        request_id = str(message.get("request_id") or uuid.uuid4())
        req = InferenceRequest(model=model, context=context, request_id=request_id,
                               priority=int(message.get("priority", 0)),
                               metadata={"client": str(message.get("client", "unknown"))})
        job = _Job(request_id, model, RequestStatus.QUEUED.value, time.monotonic())
        if steps:
            job.steps = [{"name": step.name, "model": step.model, "status": "pending"} for step in steps]
        return job, req, steps

    def _start(self, job, req, steps):
        self.jobs[job.request_id] = job
        job.task = asyncio.create_task(self._execute(job, req, steps), name=f"inference-{job.request_id}")

        if self.store:
            job.task.add_done_callback(self._check_commit)

    def _check_commit(self, task):
        # A failed checkpoint must not leave a permanently stranded job.
        # Close admission so launchd can reopen the last committed queue.
        if not task.cancelled() and task.exception():
            self._storage_error = task.exception()
            self._closing = True
            self._server.close()

    async def _submit(self, message: dict[str, Any], writer: asyncio.StreamWriter) -> None:
        job, req, steps = await self._prepare(message)
        request_id = job.request_id
        async with self._lock:
            if self._closing:
                raise RuntimeError("service stopping")
            if self._handoff_until > time.monotonic():
                return await self._send(writer, {"error": "update in progress", "retryable": True})
            if request_id in self.jobs:
                raise ValueError(f"duplicate request_id {request_id!r}")
            if self.store:
                if len(self.jobs) >= self.pipeline.config.max_queue_size:
                    raise RuntimeError("Queue full")
                self.store.accept(dict(message, request_id=request_id))
            self._start(job, req, steps)
        await self._send(writer, {"event": "accepted", "request_id": request_id})
        # Keep this connection open for completion notification. If it disconnects,
        # the task continues and clients can reconnect with op=wait or op=get.
        try:
            result = await asyncio.shield(job.task)
            await self._send(writer, {"event": "completed", "result": _result_dict(result)})
        except (ConnectionError, BrokenPipeError, asyncio.CancelledError):
            pass

    async def _run_step(self, job: _Job, request: InferenceRequest,
                        progress: dict | None = None) -> RequestResult:
        def update(status):
            job.status = status
            if progress is not None:
                progress["status"] = status

        if job.cancel_requested:
            return RequestResult(job.request_id, RequestStatus.CANCELLED, model=request.model)
        update("queued")
        try:
            return await self.pipeline.submit(
                request, on_started=lambda: update("running"), on_paused=lambda: update("queued")
            )
        except Exception as exc:
            return RequestResult(job.request_id, RequestStatus.FAILED, model=request.model,
                                 error=f"{type(exc).__name__}: {exc}")

    async def _execute(self, job: _Job, request: InferenceRequest,
                       steps: list[Step] | None) -> RequestResult:
        if steps is None:
            result = await self._run_step(job, request)
        else:
            outputs = {}
            for step, progress in zip(steps, job.steps):
                if progress["status"] == "succeeded":
                    outputs[step.name] = progress["result"]["output"]
                    continue
                job.model = step.model
                request.model = step.model
                try:
                    context = await asyncio.to_thread(step.resolve, outputs)
                    request.context = await asyncio.to_thread(
                        resolve_inputs, self.pipeline.backend.models[step.model], context)
                    result = await self._run_step(job, request, progress)
                except (KeyError, OSError, ValueError, TypeError, OverflowError, RuntimeError) as exc:
                    result = RequestResult(job.request_id, RequestStatus.FAILED, model=step.model,
                                           error=str(exc), error_code="invalid_step_input")
                progress.update(status=result.status.value, result=_result_dict(result))
                if result.status != RequestStatus.SUCCEEDED:
                    break
                if self.store and step is not steps[-1]:
                    self.store.checkpoint(job.request_id, job.steps)
                outputs[step.name] = result.output
                if job.cancel_requested and step is not steps[-1]:
                    result = RequestResult(job.request_id, RequestStatus.CANCELLED, model=step.model)
                    break
            for progress in job.steps:
                if progress["status"] == "pending":
                    progress["status"] = "skipped"
            result.steps = job.steps
            result.total_seconds = time.monotonic() - job.submitted_at
            for field in ("queued_seconds", "execution_seconds", "model_load_seconds", "inference_seconds"):
                setattr(result, field, sum(step.get("result", {}).get(field, 0) for step in job.steps))
        if self.store:
            self._save(result, job.model)
            self.jobs.pop(job.request_id)
        job.result = result
        job.status = result.status.value
        return result

    async def _get(self, message: dict[str, Any], writer: asyncio.StreamWriter, *, wait: bool) -> None:
        request_id = str(message.get("request_id", ""))
        if self._closing:
            raise RuntimeError("service stopping")
        job = self.jobs.get(request_id)
        if job is None:
            saved = self.store.lookup(request_id) if self.store else None
            await self._send(writer, saved or {"error": "unknown request_id"})
            return
        if message.get("op") == "cancel" and job.result is None:
            if self.store:
                self.store.cancel(request_id)
            job.cancel_requested = True
            self.pipeline.cancel(request_id)
        if wait and job.task is not None:
            await asyncio.shield(job.task)
        await self._send(writer, {
            "request_id": job.request_id,
            "model": job.model,
            "status": job.status,
            **({"steps": job.steps} if job.steps and not job.result else {}),
            "result": _result_dict(job.result) if job.result else None,
        })


def default_paths() -> tuple[Path, Path]:
    root = Path.home() / "Library" / "Application Support" / "GPU Pipeline"
    return root / "config.json", root / "pipeline.sock"


def _write_example_config(path: Path) -> None:
    config = {
        "memory_budget_bytes": 0,
        "models": [
            {"name": "qwen3-8b", "runtime": "llama.cpp",
             "path": "/Volumes/RAIDS/llms/Huihui-Qwen3-8B-abliterated-v2-Q4_K_M.gguf",
             "memory_bytes": 10_737_418_240, "context_size": 8192,
             "gpu_layers": 99, "max_tokens": 2048,
             "chat_template_kwargs": {"enable_thinking": False}},
            {"name": "gemma4-mlx", "runtime": "mlx",
             "path": "/Volumes/RAIDS/llms/Gemma4-12B-LTX25-Q4", "memory_bytes": 12_884_901_888,
             "context_size": 8192, "max_tokens": 2048},
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n")


async def run_service(config_path: Path, socket_path: Path) -> None:
    models, budget = load_runtime_config(config_path)
    backend = LocalRuntimeBackend(models, log_dir=config_path.parent / "logs")
    backend.memory_budget_bytes = budget
    timeout = float(json.loads(config_path.read_text()).get("pressure_timeout_seconds", 60))
    pipeline = InferencePipeline(backend, PipelineConfig(pressure_timeout_seconds=timeout),
                                 metrics=SystemMetrics())
    service = PipelineService(pipeline, socket_path, durable=True)
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    task = asyncio.create_task(service.serve_forever())
    stopping = asyncio.create_task(stop.wait())
    await asyncio.wait([task, stopping], return_when=asyncio.FIRST_COMPLETED)
    stopping.cancel()
    if service._server:
        service._server.close()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


def main() -> None:
    import argparse

    default_config, default_socket = default_paths()
    parser = argparse.ArgumentParser(prog="gpu-pipeline")
    parser.add_argument("command", choices=("serve", "init-config", "discover", "convert-sd", "doctor"))
    parser.add_argument("roots", nargs="*", type=Path, metavar="folder")
    parser.add_argument("--apply", action="store_true", help="confirm discovery additions interactively")
    parser.add_argument("--config", type=Path, default=default_config)
    parser.add_argument("--socket", type=Path, default=default_socket)
    parser.add_argument("--sd-profile", choices=["lightning"])
    parser.add_argument("--sd-family", help="confirm lineage for a single SD checkpoint")
    parser.add_argument("--converter", type=Path)
    args = parser.parse_intermixed_args()
    if args.command == "doctor":
        from .capabilities import Evidence
        models, _ = load_runtime_config(args.config.expanduser())
        report = {m.name: Evidence().describe(m) for m in models}
        print(json.dumps(report, indent=2))
        if any(r["state"] == "blocked" for r in report.values()):
            raise SystemExit(1)
        return
    if args.command == "convert-sd":
        from .sd_checkpoints import convert
        if len(args.roots) != 1:
            parser.error("choose one Diffusers folder")
        print(convert(args.roots[0], args.converter))
        return
    if args.command == "discover":
        from .discovery import discover_cli
        if not args.roots:
            parser.error("discover requires at least one model folder")
        try:
            discover_cli(args.config.expanduser(), args.roots, args.apply, args.sd_family, args.sd_profile)
        except (ValueError, OSError, EOFError) as exc:
            parser.error(str(exc))
        return
    if args.roots or args.apply:
        parser.error("folders and --apply require discover")
    if args.command == "init-config":
        if args.config.exists():
            parser.error(f"refusing to overwrite existing config {args.config}")
        _write_example_config(args.config)
        print(f"Wrote {args.config}. Review model paths and memory estimates before serving.")
    else:
        if not args.config.is_file():
            parser.error(f"missing config {args.config}. Run gpu-pipeline init-config first.")
        asyncio.run(run_service(args.config, args.socket))
