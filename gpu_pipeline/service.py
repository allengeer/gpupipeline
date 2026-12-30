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


def _result_dict(result: RequestResult) -> dict[str, Any]:
    data = asdict(result)
    data["status"] = result.status.value
    return data


class PipelineService:
    """Per-user Unix-socket service for multiple local client applications."""

    def __init__(self, pipeline: InferencePipeline, socket_path: str | Path):
        self.pipeline = pipeline
        self.socket_path = Path(socket_path).expanduser()
        self.jobs: dict[str, _Job] = {}
        self._server: asyncio.AbstractServer | None = None
        self._lock = asyncio.Lock()
        self._closing = False

    async def serve_forever(self) -> None:
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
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
            self._handle, path=str(self.socket_path), limit=MAX_MESSAGE_BYTES
        )
        os.chmod(self.socket_path, 0o600)
        await self.pipeline.start()
        try:
            async with self._server:
                await self._server.serve_forever()
        finally:
            self._closing = True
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
            elif op == "models":
                await self._send(writer, {"models": [
                    {"name": name, "runtime": cfg.runtime, "path": cfg.path,
                     "task": getattr(cfg, "task", "chat"), "modalities": list(getattr(cfg, "modalities", ("text",))),
                     "memory_bytes": cfg.memory_bytes, "context_size": cfg.context_size}
                    for name, cfg in self.pipeline.backend.models.items()
                ]})
            elif op == "status":
                model_specs = self.pipeline.backend.models
                await self._send(writer, {
                    "queued": self.pipeline.queued_count,
                    "resident_models": list(self.pipeline.resident_models),
                    "jobs": len(self.jobs),
                    "memory_budget_bytes": self.pipeline.backend.memory_budget_bytes,
                    "active_model": self.pipeline.active_model,
                    "loading_model": self.pipeline.loading_model,
                    "models": [
                        {"name": name, "runtime": spec.runtime, "path": spec.path,
                         "task": getattr(spec, "task", "chat"), "modalities": list(getattr(spec, "modalities", ("text",))),
                         "memory_bytes": spec.memory_bytes, "context_size": spec.context_size}
                        for name, spec in model_specs.items()
                    ],
                    "queue": [
                        {"request_id": job.request_id, "model": job.model, "status": job.status}
                        for job in self.jobs.values() if job.status == RequestStatus.QUEUED.value
                    ],
                })
            elif op == "submit":
                await self._submit(message, writer)
            elif op in ("get", "wait"):
                await self._get(message, writer, wait=(op == "wait"))
            else:
                raise ValueError("op must be ping, models, status, submit, get, or wait")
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

    async def _submit(self, message: dict[str, Any], writer: asyncio.StreamWriter) -> None:
        model = message.get("model")
        if not isinstance(model, str) or not model:
            raise ValueError("submit requires a model name")
        self.pipeline.backend.model_spec(model)
        context = message.get("context")
        if context is None:
            raise ValueError("submit requires context")
        request_id = str(message.get("request_id") or uuid.uuid4())
        req = InferenceRequest(model=model, context=context, request_id=request_id,
                               priority=int(message.get("priority", 0)),
                               metadata={"client": str(message.get("client", "unknown"))})
        job = _Job(request_id, model, RequestStatus.QUEUED.value, time.monotonic())
        async with self._lock:
            if request_id in self.jobs:
                raise ValueError(f"duplicate request_id {request_id!r}")
            self.jobs[request_id] = job
        job.task = asyncio.create_task(self._execute(job, req), name=f"inference-{request_id}")
        await self._send(writer, {"event": "accepted", "request_id": request_id})
        # Keep this connection open for completion notification. If it disconnects,
        # the task continues and clients can reconnect with op=wait or op=get.
        try:
            result = await asyncio.shield(job.task)
            await self._send(writer, {"event": "completed", "result": _result_dict(result)})
        except (ConnectionError, BrokenPipeError, asyncio.CancelledError):
            pass

    async def _execute(self, job: _Job, request: InferenceRequest) -> RequestResult:
        try:
            result = await self.pipeline.submit(
                request, on_started=lambda: setattr(job, "status", RequestStatus.RUNNING.value)
            )
        except Exception as exc:
            result = RequestResult(request.request_id or job.request_id, RequestStatus.FAILED,
                                   error=f"{type(exc).__name__}: {exc}", model=request.model)
        job.result = result
        job.status = result.status.value
        return result

    async def _get(self, message: dict[str, Any], writer: asyncio.StreamWriter, *, wait: bool) -> None:
        request_id = str(message.get("request_id", ""))
        job = self.jobs.get(request_id)
        if job is None:
            await self._send(writer, {"error": "unknown request_id"})
            return
        if wait and job.task is not None:
            await asyncio.shield(job.task)
        await self._send(writer, {
            "request_id": job.request_id,
            "model": job.model,
            "status": job.status,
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
    pipeline = InferencePipeline(backend)
    service = PipelineService(pipeline, socket_path)
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    task = asyncio.create_task(service.serve_forever())
    await stop.wait()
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
    parser.add_argument("command", choices=("serve", "init-config"))
    parser.add_argument("--config", type=Path, default=default_config)
    parser.add_argument("--socket", type=Path, default=default_socket)
    args = parser.parse_args()
    if args.command == "init-config":
        if args.config.exists():
            parser.error(f"refusing to overwrite existing config {args.config}")
        _write_example_config(args.config)
        print(f"Wrote {args.config}. Review model paths and memory estimates before serving.")
    else:
        if not args.config.is_file():
            parser.error(f"missing config {args.config}. Run gpu-pipeline init-config first.")
        asyncio.run(run_service(args.config, args.socket))
