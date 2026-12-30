"""Local system measurements. Never infer GPU activity from queue depth."""
from __future__ import annotations

import asyncio
import re
import subprocess
import sys
import time


def _read(*args: str) -> bytes:
    if sys.platform != "darwin":
        return b""
    try:
        return subprocess.check_output(args, timeout=1, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return b""


def read_pressure() -> str:
    level = _read("/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level").strip()
    return {b"1": "normal", b"2": "warning", b"4": "critical"}.get(level, "unknown")


def read_gpu() -> int | None:
    data = _read("/usr/sbin/ioreg", "-r", "-c", "IOAccelerator", "-l", "-w", "0")
    match = re.search(rb'"Device Utilization %"\s*=\s*(\d{1,3})\b', data)
    if match and int(match[1]) <= 100:
        return int(match[1])
    return None


class SystemMetrics:
    """Serialize reads so an older sample can never clear a newer pause."""

    def __init__(self):
        self.pressure = "unknown"
        self.paused = False
        self.gpu = None
        self.timestamp = None
        self._lock = asyncio.Lock()

    async def check_pressure(self) -> bool:
        async with self._lock:
            self.pressure = await asyncio.to_thread(read_pressure)
            if self.pressure != "unknown":
                self.paused = self.pressure == "critical"
            return self.paused

    async def monitor(self, changed) -> None:
        while True:
            await self.check_pressure()
            changed()
            self.gpu = await asyncio.to_thread(read_gpu)
            self.timestamp = time.time()
            await asyncio.sleep(2)
