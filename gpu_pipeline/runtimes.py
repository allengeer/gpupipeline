from __future__ import annotations

import asyncio
import base64
import json
import mimetypes
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from .backend import ModelSpec
from .worker_guard import guarded
from .capabilities import Evidence, snapshot
from .types import InferenceOutput


@dataclass(frozen=True, slots=True)
class RuntimeModel:
    name: str
    runtime: str
    path: str
    memory_bytes: int
    context_size: int = 8192
    gpu_layers: int = 99
    load_seconds: float = 5.0
    inference_seconds: float = 2.0
    startup_timeout: float = 900.0
    temperature: float = 0.7
    max_tokens: int = 2048
    chat_template_kwargs: dict[str, Any] | None = None
    # chat uses /v1/chat/completions, embedding uses /v1/embeddings, and
    # rerank uses llama.cpp's /v1/rerank endpoint.
    task: str = "chat"
    pooling: str = "mean"
    mmproj_path: str | None = None
    modalities: tuple[str, ...] = ("text",)
    mflux_variant: str | None = None
    mflux_quantize: int = 4
    lora_path: str | None = None
    lora_scale: float = 1.0
    control_path: str | None = None
    sdcpp_llm_path: str | None = None
    sdcpp_vae_path: str | None = None
    max_reference_images: int | None = None
    verified_sd_pairs: dict[str, str] | None = None
    sd_architecture: str | None = None
    sd_family: str | None = None
    sd_role: str | None = None
    sd_profile: str | None = None
    revision: str | None = None

    def __post_init__(self):
        from .inputs import constraints
        from .sd_checkpoints import PROFILES
        if self.sd_role not in (None, "base", "inpainting"):
            raise ValueError("Invalid checkpoint role")
        if self.sd_profile is not None and (self.sd_profile != "lightning"
                or self.sd_architecture != "sdxl" or self.sd_role == "inpainting"):
            raise ValueError("Lightning requires an SDXL base checkpoint")
        if self.sd_architecture or self.sd_family or self.sd_role:
            if (self.runtime != "sd-cli" or self.task != "image-generation"
                    or self.sd_architecture not in PROFILES
                    or (self.sd_family and self.sd_family not in PROFILES[self.sd_architecture])):
                raise ValueError("Invalid Stable Diffusion architecture or training family")
        constraints(self)


@dataclass(slots=True)
class _Process:
    model: RuntimeModel
    process: subprocess.Popen[bytes]
    base_url: str
    api_model: str
    token: str | None
    log_file: Any


class WorkerShutdownError(RuntimeError):
    """The scheduler cannot safely dispatch another job after a failed stop."""


_STOP_GRACE = 2.0
_KILL_TIMEOUT = 5.0


def _stop_worker(process: subprocess.Popen[bytes]) -> None:
    """Bounded shutdown for workers launched in their own session, off the event loop."""
    try:
        if process.poll() is not None:
            # Descendants can outlive the session leader. Never signal a reused PID.
            try:
                os.getpgid(process.pid)
            except ProcessLookupError:
                pass
            else:
                raise WorkerShutdownError("Cannot establish ownership after PID reuse")
        for sig, timeout in ((signal.SIGTERM, _STOP_GRACE), (signal.SIGKILL, _KILL_TIMEOUT)):
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                process.wait(timeout=timeout)
                return
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    # A server can exit before its GPU worker descendants.
                    try:
                        os.killpg(process.pid, 0)
                    except ProcessLookupError:
                        return
                    except PermissionError:
                        # macOS can briefly deny a probe while reaping the last
                        # descendant. Never infer exit or escalate on denial.
                        if time.monotonic() + 0.02 >= deadline:
                            raise
                        time.sleep(0.02)
                        if time.monotonic() >= deadline:
                            raise
                        continue
                time.sleep(0.02)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WorkerShutdownError(f"Could not stop worker {process.pid}") from exc
    raise WorkerShutdownError(f"Worker group {process.pid} did not exit after SIGKILL")


