"""Cancellation fixtures use only disposable workers, never installed model processes."""
import asyncio
import os
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from gpu_pipeline import InferencePipeline, InferenceRequest, RequestStatus, image_jobs, runtimes
from gpu_pipeline.runtimes import LocalRuntimeBackend, RuntimeModel, WorkerShutdownError


class WorkerCancellationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.model = self.root / "model"
        self.model.touch()
        self.worker = self.root / "worker"
        self.started = self.root / "started"
        self.cli = RuntimeModel("cli", "sd-cli", str(self.model), 1, task="controlled-generation",
                                control_path=str(self.model))
        self.backend = LocalRuntimeBackend([self.cli, RuntimeModel("chat", "mlx", str(self.model), 1)],
                                           log_dir=self.root)
        self.enterContext(patch.object(image_jobs, "HOME", self.root))
        self.enterContext(patch.object(image_jobs, "executable", return_value=str(self.worker)))
        self.enterContext(patch.dict(os.environ, MLX_LM_SERVER=str(self.worker)))
        self.enterContext(patch.object(runtimes, "_STOP_GRACE", 0.25))
        self.processes = []
        spawn = subprocess.Popen

        def capture(*args, **kwargs):
            process = spawn(*args, **kwargs)
            self.processes.append(process)
            return process

        self.enterContext(patch.object(subprocess, "Popen", side_effect=capture))
        self.addCleanup(self.clean_workers)

    def test_surviving_child_after_leader_exit(self):
        proc = subprocess.Popen([sys.executable, "-c",
            "import subprocess,sys; subprocess.Popen([sys.executable,'-c','import time; time.sleep(20)'])"],
            start_new_session=True)
        proc.wait(timeout=5)
        os.killpg(proc.pid, 0)
        runtimes._stop_worker(proc)
        with self.assertRaises(ProcessLookupError):
            os.killpg(proc.pid, 0)

    def test_shutdown_probe_retries_only_transient_denial(self):
        from unittest.mock import Mock
        proc = Mock(pid=12345)
        proc.poll.side_effect = [None, 0, 0]
        with patch.object(runtimes.os, "killpg", side_effect=[None, PermissionError(), ProcessLookupError()]) as send:
            runtimes._stop_worker(proc)
        self.assertEqual([c.args[1] for c in send.call_args_list], [signal.SIGTERM, 0, 0])

    def test_persistent_probe_denial_quarantines_worker(self):
        from unittest.mock import Mock
        proc = Mock(pid=12345)
        proc.poll.side_effect = [None, 0]
        with patch.object(runtimes, "_STOP_GRACE", 0.01), patch.object(
                runtimes.os, "killpg", side_effect=[None, PermissionError()]) as send:
            with self.assertRaises(WorkerShutdownError):
                runtimes._stop_worker(proc)
        self.assertEqual([c.args[1] for c in send.call_args_list], [signal.SIGTERM, 0])

    def clean_workers(self):
        for proc in self.processes:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=3)

    def executable(self, *, stubborn=False):
        # Use a short shebang even when the test runner is in a long virtualenv path.
        interpreter = self.root / "python"
        interpreter.symlink_to(sys.executable)
        self.worker.write_text(
            f"#!{interpreter}\n"
            "import os, signal, time\n"
            + ("signal.signal(signal.SIGTERM, signal.SIG_IGN)\n" if stubborn else "")
            + f"open({str(self.started)!r}, 'w').close()\n"
            "time.sleep(30)\n"
        )
        self.worker.chmod(0o700)

    async def wait_for_start(self):
        async with asyncio.timeout(5):
            while not self.started.exists():
                await asyncio.sleep(0.01)

    async def test_cancel_during_startup_stops_only_our_worker(self):
        self.executable()
        unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        with patch.object(runtimes, "_http_json", side_effect=ConnectionRefusedError):
            loading = asyncio.create_task(self.backend.load_model("chat"))
            await self.wait_for_start()
            loading.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(loading, 5)
        self.assertEqual(self.processes[-1].returncode, -signal.SIGTERM)
        self.assertIsNone(unrelated.poll())
        self.assertFalse(self.backend.is_model_loaded("chat"))

    async def test_cancel_cli_escalates_and_waits_for_exit(self):
        self.executable(stubborn=True)
        job = asyncio.create_task(self.backend.infer("cli", {
            "image": str(self.model), "control_type": "depth", "prompt": "cloud",
        }))
        await self.wait_for_start()
        job.cancel()
        await asyncio.sleep(0.05)
        self.assertFalse(job.done())
        job.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(job, 5)
        self.assertEqual(self.processes[-1].returncode, -signal.SIGKILL)

    async def test_cancel_running_drains_request_and_invalidates_residency(self):
        self.executable()
        with patch.object(runtimes, "_http_json", return_value={"data": [{"id": str(self.model.resolve())}]}):
            await self.backend.load_model("chat")
        await self.wait_for_start()
        active = self.backend._active
        calling = threading.Event()
        drained = threading.Event()

        def waiting_for_response(*args):
            calling.set()
            active.process.wait(timeout=4)
            drained.set()
            raise ConnectionResetError

        with patch.object(runtimes, "_http_json", side_effect=waiting_for_response):
            job = asyncio.create_task(self.backend.infer("chat", "hello"))
            self.assertTrue(await asyncio.to_thread(calling.wait, 2))
            job.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(job, 5)
        self.assertTrue(drained.is_set())
        self.assertIsNotNone(active.process.returncode)
        self.assertTrue(active.log_file.closed)
        self.assertIsNone(self.backend._active)

    async def test_shutdown_failure_is_not_reported_as_cancelled(self):
        self.executable()
        with patch.object(runtimes, "_http_json", side_effect=ConnectionRefusedError):
            loading = asyncio.create_task(self.backend.load_model("chat"))
            await self.wait_for_start()
            with patch.object(runtimes.os, "killpg", side_effect=PermissionError):
                loading.cancel()
                with self.assertRaises(WorkerShutdownError):
                    await asyncio.wait_for(loading, 5)
        self.assertIsNone(self.processes[-1].poll())

    async def test_scheduler_quarantines_shutdown_failure(self):
        self.executable()
        self.backend.memory_budget_bytes = 8
        pipeline = InferencePipeline(self.backend)
        self.addAsyncCleanup(pipeline.close)
        request = InferenceRequest("chat", "hello", request_id="first")
        with patch.object(runtimes, "_http_json", side_effect=ConnectionRefusedError):
            job = asyncio.create_task(pipeline.submit(request))
            await self.wait_for_start()
            with patch.object(runtimes.os, "killpg", side_effect=PermissionError):
                with self.assertLogs("gpu_pipeline.pipeline", level="ERROR"):
                    self.assertTrue(pipeline.cancel("first"))
                    failure = await asyncio.wait_for(job, 5)
            self.assertEqual(failure.status, RequestStatus.FAILED)
            self.assertEqual(failure.error_code, "worker_shutdown_failed")
            blocked = await asyncio.wait_for(pipeline.submit(InferenceRequest("chat", "again")), 1)
            self.assertEqual(blocked.error_code, failure.error_code)
            self.assertEqual(len(self.processes), 1)

    async def test_queued_cancellation_and_recovery_after_active_cancel(self):
        self.executable()
        self.backend.memory_budget_bytes = 8
        pipeline = InferencePipeline(self.backend)
        self.addAsyncCleanup(pipeline.close, unload_models=True)
        results = []
        with patch.object(runtimes, "_http_json", side_effect=ConnectionRefusedError):
            active = asyncio.create_task(pipeline.submit(InferenceRequest("chat", "a", "active")))
            await self.wait_for_start()
            queued = asyncio.create_task(pipeline.submit(InferenceRequest("chat", "b", "queued"),
                                                         callback=results.append))
            await asyncio.sleep(0)
            self.assertTrue(pipeline.cancel("queued"))
            self.assertEqual(pipeline.queued_count, 0)
            self.assertEqual((await asyncio.wait_for(queued, 1)).status, RequestStatus.CANCELLED)
            self.assertEqual(len(results), 1)
            self.assertIsNone(self.processes[-1].poll())
            self.assertTrue(pipeline.cancel("active"))
            self.assertEqual((await asyncio.wait_for(active, 5)).status, RequestStatus.CANCELLED)
            self.assertIsNotNone(self.processes[-1].returncode)
            self.assertEqual(pipeline.resident_models, ())
        response = {"choices": [{"message": {"content": "back"}}]}
        with patch.object(runtimes, "_http_json", side_effect=[{"data": [{"id": str(self.model.resolve())}]}, response]):
            follow_up = await asyncio.wait_for(pipeline.submit(InferenceRequest("chat", "c")), 5)
        self.assertEqual(follow_up.output, "back")

    async def test_cli_cancelled_before_spawn(self):
        stop = threading.Event()
        stop.set()
        with self.assertRaises(InterruptedError):
            runtimes._run_cli(stop, [str(self.worker)], cwd=self.root)
        self.assertEqual(self.processes, [])


