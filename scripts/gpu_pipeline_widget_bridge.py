#!/usr/bin/env python3
"""Read-only loopback bridge for the sandboxed GPU Pipeline desktop widget."""
import asyncio
import json
from pathlib import Path

SOCKET_PATH = Path.home() / "Library/Application Support/GPU Pipeline/pipeline.sock"
HOST = "127.0.0.1"
PORT = 43827
MAX_LINE = 16 * 1024 * 1024


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        line = await asyncio.wait_for(reader.readline(), timeout=5)
        if not line or len(line) > MAX_LINE:
            return
        try:
            request = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            request = None
        if not isinstance(request, dict) or request.get("op") != "status":
            writer.write(b'{"error":"widget bridge only supports status"}\n')
            await writer.drain()
            return
        service_reader, service_writer = await asyncio.wait_for(
            asyncio.open_unix_connection(str(SOCKET_PATH)), timeout=5
        )
        try:
            service_writer.write(line)
            await service_writer.drain()
            response = await asyncio.wait_for(service_reader.readline(), timeout=10)
            if len(response) <= MAX_LINE:
                writer.write(response)
                await writer.drain()
        finally:
            service_writer.close()
            await service_writer.wait_closed()
    except (asyncio.TimeoutError, ConnectionError, OSError):
        try:
            writer.write(b'{"error":"GPU Pipeline service is unavailable"}\n')
            await writer.drain()
        except (ConnectionError, OSError):
            pass
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except (ConnectionError, OSError):
            pass


async def main() -> None:
    server = await asyncio.start_server(handle, HOST, PORT, limit=MAX_LINE + 1)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
