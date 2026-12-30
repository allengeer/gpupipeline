from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from .types import InferenceOutput


@dataclass(frozen=True, slots=True)
class ModelSpec:
    name: str
    memory_bytes: int
    load_seconds: float = 5.0
    inference_seconds: float = 2.0


class InferenceBackend(Protocol):
    """Adapter contract for Ollama, a Metal runtime, or another local engine.

    memory_bytes is an estimate of GPU/unified-memory use while resident. The
    scheduler serializes calls to a backend because most local runtimes own a
    single device-wide model residency state. Cancellation of load_model or
    infer must finish stopping owned work before propagating CancelledError.
    Raise WorkerShutdownError if the device cannot safely be reused.
    """

    @property
    def memory_budget_bytes(self) -> int: ...

    def model_spec(self, model: str) -> ModelSpec: ...

    async def load_model(self, model: str) -> None: ...

    async def unload_model(self, model: str) -> None: ...

    async def infer(self, model: str, context: Any) -> InferenceOutput | Any: ...