class DispatchCancellationTests(unittest.IsolatedAsyncioTestCase):
    async def test_repeated_cancel_waits_for_running_cleanup_before_next_dispatch(self):
        from gpu_pipeline.backend import ModelSpec

        entered = asyncio.Event()
        stopping = asyncio.Event()
        allow_exit = asyncio.Event()
        timeline = []

        class Backend:
            memory_budget_bytes = 16
            max_resident_models = 1

            def model_spec(self, name):
                return ModelSpec(name, 1)

            async def load_model(self, name):
                timeline.append(f"load {name}")

            async def infer(self, name, context):
                timeline.append(f"run {name}")
                if name == "first":
                    entered.set()
                    try:
                        await asyncio.Future()
                    except asyncio.CancelledError:
                        stopping.set()
                        await allow_exit.wait()
                        timeline.append("exit first")
                        raise
                return "done"

            async def unload_model(self, name):
                timeline.append(f"unload {name}")

        pipeline = InferencePipeline(Backend())
        self.addAsyncCleanup(pipeline.close)
        self.addCleanup(allow_exit.set)
        completions = []
        first = asyncio.create_task(pipeline.submit(InferenceRequest("first", {}, "a"),
                                                     callback=completions.append))
        await asyncio.wait_for(entered.wait(), 2)
        second = asyncio.create_task(pipeline.submit(InferenceRequest("second", {}, "b"),
                                                      callback=completions.append))
        self.assertTrue(pipeline.cancel("a"))
        await asyncio.wait_for(stopping.wait(), 2)
        pipeline.cancel("a")
        await asyncio.sleep(0)
        self.assertFalse(first.done())
        self.assertFalse(second.done())
        self.assertEqual(completions, [])
        self.assertEqual(timeline, ["load first", "run first"])
        allow_exit.set()
        a, b = await asyncio.wait_for(asyncio.gather(first, second), 2)
        self.assertLess(timeline.index("exit first"), timeline.index("load second"))
        self.assertFalse(pipeline.cancel("a"))
        self.assertFalse(pipeline.cancel("b"))
        self.assertEqual(completions, [a, b])
        self.assertEqual(a.status, RequestStatus.CANCELLED)
        self.assertEqual(b.status, RequestStatus.SUCCEEDED)
        self.assertEqual(b.output, "done")
