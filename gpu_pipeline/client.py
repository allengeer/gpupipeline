from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .chains import CHAIN_VERSION
from .service import MAX_MESSAGE_BYTES, default_paths


@dataclass(slots=True)
class JobHandle:
    request_id: str
    _reader: asyncio.StreamReader | None = None
    _writer: asyncio.StreamWriter | None = None

    async def result(self) -> dict[str, Any]:
        if self._reader is None:
            raise RuntimeError("This job handle has no open completion stream. Use client.wait().")
        try:
            line = await self._reader.readline()
            if not line:
                raise ConnectionError("service closed before sending the job result")
            event = json.loads(line)
            if event.get("event") != "completed":
                raise RuntimeError(event.get("error", f"unexpected service event {event!r}"))
            return event["result"]
        finally:
            await self.close()

    async def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except (ConnectionError, BrokenPipeError):
                pass
            self._writer = None


class InferenceClient:
    """Async client for the shared local inference service."""

    def __init__(self, socket_path: str | Path | None = None, *, client_name: str = "app"):
        self.socket_path = Path(socket_path) if socket_path else default_paths()[1]
        self.client_name = client_name

    async def _call(self, message: dict[str, Any]) -> tuple[dict[str, Any], asyncio.StreamReader, asyncio.StreamWriter]:
        reader, writer = await asyncio.open_unix_connection(str(self.socket_path), limit=MAX_MESSAGE_BYTES)
        writer.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
        await writer.drain()
        line = await reader.readline()
        if not line:
            writer.close()
            raise ConnectionError("service closed without a response")
        response = json.loads(line)
        if "error" in response:
            writer.close()
            raise RuntimeError(response["error"])
        return response, reader, writer

    async def submit(self, model: str, context: Any, *, priority: int = 0,
                     request_id: str | None = None) -> JobHandle:
        request_id = request_id or str(uuid.uuid4())
        response, reader, writer = await self._call({
            "op": "submit", "model": model, "context": context,
            "priority": priority, "request_id": request_id, "client": self.client_name,
        })
        if response.get("event") != "accepted":
            writer.close()
            raise RuntimeError(f"unexpected submit response {response!r}")
        return JobHandle(request_id, reader, writer)

    async def submit_chain(self, steps: list[dict[str, Any]], *, priority: int = 0,
                           request_id: str | None = None) -> JobHandle:
        request_id = request_id or str(uuid.uuid4())
        response, reader, writer = await self._call({
            "op": "submit_chain", "steps": steps, "version": CHAIN_VERSION,
            "priority": priority, "request_id": request_id, "client": self.client_name,
        })
        if response.get("event") != "accepted":
            writer.close()
            raise RuntimeError(f"unexpected chain response {response!r}")
        return JobHandle(request_id, reader, writer)

    async def cancel(self, request_id: str) -> dict[str, Any]:
        """Wait for confirmed termination or return the already completed result."""
        response, _, writer = await self._call({"op": "cancel", "request_id": request_id})
        writer.close()
        return response["result"]

    async def infer(self, model: str, context: Any, *, priority: int = 0) -> dict[str, Any]:
        handle = await self.submit(model, context, priority=priority)
        return await handle.result()

    async def get(self, request_id: str, *, wait: bool = False) -> dict[str, Any]:
        response, _, writer = await self._call({
            "op": "wait" if wait else "get", "request_id": request_id,
        })
        writer.close()
        return response

    async def loras(self, roots: list[str] | None = None, *, changes: list[dict] | None = None,
                    revision: str | None = None) -> dict:
        """List or preview local adapters. Supply changes and preview revision to persist."""
        response, _, writer = await self._call(dict(op="loras", roots=roots or [],
                                                   changes=changes, revision=revision))
        writer.close()
        return response

    async def models(self) -> list[dict[str, Any]]:
        response, _, writer = await self._call({"op": "models"})
        writer.close()
        return response["models"]

    async def status(self) -> dict[str, Any]:
        response, _, writer = await self._call({"op": "status"})
        writer.close()
        return response