def _run_cli(stop: threading.Event, cmd: list[str], *, cwd: Path) -> subprocess.CompletedProcess:
    """The same thread owns spawn, pipe draining and reaping, even during cancellation."""
    if stop.is_set():
        raise InterruptedError("Image job cancelled before startup")
    process = subprocess.Popen(guarded(cmd), cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, start_new_session=True)
    deadline = time.monotonic() + 1800
    try:
        while not stop.is_set():
            try:
                stdout, stderr = process.communicate(timeout=0.1)
                return subprocess.CompletedProcess(cmd, process.returncode, stdout, stderr)
            except subprocess.TimeoutExpired:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Image job exceeded 1800 seconds") from None
        raise InterruptedError("Image job cancelled")
    finally:
        try:
            _stop_worker(process)
        finally:
            process.stdout.close()
            process.stderr.close()


async def _finish(task: asyncio.Task) -> Any:
    """Defer repeated cancellation while an owned worker is being cleaned up."""
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    result = task.result()
    if cancelled:
        raise asyncio.CancelledError
    return result


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http_json(url: str, payload: dict[str, Any] | None = None, token: str | None = None,
               timeout: float = 3.0) -> dict[str, Any]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read(2000).decode(errors="replace")
        raise RuntimeError(f"runtime HTTP {exc.code}: {detail}") from exc


def _media_data_url(value: dict[str, Any], default_mime: str) -> str:
    """Turn a typed media value with either data or path into a data URL."""
    import base64
    import mimetypes

    mime = value.get("mime_type") or value.get("mime") or default_mime
    if value.get("data") is not None:
        data = str(value["data"])
        if data.startswith("data:"):
            return data
        if value.get("encoding") == "base64":
            encoded = data
        else:
            encoded = base64.b64encode(data.encode()).decode()
        return f"data:{mime};base64,{encoded}"
    path = value.get("path") or value.get("file")
    if not isinstance(path, str):
        raise ValueError("media input requires a local path, data, or data URL")
    media_path = Path(path).expanduser()
    if not media_path.is_file():
        raise FileNotFoundError(f"media input file does not exist: {media_path}")
    mime = value.get("mime_type") or value.get("mime") or mimetypes.guess_type(str(media_path))[0] or mime
    return f"data:{mime};base64,{base64.b64encode(media_path.read_bytes()).decode()}"


def _normalize_chat_context(context: Any) -> list[dict[str, Any]]:
    """Accept text and typed image/audio/video inputs and make chat messages."""
    if isinstance(context, str):
        messages: Any = [{"role": "user", "content": context}]
    elif isinstance(context, dict):
        messages = context.get("messages")
        if messages is None:
            text = context.get("text", context.get("prompt", ""))
            parts: list[dict[str, Any]] = []
            if text:
                parts.append({"type": "text", "text": text})
            for item in context.get("images", []):
                item = item if isinstance(item, dict) else {"path": item}
                parts.append({"type": "image", **item})
            if context.get("image") is not None:
                item = context["image"]
                parts.append({"type": "image", **(item if isinstance(item, dict) else {"path": item})})
            if context.get("audio") is not None:
                item = context["audio"]
                parts.append({"type": "audio", **(item if isinstance(item, dict) else {"path": item})})
            if context.get("video_frames") is not None:
                parts.append({"type": "video", "frames": context["video_frames"]})
            if not parts:
                raise ValueError("context must contain text, messages, image, audio, or video_frames")
            content: Any = parts[0]["text"] if len(parts) == 1 and parts[0].get("type") == "text" else parts
            messages = [{"role": "user", "content": content}]
    else:
        raise ValueError("context must be a string or an object with typed inputs")
    if not isinstance(messages, list) or not messages:
        raise ValueError("context.messages must be a non-empty array")

    normalized: list[dict[str, Any]] = []
    for message in messages:
        if not isinstance(message, dict) or not isinstance(message.get("role"), str):
            raise ValueError("each message must include a role")
        content = message.get("content")
        if not isinstance(content, list):
            normalized.append(message)
            continue
        parts_out: list[dict[str, Any]] = []
        for part in content:
            if not isinstance(part, dict):
                raise ValueError("multimodal message content entries must be objects")
            kind = part.get("type")
            if kind == "image":
                url = part.get("image_url", {}).get("url") if isinstance(part.get("image_url"), dict) else None
                url = url or part.get("url") or _media_data_url(part, "image/png")
                parts_out.append({"type": "image_url", "image_url": {"url": url}})
            elif kind in ("audio", "input_audio"):
                import base64
                if isinstance(part.get("input_audio"), dict):
                    parts_out.append(part)
                    continue
                data_url = _media_data_url(part, "audio/wav")
                audio_data = data_url.split(",", 1)[-1]
                audio_format = str(part.get("format") or "wav")
                parts_out.append({"type": "input_audio", "input_audio": {"data": audio_data, "format": audio_format}})
            elif kind == "video":
                frames = part.get("frames")
                if not isinstance(frames, list) or not frames:
                    raise ValueError("video input requires a non-empty frames array")
                for frame in frames:
                    item = frame if isinstance(frame, dict) else {"path": frame}
                    url = item.get("url") or _media_data_url(item, "image/png")
                    parts_out.append({"type": "image_url", "image_url": {"url": url}})
            else:
                parts_out.append(part)
        normalized.append({**message, "content": parts_out})
    return normalized


