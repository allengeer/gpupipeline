from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class RequestStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(slots=True)
class InferenceRequest:
    model: str
    context: Any
    request_id: str | None = None
    priority: int = 0
    submitted_at: float = field(default=0.0, repr=False)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class InferenceOutput:
    text: Any
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    token_count_source: str | None = None


@dataclass(slots=True)
class RequestResult:
    request_id: str
    status: RequestStatus
    output: Any = None
    error: str | None = None
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    token_count_source: str | None = None
    queued_seconds: float = 0.0
    model_load_seconds: float = 0.0
    inference_seconds: float = 0.0
    execution_seconds: float = 0.0
    total_seconds: float = 0.0
    error_code: str | None = None
    retryable: bool = False
    steps: list[dict[str, Any]] | None = None
