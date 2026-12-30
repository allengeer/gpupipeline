import asyncio
import subprocess
import unittest
from unittest.mock import patch

from gpu_pipeline import InferencePipeline, InferenceRequest, ModelSpec, PipelineConfig
from gpu_pipeline.metrics import SystemMetrics, read_gpu, read_pressure


class SimulatedMetrics(SystemMetrics):
    async def check_pressure(self):
        return self.paused

    async def monitor(self, changed):
        await asyncio.Future()


class Backend:
    max_resident_models = 1
    memory_budget_bytes = 64

    def __init__(self):
        self.events = []
        self.release = asyncio.Event()

    def model_spec(self, name):
        return ModelSpec(name, 32)

    async def load_model(self, name):
        self.events.append(("load", name))

    async def unload_model(self, name):
        self.events.append(("unload", name))

    async def infer(self, name, context):
        if context == "hold":
            await self.release.wait()
        return context


class MetricsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.metrics = SimulatedMetrics()
        self.backend = Backend()
        self.pipeline = InferencePipeline(self.backend, PipelineConfig(pressure_timeout_seconds=0.1),
                                          metrics=self.metrics)
        self.addAsyncCleanup(self.pipeline.close)
        self.addCleanup(self.backend.release.set)

    def pause(self, paused=True):
        self.metrics.paused = paused
        self.metrics.pressure = "critical" if paused else "normal"
        self.pipeline._refresh_pauses()

    async def test_pressure_preserves_warm_priority(self):
        await self.pipeline.submit(InferenceRequest("a", "warm"))
        self.pause()
        calls = []
        async def infer(name, context):
            calls.append(context)
            return context
        self.backend.infer = infer
        await asyncio.gather(self.pipeline.submit(InferenceRequest("a", "low")),
                             self.pipeline.submit(InferenceRequest("a", "high", priority=100)))
        self.assertEqual(calls, ["high", "low"])

    async def test_critical_skips_cold_work_then_resumes(self):
        self.metrics.gpu = 100
        await self.pipeline.submit(InferenceRequest("a", "ok"))
        self.pause()
        cold = asyncio.create_task(self.pipeline.submit(InferenceRequest("b", "second")))
        await asyncio.sleep(0)
        warm = await self.pipeline.submit(InferenceRequest("a", "first"))
        self.assertEqual(warm.output, "first")
        self.assertFalse(cold.done())
        self.assertEqual(self.backend.events, [("load", "a")])
        snapshot = self.pipeline.measurements()
        self.assertEqual(snapshot["estimated_model_bytes"], 32)
        self.assertEqual(snapshot["gpu_utilization_percent"], 100)
        self.assertEqual(snapshot["pause_reason"], "critical_memory_pressure")
        self.pause(False)
        self.assertEqual((await cold).output, "second")
        self.assertEqual(self.backend.events[-2:], [("unload", "a"), ("load", "b")])

    async def test_timeout_during_resident_job_and_cancellation(self):
        await self.pipeline.submit(InferenceRequest("a", "ok"))
        self.pause()
        held = asyncio.create_task(self.pipeline.submit(InferenceRequest("a", "hold")))
        other = asyncio.create_task(self.pipeline.submit(InferenceRequest("b", "", "cancel-me")))
        await asyncio.sleep(0)
        self.assertTrue(self.pipeline.cancel("cancel-me"))
        self.assertEqual((await other).status, "cancelled")
        result = await asyncio.wait_for(self.pipeline.submit(InferenceRequest("b", "blocked")), 1)
        self.assertTrue(result.retryable)
        self.assertEqual(result.error_code, "memory_pressure_timeout")
        self.assertFalse(held.done())
        self.assertEqual(self.backend.events, [("load", "a")])
        self.backend.release.set()
        await held

    async def test_pressure_change_during_eviction(self):
        await self.pipeline.submit(InferenceRequest("a", "ok"))
        async def evict(name):
            self.pause()
        self.backend.unload_model = evict
        result = await self.pipeline.submit(InferenceRequest("b", "blocked"))
        self.assertEqual(result.error_code, "memory_pressure_timeout")
        self.assertNotIn(("load", "b"), self.backend.events)

    async def test_unknown_keeps_existing_pause(self):
        metrics = SystemMetrics()
        with patch("gpu_pipeline.metrics._read", side_effect=[b"4", b"", b"2", b"1"]):
            self.assertTrue(await metrics.check_pressure())
            self.assertTrue(await metrics.check_pressure())
            self.assertEqual(metrics.pressure, "unknown")
            self.assertFalse(await metrics.check_pressure())
            self.assertEqual(metrics.pressure, "warning")
            self.assertFalse(await metrics.check_pressure())

    def test_missing_readings_never_report_idle(self):
        with patch("gpu_pipeline.metrics._read", return_value=b'"Device Utilization %"=0'):
            self.assertEqual(read_gpu(), 0)
        with patch("gpu_pipeline.metrics._read", return_value=b'"Device Utilization %"=110'):
            self.assertIsNone(read_gpu())
        with patch("subprocess.check_output", side_effect=subprocess.TimeoutExpired("ioreg", 1)):
            self.assertIsNone(read_gpu())
            self.assertEqual(read_pressure(), "unknown")
        for timeout in (0, -1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                PipelineConfig(pressure_timeout_seconds=timeout)
