from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .backend import InferenceBackend
from .types import InferenceOutput, InferenceRequest, RequestResult, RequestStatus

log = logging.getLogger(__name__)
CompletionCallback = Callable[[RequestResult], Any | Awaitable[Any]]
StartedCallback = Callable[[], Any]


@dataclass(frozen=True, slots=True)
class PipelineConfig:
    max_queue_size: int = 1024
    # The one-request look-ahead is cheap enough for a local queue and catches
    # common same-model pull-ahead opportunities without unbounded planning.
    lookahead_requests: int = 16
    # Waiting increases a request's weight in the completion-time objective.
    aging_points_per_second: float = 0.1


@dataclass(slots=True)
class _Queued:
    request: InferenceRequest
    future: asyncio.Future[RequestResult]
    callback: CompletionCallback | None
    on_started: StartedCallback | None


class InferencePipeline:
    """Single-device asynchronous scheduler with model-residency-aware dispatch."""

    def __init__(self, backend: InferenceBackend, config: PipelineConfig | None = None):
        self.backend = backend
        self.config = config or PipelineConfig()
        self._queue: list[_Queued] = []
        self._resident: OrderedDict[str, int] = OrderedDict()
        self._wake = asyncio.Event()
        self._worker: asyncio.Task[None] | None = None
        self._closed = False
        self._lock = asyncio.Lock()
        self._load_time_estimates: dict[str, float] = {}
        self._inference_time_estimates: dict[str, float] = {}
        self._active_model: str | None = None
        self._loading_model: str | None = None

    async def start(self) -> None:
        if self._closed:
            raise RuntimeError("pipeline is closed")
        if self._worker is None:
            self._worker = asyncio.create_task(self._run(), name="gpu-pipeline-worker")

    async def submit(
        self, request: InferenceRequest, callback: CompletionCallback | None = None,
        on_started: StartedCallback | None = None,
    ) -> RequestResult:
        """Queue a request and await its result. Callback runs after completion."""
        await self.start()
        async with self._lock:
            if len(self._queue) >= self.config.max_queue_size:
                raise asyncio.QueueFull("inference request queue is full")
            if request.request_id is None:
                request.request_id = str(uuid.uuid4())
            request.submitted_at = time.monotonic()
            future = asyncio.get_running_loop().create_future()
            self._queue.append(_Queued(request, future, callback, on_started))
            self._wake.set()
        return await future

    async def close(self, *, unload_models: bool = False) -> None:
        """Stop accepting work and drain queued requests before returning."""
        self._closed = True
        self._wake.set()
        if self._worker:
            await self._worker
        if unload_models:
            for model in list(self._resident):
                await self.backend.unload_model(model)
            self._resident.clear()

    @property
    def queued_count(self) -> int:
        return len(self._queue)

    @property
    def resident_models(self) -> tuple[str, ...]:
        return tuple(self._resident)

    @property
    def active_model(self) -> str | None:
        return self._active_model

    @property
    def loading_model(self) -> str | None:
        return self._loading_model

    async def _run(self) -> None:
        while True:
            await self._wake.wait()
            while True:
                async with self._lock:
                    if not self._queue:
                        self._wake.clear()
                        done = self._closed
                        break
                    item = self._choose_next()
                    self._queue.remove(item)
                await self._execute(item)
            if done:
                return

    def _choose_next(self) -> _Queued:
        now = time.monotonic()
        horizon = self._queue[:max(1, self.config.lookahead_requests)]
        fifo_cost = self._completion_cost(horizon, now)
        chosen = horizon[0]
        chosen_saving = 0.0
        for index in range(1, len(horizon)):
            candidate = horizon[index]
            reordered = [candidate, *horizon[:index], *horizon[index + 1:]]
            saving = fifo_cost - self._completion_cost(reordered, now)
            if saving > chosen_saving:
                chosen = candidate
                chosen_saving = saving
        if chosen is not horizon[0]:
            log.debug(
                "Pulling request %s (%s) ahead of %d queued request(s), estimated weighted completion cost improves by %.3f",
                chosen.request.request_id, chosen.request.model,
                self._queue.index(chosen), chosen_saving,
            )
        return chosen

    def _completion_cost(self, sequence: list[_Queued], now: float) -> float:
        """Estimate weighted completion time, including model changes.

        The cost of a model change is the cold-load estimate. Once this service
        has loaded a model, measured load and inference timings replace defaults
        with an exponentially weighted moving average.
        """
        elapsed = 0.0
        cost = 0.0
        resident = OrderedDict(self._resident)
        is_loaded = getattr(self.backend, "is_model_loaded", None)
        if is_loaded is not None:
            for name in list(resident):
                if not is_loaded(name):
                    resident.pop(name, None)
        budget = self.backend.memory_budget_bytes
        max_resident = getattr(self.backend, "max_resident_models", None)
        used = sum(resident.values())
        for item in sequence:
            model = item.request.model
            try:
                spec = self.backend.model_spec(model)
            except Exception:
                # Invalid requests are still dispatched and returned as errors.
                spec = None
            if model in resident:
                resident.move_to_end(model)
            else:
                default_load = spec.load_seconds if spec else 0.0
                elapsed += self._load_time_estimates.get(model, default_load)
                amount = spec.memory_bytes if spec else 0
                while resident and (
                    used + amount > budget
                    or (max_resident is not None and len(resident) >= max_resident)
                ):
                    _, evicted_amount = resident.popitem(last=False)
                    used -= evicted_amount
                resident[model] = amount
                used += amount
            default_inference = spec.inference_seconds if spec else 1.0
            elapsed += self._inference_time_estimates.get(model, default_inference)
            age = max(0.0, now - item.request.submitted_at)
            weight = 1.0 + max(0, item.request.priority) + age * self.config.aging_points_per_second
            cost += weight * elapsed
        return cost

    async def _ensure_resident(self, model: str) -> float:
        spec = self.backend.model_spec(model)
        budget = self.backend.memory_budget_bytes
        if spec.memory_bytes > budget:
            raise MemoryError(f"model {model!r} needs {spec.memory_bytes} bytes, budget is {budget}")
        is_loaded = getattr(self.backend, "is_model_loaded", None)
        if model in self._resident and (is_loaded is None or is_loaded(model)):
            self._resident.move_to_end(model)
            return 0.0
        if model in self._resident:
            self._resident.pop(model)
        used = sum(self._resident.values())
        max_resident = getattr(self.backend, "max_resident_models", None)
        while self._resident and (
            used + spec.memory_bytes > budget
            or (max_resident is not None and len(self._resident) >= max_resident)
        ):
            evicted, amount = self._resident.popitem(last=False)
            await self.backend.unload_model(evicted)
            used -= amount
        load_started = time.monotonic()
        self._loading_model = model
        try:
            await self.backend.load_model(model)
        finally:
            self._loading_model = None
        measured_load = time.monotonic() - load_started
        prior_load = self._load_time_estimates.get(model)
        self._load_time_estimates[model] = measured_load if prior_load is None else 0.7 * prior_load + 0.3 * measured_load
        self._resident[model] = spec.memory_bytes
        return measured_load

    async def _execute(self, item: _Queued) -> None:
        req = item.request
        self._active_model = req.model
        started = time.monotonic()
        model_load_seconds = 0.0
        inference_seconds = 0.0
        try:
            if item.on_started is not None:
                item.on_started()
            model_load_seconds = await self._ensure_resident(req.model)
            inference_started = time.monotonic()
            output = await self.backend.infer(req.model, req.context)
            inference_seconds = time.monotonic() - inference_started
            prior_inference = self._inference_time_estimates.get(req.model)
            self._inference_time_estimates[req.model] = (
                inference_seconds if prior_inference is None
                else 0.7 * prior_inference + 0.3 * inference_seconds
            )
            if isinstance(output, InferenceOutput):
                output_text = output.text
                input_tokens = output.input_tokens
                output_tokens = output.output_tokens
                total_tokens = output.total_tokens
                token_count_source = output.token_count_source
            else:
                output_text = output
                input_tokens = output_tokens = total_tokens = None
                token_count_source = None
            finished = time.monotonic()
            result = RequestResult(
                request_id=req.request_id or "", status=RequestStatus.SUCCEEDED,
                output=output_text, model=req.model,
                input_tokens=input_tokens, output_tokens=output_tokens,
                total_tokens=total_tokens, token_count_source=token_count_source,
                queued_seconds=max(0.0, started - req.submitted_at),
                model_load_seconds=model_load_seconds, inference_seconds=inference_seconds,
                execution_seconds=finished - started,
                total_seconds=max(0.0, finished - req.submitted_at),
            )
        except Exception as exc:
            log.exception("Inference request %s failed", req.request_id)
            finished = time.monotonic()
            result = RequestResult(
                request_id=req.request_id or "", status=RequestStatus.FAILED,
                error=f"{type(exc).__name__}: {exc}", model=req.model,
                queued_seconds=max(0.0, started - req.submitted_at),
                model_load_seconds=model_load_seconds, inference_seconds=inference_seconds,
                execution_seconds=finished - started,
                total_seconds=max(0.0, finished - req.submitted_at),
            )
        if hasattr(self.backend, "is_model_loaded") and not self.backend.is_model_loaded(req.model):
            self._resident.pop(req.model, None)
        if item.callback is not None:
            try:
                maybe_awaitable = item.callback(result)
                if asyncio.iscoroutine(maybe_awaitable):
                    await maybe_awaitable
            except Exception:
                log.exception("Completion callback failed for request %s", req.request_id)
        if not item.future.done():
            item.future.set_result(result)
        self._active_model = None
