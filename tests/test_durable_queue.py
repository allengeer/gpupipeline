import asyncio
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

from gpu_pipeline import InferencePipeline, PipelineService
from gpu_pipeline.queue_store import QueueStore, WEEK
from test_chains import FakeModels, TestMetrics


async def serve(root):
    class Backend(FakeModels):
        async def infer(self, name, context):
            with (root / "calls").open("a") as log:
                print(name, file=log)
            if context.get("text") == "hold" and not (root / "release").exists():
                await asyncio.Future()
            return context["text"] if name == "text" else context

    pipeline = InferencePipeline(Backend(root), metrics=TestMetrics())
    await PipelineService(pipeline, root / "sock", durable=True).serve_forever()


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "sock.sqlite3"

    def rpc(self, **message):
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(self.root / "sock"))
            client.sendall(json.dumps(message).encode() + b"\n")
            with client.makefile() as stream:
                return json.loads(stream.readline())

    def until(self, predicate):
        for _ in range(500):
            try:
                if predicate():
                    return
            except (FileNotFoundError, ConnectionRefusedError):
                pass
            time.sleep(.02)
        self.fail("timed out waiting for fixture")

    def start(self):
        child = subprocess.Popen([sys.executable, "-c",
            "import sys;sys.path.insert(0,'tests');from test_durable_queue import *;"
            "asyncio.run(serve(Path(sys.argv[1])))", str(self.root)])
        self.addCleanup(self.stop, child)
        self.until(lambda: self.rpc(op="ping")["ok"])
        return child

    def stop(self, child):
        child.kill()
        child.wait(timeout=5)

    def test_kill_and_resume(self):
        child = self.start()
        steps = [dict(name=name, model="text", context=dict(text=name)) for name in ("first", "hold")]
        self.assertEqual(self.rpc(op="submit_chain", request_id="chain", version=1,
                                  steps=steps)["event"], "accepted")
        calls = self.root / "calls"
        self.until(lambda: calls.read_text().splitlines() == ["text", "text"])
        msg = dict(op="submit", request_id="next", model="text", context={"text": "later"}, priority=7)
        self.assertEqual(self.rpc(**msg)["event"], "accepted")
        self.rpc(**dict(msg, request_id="cancel"))
        self.assertEqual(self.rpc(op="cancel", request_id="cancel")["status"], "cancelled")
        image = self.root / "input.png"
        image.touch()
        self.rpc(op="submit", request_id="stale", model="scale", context={"image": str(image)})
        self.stop(child)
        image.unlink()
        (self.root / "release").touch()
        child = self.start()
        result = self.rpc(op="wait", request_id="chain")["result"]
        self.assertEqual([s["result"]["output"] for s in result["steps"]], ["first", "hold"])
        self.assertEqual(self.rpc(op="wait", request_id="next")["result"]["output"], "later")
        self.assertEqual(self.rpc(op="get", request_id="cancel")["status"], "cancelled")
        self.assertEqual(self.rpc(op="wait", request_id="stale")["status"], "failed")
        self.stop(child)
        self.start()
        self.assertIn("duplicate", self.rpc(**msg)["error"])
        self.assertEqual(self.rpc(op="get", request_id="chain")["result"], result)
        self.assertEqual(calls.read_text().splitlines(), ["text"] * 4)
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT count(payload),count(progress) FROM jobs").fetchone(), (0, 0))

    def test_cancel_intent_and_expiry(self):
        store = QueueStore(self.db)
        store.accept(dict(request_id="a", model="text", op="submit", context={"text": "hold"}))
        store.cancel("a")
        store.finish("a", {"status": "cancelled"})
        with store.db:
            store.db.execute("UPDATE jobs SET finished=?", (time.time()-WEEK-1,))

        self.assertIsNone(store.lookup("a"))
        store.accept(dict(request_id="a", model="text", op="submit", context={"text": "hold"}))
        store.cancel("a")
        store.close()
        self.start()
        self.assertEqual(self.rpc(op="get", request_id="a")["status"], "cancelled")
        self.assertFalse((self.root / "calls").exists())

    def test_consumed_input_can_disappear(self):
        child = self.start()
        source = self.root / "used.png"
        source.touch()
        steps = [dict(name="first", model="scale", context={"image": str(source)}),
                 dict(name="second", model="text", context={"text": "hold"})]
        self.assertEqual(self.rpc(op="submit_chain", request_id="inputs", version=1,
                                  steps=steps)["event"], "accepted")
        calls = self.root / "calls"
        self.until(lambda: calls.read_text().splitlines() == ["scale", "text"])
        self.stop(child)
        source.unlink()
        (self.root / "release").touch()
        self.start()
        self.assertEqual(self.rpc(op="wait", request_id="inputs")["status"], "succeeded")
        self.assertEqual(calls.read_text().splitlines(), ["scale", "text", "text"])

    def test_orphaned_worker_group_exits(self):
        helper = """import os, subprocess, sys
from gpu_pipeline.worker_guard import guarded
cmd = [sys.executable, '-c', 'import time; time.sleep(30)']
proc = subprocess.Popen(guarded(cmd), start_new_session=True)
print(proc.pid, flush=True)
proc.wait()
"""
        parent = subprocess.Popen([sys.executable, "-c", helper], stdout=subprocess.PIPE)
        self.addCleanup(parent.stdout.close)
        self.addCleanup(self.stop, parent)
        group = int(parent.stdout.readline())
        time.sleep(.3)
        os.killpg(group, 0)
        self.stop(parent)

        def gone():
            try:
                os.killpg(group, 0)
            except ProcessLookupError:
                return True
            except PermissionError:
                # macOS may deny a group probe during final reaping. Retry
                # within until's deadline and require ESRCH to confirm exit.
                return False
            return False

        self.until(gone)