def _infer_sdcpp_image(base_url: str, context: dict[str, Any]) -> InferenceOutput:
    prompt = str(context.get("prompt", context.get("text", ""))).strip()
    if not prompt:
        raise ValueError("image generation requires a prompt")
    width, height = int(context.get("width", 512)), int(context.get("height", 512))
    if not 256 <= width <= 1024 or not 256 <= height <= 1024 or width % 16 or height % 16:
        raise ValueError("image dimensions must be multiples of 16 between 256 and 1024")
    image_paths = context.get("image_paths", context.get("images", []))
    if isinstance(image_paths, str):
        image_paths = [image_paths]
    if not isinstance(image_paths, list):
        raise ValueError("image_paths must be an array of local image paths")
    image_paths = [str(item.get("path")) if isinstance(item, dict) else str(item) for item in image_paths]
    endpoint = base_url + ("/images/edits" if image_paths else "/images/generations")
    if image_paths:
        boundary = "----GPUPipeline" + os.urandom(12).hex()
        chunks: list[bytes] = []
        def field(name: str, value: str) -> None:
            chunks.extend([f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()])
        field("prompt", prompt)
        field("size", f"{width}x{height}")
        field("output_format", "png")
        total = 0
        for raw_path in image_paths:
            image_path = Path(raw_path).expanduser()
            if not image_path.is_file():
                raise FileNotFoundError(f"reference image does not exist: {image_path}")
            data = image_path.read_bytes()
            total += len(data)
            if total > 128 * 1024 * 1024:
                raise ValueError("reference images exceed the 128 MiB request limit")
            mime = mimetypes.guess_type(str(image_path))[0] or "application/octet-stream"
            chunks.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"image[]\"; filename=\"{image_path.name}\"\r\nContent-Type: {mime}\r\n\r\n").encode())
            chunks.extend([data, b"\r\n"])
        chunks.append(f"--{boundary}--\r\n".encode())
        request = urllib.request.Request(endpoint, data=b"".join(chunks), headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    else:
        payload = json.dumps({"prompt": prompt, "size": f"{width}x{height}", "output_format": "png"}).encode()
        request = urllib.request.Request(endpoint, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=1800.0) as response:
            result = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read(4000).decode(errors="replace")
        raise RuntimeError(f"stable-diffusion.cpp HTTP {exc.code}: {detail}") from exc
    try:
        encoded = result["data"][0]["b64_json"]
        image_data = base64.b64decode(encoded, validate=True)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise RuntimeError(f"Unexpected stable-diffusion.cpp image response: {result!r}") from exc
    output_dir = Path.home() / "Library" / "Application Support" / "GPU Pipeline" / "generated-images"
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / f"flux2-klein-gguf-{time.time_ns()}.png"
    destination.write_bytes(image_data)
    return InferenceOutput(text={"type": "image", "path": str(destination), "mime_type": "image/png",
                                 "width": width, "height": height, "reference_count": len(image_paths)})


class LocalRuntimeBackend:
    """Manages one llama-server or mlx_lm.server process at a time.

    The public service uses a Unix socket. Runtime servers bind to an ephemeral
    loopback port internally because both runtimes expose an OpenAI-compatible API.
    """

    def __init__(self, models: list[RuntimeModel], *, log_dir: Path):
        self.models = {m.name: m for m in models}
        self.log_dir = log_dir
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._active: _Process | None = None
        self.max_resident_models = 1
        from .loras import Catalog
        self.evidence = Evidence()
        self._loaded_identity = None
        self.loras = Catalog(models, log_dir.parent / "loras.json")
        self._budget_bytes = 0
        self._load_lock = asyncio.Lock()

    @property
    def memory_budget_bytes(self) -> int:
        return self._budget_bytes

    @memory_budget_bytes.setter
    def memory_budget_bytes(self, value: int) -> None:
        self._budget_bytes = value

    def model_spec(self, model: str) -> ModelSpec:
        cfg = self.models.get(model)
        if cfg is None:
            raise ValueError(f"Unknown model {model!r}. Configure it in the service model catalog.")
        return ModelSpec(cfg.name, cfg.memory_bytes, cfg.load_seconds, cfg.inference_seconds)

    def is_model_loaded(self, model: str) -> bool:
        return bool(
            self._active
            and self._active.model.name == model
            and self._active.process.poll() is None
        )

    def one_shot(self, model, context):
        cfg = self.models[model]
        return cfg.runtime == "sd-cli" or (cfg.runtime == "stable-diffusion.cpp" and
                (bool(cfg.lora_path) or (isinstance(context, dict) and "loras" in context)))

    async def load_model(self, model: str, isolated: bool = False) -> None:
        async with self._load_lock:
            if not isolated and self._active and self._active.model.name == model and self._active.process.poll() is None:
                return
            if self._active:
                await self._stop_active()
            cfg = self.models[model]
            path = Path(cfg.path).expanduser()
            if not path.exists():
                raise FileNotFoundError(f"Model path does not exist: {path}")
            if isolated or self.one_shot(model, None):
                from .image_jobs import executable
                executable()
                return
            self._loaded_identity = (await asyncio.to_thread(snapshot, cfg))[0]
            port = _free_port()
            base = f"http://127.0.0.1:{port}/v1"
            env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
            # When the service is launched from a virtualenv, macOS injects
            # this launcher path. It must not leak into subprocesses that use
            # a different adapter Python, or that interpreter can import the
            # service environment's incompatible packages.
            env.pop("__PYVENV_LAUNCHER__", None)
            env["PATH"] = str(Path(sys.executable).parent) + ":/opt/homebrew/bin:/usr/local/bin:" + env.get("PATH", "/usr/bin:/bin")
            token: str | None = None
            if cfg.runtime == "llama.cpp":
                exe = shutil.which("llama-server", path=env["PATH"])
                if not exe:
                    raise FileNotFoundError("llama-server not found. Install llama.cpp or set LLAMA_SERVER.")
                exe = os.environ.get("LLAMA_SERVER", exe)
                cmd = [exe, "-m", str(path), "--host", "127.0.0.1", "--port", str(port),
                       "-c", str(cfg.context_size), "-ngl", str(cfg.gpu_layers), "--parallel", "1"]
                if cfg.mmproj_path:
                    mmproj = Path(cfg.mmproj_path).expanduser()
                    if not mmproj.is_file():
                        raise FileNotFoundError(f"Multimodal projector does not exist: {mmproj}")
                    cmd += ["--mmproj", str(mmproj)]
                if cfg.task == "embedding":
                    cmd += ["--embedding", "--pooling", cfg.pooling]
                elif cfg.task == "rerank":
                    cmd += ["--reranking"]
                elif cfg.task not in ("chat", "multimodal-chat"):
                    raise ValueError(f"Unsupported model task {cfg.task!r}")
                token = os.urandom(24).hex()
                cmd += ["--api-key", token]
            elif cfg.runtime == "mlx":
                if cfg.task == "ltx-encoder":
                    exe = os.environ.get("MLX_LTX_ENCODER_PYTHON", sys.executable)
                    if not Path(exe).is_file():
                        raise FileNotFoundError(f"LTX encoder Python executable not found: {exe}")
                    env.pop("PYTHONPATH", None)
                    cmd = [exe, "-m", "gpu_pipeline.ltx_text_encoder_server", "--model", str(path),
                           "--host", "127.0.0.1", "--port", str(port)]
                elif cfg.task in ("chat", "multimodal-chat"):
                    exe = os.environ.get("MLX_LM_SERVER") or shutil.which("mlx_lm.server", path=env["PATH"])
                    if exe:
                        cmd = [exe, "--model", str(path), "--host", "127.0.0.1", "--port", str(port)]
                    else:
                        python = os.environ.get("MLX_LM_PYTHON", os.environ.get("MLX_LTX_ENCODER_PYTHON", sys.executable))
                        if not Path(python).is_file():
                            raise FileNotFoundError(f"MLX-LM Python executable not found: {python}")
                        cmd = [python, "-m", "mlx_lm.server", "--model", str(path), "--host", "127.0.0.1", "--port", str(port)]
                else:
                    raise ValueError(f"MLX runtime does not support task {cfg.task!r}")
            elif cfg.runtime == "mlx-vlm":
                exe = os.environ.get("MLX_VLM_PYTHON", os.environ.get("MLX_LTX_ENCODER_PYTHON", sys.executable))
                if not Path(exe).is_file():
                    raise FileNotFoundError(f"MLX-VLM Python executable not found: {exe}")
                env.pop("PYTHONPATH", None)
                cmd = [exe, "-m", "gpu_pipeline.mlx_vlm_server", "--model", str(path),
                       "--host", "127.0.0.1", "--port", str(port)]
            elif cfg.runtime == "mlx-audio":
                exe = os.environ.get("MLX_AUDIO_PYTHON", os.environ.get("MLX_LTX_ENCODER_PYTHON", sys.executable))
                if not Path(exe).is_file():
                    raise FileNotFoundError(f"MLX-Audio Python executable not found: {exe}")
                env.pop("PYTHONPATH", None)
                cmd = [exe, "-m", "gpu_pipeline.mlx_audio_server", "--model", str(path),
                       "--task", cfg.task, "--host", "127.0.0.1", "--port", str(port)]
            elif cfg.runtime == "coreml":
                exe = os.environ.get("COREML_PYTHON", sys.executable)
                if not Path(exe).is_file():
                    raise FileNotFoundError(f"Core ML Python executable not found: {exe}")
                env.pop("PYTHONPATH", None)
                cmd = [exe, "-m", "gpu_pipeline.coreml_server", "--model", str(path),
                       "--host", "127.0.0.1", "--port", str(port)]
            elif cfg.runtime == "mlx-image":
                exe = os.environ.get("MLX_IMAGE_PYTHON", os.environ.get("MLX_LTX_ENCODER_PYTHON", sys.executable))
                if not Path(exe).is_file():
                    raise FileNotFoundError(f"MLX image Python executable not found: {exe}")
                env.pop("PYTHONPATH", None)
                cmd = [exe, "-m", "gpu_pipeline.mlx_image_server", "--model-dir", str(path),
                       "--task", cfg.task, "--host", "127.0.0.1", "--port", str(port)]
            elif cfg.runtime == "mflux":
                if cfg.task != "image-generation":
                    raise ValueError(f"MFlux does not support task {cfg.task!r}")
                exe = os.environ.get("MFLUX_PYTHON", sys.executable)
                if not Path(exe).is_file():
                    raise FileNotFoundError(f"MFlux Python executable not found: {exe}")
                if not cfg.mflux_variant:
                    raise ValueError(f"MFlux model {model!r} needs mflux_variant")
                env.pop("PYTHONPATH", None)
                cmd = [exe, "-m", "gpu_pipeline.mflux_image_server", "--model-dir", str(path),
                       "--variant", cfg.mflux_variant, "--quantize", str(cfg.mflux_quantize),
                       "--host", "127.0.0.1", "--port", str(port)]
            elif cfg.runtime == "stable-diffusion.cpp":
                if cfg.task != "image-generation":
                    raise ValueError(f"stable-diffusion.cpp does not support task {cfg.task!r}")
                packaged_server = Path.home() / "Library" / "Application Support" / "GPU Pipeline" / "runtimes" / "stable-diffusion.cpp" / "sd-server"
                development_server = Path("/Volumes/RAIDS/llms/.runtimes/stable-diffusion.cpp/build-metal/bin/sd-server")
                exe = os.environ.get("SD_SERVER", str(packaged_server if packaged_server.is_file() else development_server))
                if not Path(exe).is_file():
                    raise FileNotFoundError(f"stable-diffusion.cpp server not found: {exe}")
                if not cfg.sdcpp_llm_path or not Path(cfg.sdcpp_llm_path).is_file():
                    raise FileNotFoundError(f"FLUX.2 Klein Qwen text encoder not found: {cfg.sdcpp_llm_path}")
                if not cfg.sdcpp_vae_path or not Path(cfg.sdcpp_vae_path).is_file():
                    raise FileNotFoundError(f"FLUX.2 VAE not found: {cfg.sdcpp_vae_path}")
                cmd = [exe, "--listen-ip", "127.0.0.1", "--listen-port", str(port),
                       "--diffusion-model", str(path), "--llm", cfg.sdcpp_llm_path,
                       "--vae", cfg.sdcpp_vae_path, "--steps", "4", "--cfg-scale", "1.0",
                       "--eager-load", "--log-level", "warn"]
            else:
                raise ValueError(f"Unsupported runtime {cfg.runtime!r}")
            log_path = self.log_dir / f"{model.replace('/', '_')}.log"
            log_file = log_path.open("wb")
            process = None
            try:
                process = subprocess.Popen(guarded(cmd), stdin=subprocess.DEVNULL, stdout=log_file,
                                           stderr=subprocess.STDOUT, env=env, close_fds=True,
                                           start_new_session=True)
                active = _Process(cfg, process, base, "default_model", token, log_file)
                deadline = time.monotonic() + cfg.startup_timeout
                last_error = "waiting for server"
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(f"{cfg.runtime} exited with status {process.returncode}; see {log_path}")
                    try:
                        entries = await asyncio.to_thread(_http_json, base + "/models", None, token, 2.0)
                    except Exception as exc:
                        last_error = str(exc)
                    else:
                        data = entries.get("data", [])
                        if data or cfg.runtime == "mlx":
                            if cfg.runtime == "mlx" and cfg.task in ("chat", "multimodal-chat"):
                                target = str(path.resolve())
                                matches = [item for item in data if isinstance(item, dict)
                                           and item.get("id") == target] if isinstance(data, list) else []
                                if len(matches) != 1:
                                    raise RuntimeError(f"MLX expected one configured model {target}, found {len(matches)}")
                                active.api_model = target
                            elif data:
                                active.api_model = str(data[0].get("id", "default_model"))
                            self._active = active
                            return
                    await asyncio.sleep(0.5)
                raise TimeoutError(f"{cfg.runtime} did not become ready: {last_error}; see {log_path}")
            except (Exception, asyncio.CancelledError):
                try:
                    if process is not None:
                        await _finish(asyncio.create_task(asyncio.to_thread(_stop_worker, process)))
                finally:
                    log_file.close()
                raise

    async def unload_model(self, model: str) -> None:
        async with self._load_lock:
            active = self._active
            if not active or active.model.name != model:
                return
            await self._stop_active()

    async def _stop_active(self) -> None:
        active = self._active
        if active is None:
            return
        try:
            await _finish(asyncio.create_task(asyncio.to_thread(_stop_worker, active.process)))
        finally:
            active.log_file.close()
        self._active = None

    async def infer(self, model: str, context: Any) -> Any:
        # An explicit layer list can switch a server alias to sd-cli.
        # Only the configured execution route can earn evidence for this alias.
        if model not in self.models or self.one_shot(model, context) != self.one_shot(model, None):
            return await self._infer(model, context)
        cfg = self.models[model]
        before = self._loaded_identity
        if self.one_shot(model, context):
            before = (await asyncio.to_thread(snapshot, cfg))[0]
        result = await self._infer(model, context)
        if isinstance(result, InferenceOutput):
            await asyncio.to_thread(self.evidence.observe, cfg, before, result.text)
        return result

    async def _infer(self, model: str, context: Any) -> Any:
        if model in self.models and self.one_shot(model, context):
            from .image_jobs import run
            stop = threading.Event()
            request = asyncio.create_task(asyncio.to_thread(
                run, self.models[model], context, runner=partial(_run_cli, stop), catalog=self.loras
            ))
            try:
                return InferenceOutput(text=await asyncio.shield(request))
            except asyncio.CancelledError:
                stop.set()
                try:
                    await _finish(request)
                except WorkerShutdownError:
                    raise
                except Exception:
                    # Validation or interrupted CLI errors lose to cancellation.
                    pass
                raise
        active = self._active
        if active is None or active.model.name != model or active.process.poll() is not None:
            raise RuntimeError("Model runtime is not loaded")
        request = asyncio.create_task(self._infer_active(active, context))
        try:
            return await asyncio.shield(request)
        except asyncio.CancelledError:
            # Cancelling a wait on to_thread does not stop the blocking HTTP
            # request, nor the work on the server. Stop the server first.
            await _finish(asyncio.create_task(self._interrupt(active, request)))
            raise

    async def _interrupt(self, active: _Process, request: asyncio.Task) -> None:
        try:
            async with self._load_lock:
                if self._active is active:
                    await self._stop_active()
        except WorkerShutdownError:
            # Do not wait up to the full HTTP timeout to signal quarantine.
            request.cancel()
            await asyncio.gather(request, return_exceptions=True)
            raise
        _, pending = await asyncio.wait([request], timeout=_KILL_TIMEOUT)
        if pending:
            request.cancel()
            await asyncio.gather(request, return_exceptions=True)
            raise WorkerShutdownError("Runtime request did not drain after worker exit")
        # Connection reset is expected on interruption.
        await asyncio.gather(request, return_exceptions=True)

    async def _infer_active(self, active: _Process, context: Any) -> InferenceOutput:
        cfg = active.model
        if cfg.task in ("embedding", "rerank", "ltx-encoder"):
            return await self._infer_encoder_task(active, context)
        if cfg.task in ("tts", "music-generation"):
            if cfg.runtime != "mlx-audio":
                raise ValueError(f"task {cfg.task!r} requires runtime 'mlx-audio'")
            value = context if isinstance(context, dict) else {"text": context}
            result = await asyncio.to_thread(_http_json, active.base_url + "/infer", value, active.token, 900.0)
            return InferenceOutput(text=result.get("output", result))
        if cfg.task in ("vision", "video"):
            if cfg.runtime != "mlx-vlm":
                raise ValueError(f"task {cfg.task!r} requires runtime 'mlx-vlm'")
            value = context if isinstance(context, dict) else {"text": context}
            result = await asyncio.to_thread(_http_json, active.base_url + "/infer", value, active.token, 600.0)
            return InferenceOutput(text=result.get("output", result),
                                   input_tokens=result.get("input_tokens"),
                                   output_tokens=result.get("output_tokens"),
                                   total_tokens=result.get("total_tokens"),
                                   token_count_source="runtime" if result.get("input_tokens") is not None else None)
        if cfg.task in ("depth-estimation", "3d-reconstruction"):
            if cfg.runtime != "coreml":
                raise ValueError(f"{cfg.task} requires runtime 'coreml'")
            value = context if isinstance(context, dict) else {"image": context}
            result = await asyncio.to_thread(_http_json, active.base_url + "/infer", value, active.token, 300.0)
            return InferenceOutput(text=result.get("output", result))
        if cfg.task in ("image-upscale", "frame-interpolation"):
            if cfg.runtime != "mlx-image":
                raise ValueError(f"task {cfg.task!r} requires runtime 'mlx-image'")
            value = context if isinstance(context, dict) else {"image": context}
            result = await asyncio.to_thread(_http_json, active.base_url + "/infer", value, active.token, 300.0)
            return InferenceOutput(text=result.get("output", result))
        if cfg.task == "image-generation":
            from .inputs import resolve_inputs
            value = await asyncio.to_thread(resolve_inputs, cfg, context)
            if cfg.runtime == "stable-diffusion.cpp":
                return await asyncio.to_thread(_infer_sdcpp_image, active.base_url, value)
            if cfg.runtime != "mflux":
                raise ValueError("image-generation requires runtime 'mflux' or 'stable-diffusion.cpp'")
            result = await asyncio.to_thread(_http_json, active.base_url + "/infer", value, active.token, 1800.0)
            return InferenceOutput(text=result.get("output", result))
        messages = _normalize_chat_context(context)
        options: dict[str, Any] = context.get("options") or {} if isinstance(context, dict) else {}
        payload = {
            "model": active.api_model,
            "messages": messages,
            "temperature": float(options.get("temperature", cfg.temperature)),
            "max_tokens": int(options.get("max_tokens", cfg.max_tokens)),
            "stream": False,
        }
        template_kwargs = cfg.chat_template_kwargs
        if template_kwargs is None and "qwen3" in (cfg.name + cfg.path).lower():
            # Match LLM Studio's local chat profile. Qwen3 may otherwise spend
            # a short completion budget in its thinking channel.
            template_kwargs = {"enable_thinking": False}
        if template_kwargs:
            payload["chat_template_kwargs"] = template_kwargs
        result = await asyncio.to_thread(_http_json, active.base_url + "/chat/completions", payload,
                                         active.token, 300.0)
        try:
            message = result["choices"][0]["message"]
            content = message.get("content")
            if not content:
                content = message.get("reasoning_content", "")
            usage = result.get("usage") or {}
            input_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
            output_tokens = usage.get("completion_tokens", usage.get("output_tokens"))
            total_tokens = usage.get("total_tokens")
            if total_tokens is None and input_tokens is not None and output_tokens is not None:
                total_tokens = input_tokens + output_tokens
            counts_present = input_tokens is not None and output_tokens is not None
            return InferenceOutput(
                text=content,
                input_tokens=int(input_tokens) if input_tokens is not None else None,
                output_tokens=int(output_tokens) if output_tokens is not None else None,
                total_tokens=int(total_tokens) if total_tokens is not None else None,
                token_count_source="runtime" if counts_present else None,
            )
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Unexpected completion response: {result!r}") from exc

    async def _infer_encoder_task(self, active: _Process, context: Any) -> InferenceOutput:
        cfg = active.model
        if isinstance(context, str):
            value: dict[str, Any] = {"input": context}
        elif isinstance(context, dict):
            value = context
        else:
            raise ValueError("encoder task context must be a string or object")

        if cfg.task == "ltx-encoder":
            input_value = value.get("input", value.get("prompt"))
            if not isinstance(input_value, str) or not input_value.strip():
                raise ValueError("ltx-encoder task requires non-empty input text")
            result = await asyncio.to_thread(_http_json, active.base_url + "/encode",
                                             {"input": input_value,
                                              "max_length": int(value.get("max_length", 1024))},
                                             active.token, 300.0)
            output = result.get("summary", result)
        elif cfg.task == "embedding":
            input_value = value.get("input", value.get("prompt"))
            if input_value is None and value.get("messages"):
                input_value = value["messages"][-1].get("content")
            if not isinstance(input_value, (str, list)) or not input_value:
                raise ValueError("embedding task requires non-empty input text")
            result = await asyncio.to_thread(_http_json, active.base_url + "/embeddings",
                                             {"model": active.api_model, "input": input_value},
                                             active.token, 300.0)
            try:
                data = result["data"]
                embeddings = [item["embedding"] for item in data]
                output: Any = embeddings[0] if len(embeddings) == 1 else embeddings
            except (KeyError, IndexError, TypeError) as exc:
                raise RuntimeError(f"Unexpected embedding response: {result!r}") from exc
        elif cfg.task == "rerank":
            query = value.get("query", value.get("prompt"))
            documents = value.get("documents", value.get("texts"))
            if not isinstance(query, (str, dict)) or not isinstance(documents, list) or not documents:
                raise ValueError("rerank task requires query and a non-empty documents array")
            result = await asyncio.to_thread(_http_json, active.base_url + "/rerank",
                                             {"model": active.api_model, "query": query,
                                              "documents": documents}, active.token, 300.0)
            try:
                output = result.get("results", result)
            except (AttributeError, TypeError) as exc:
                raise RuntimeError(f"Unexpected rerank response: {result!r}") from exc
        else:
            raise ValueError(f"Unsupported model task {cfg.task!r}")

        usage = result.get("usage", {}) if isinstance(result, dict) else {}
        input_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
        total_tokens = usage.get("total_tokens", input_tokens)
        return InferenceOutput(
            text=output,
            input_tokens=int(input_tokens) if input_tokens is not None else None,
            output_tokens=None,
            total_tokens=int(total_tokens) if total_tokens is not None else None,
            token_count_source="runtime" if input_tokens is not None else None,
        )


def load_runtime_config(path: str | Path) -> tuple[list[RuntimeModel], int]:
    config_path = Path(path).expanduser()
    raw = json.loads(config_path.read_text())
    models = [RuntimeModel(**item) for item in raw.get("models", [])]
    budget = int(raw.get("memory_budget_bytes", 0))
    if budget <= 0:
        # Conservative starting point. Set an explicit budget after observing the
        # machine under its normal workload.
        try:
            total = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip())
        except Exception:
            total = 16 * 1024**3
        budget = max(1, total - 4 * 1024**3)
    return models, budget
