import importlib.util
from pathlib import Path
import plistlib
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("activation", Path(__file__).parents[1]/"packaging/activate.py")
activation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(activation)


class ActivationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root/"VERSION").write_text("0.9.0")
        self.agent = self.root/"test.plist"
        self.old = plistlib.dumps({"EnvironmentVariables":{"GPU_PIPELINE_RELEASE":"0.8.1"}})
        self.agent.write_bytes(self.old)
        self.calls = []
        self.enterContext(patch.multiple(activation, HOME=self.root, AGENT=self.agent,
            reload_agent=self.calls.append, prepare=lambda *args: b"new",
            request=lambda op: {"models":[{"name":"test"}], "service_version":"0.8.1", "handoff_supported":True, "ready":True}))

    def test_postflight_rollback(self):
        with patch.object(activation, "healthy", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "postflight"):
                activation.activate(self.root)
        self.assertEqual(self.calls, [b"new", self.old])

    def test_recovery(self):
        (self.root/"pending-update.plist").write_bytes(self.old)
        activation.activate(self.root)
        self.assertEqual(self.calls, [self.old])

    def test_busy(self):
        with patch.object(activation, "request", return_value={"models":[], "handoff_supported":True, "ready":False}), patch.object(activation.time, "sleep"):
            with self.assertRaises(TimeoutError):
                activation.activate(self.root)
        self.assertFalse(self.calls)

    def test_no_downgrade(self):
        (self.root/"VERSION").write_text("0.7.0")
        activation.activate(self.root)
        self.assertFalse(self.calls)

    def test_unhealthy_rollback_retains_backup(self):
        with patch.object(activation, "healthy", return_value=False), patch.object(
                activation, "wait_for_service", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "backup retained"):
                activation.activate(self.root)
        self.assertEqual((self.root/"pending-update.plist").read_bytes(), self.old)

    def test_versionless_legacy_service(self):
        with patch.object(activation, "request", side_effect=[{}, {"models":[{"name":"test"}]}]):
            self.assertTrue(activation.wait_for_service("0.8.1", {"test"}))


class LaunchTests(unittest.TestCase):
    def test_bootstrap_retry(self):
        import subprocess
        for code, attempts in ((5, 3), (5, 5), (77, 1)):
            with self.subTest(code=code, attempts=attempts), patch.object(
                    activation, "atomic") as write, patch.object(
                    activation.time, "sleep") as sleep, patch.object(
                    activation.subprocess, "run") as run:
                failure = subprocess.CalledProcessError(code, "bootstrap")
                ok = subprocess.CompletedProcess([], 0)
                run.side_effect = [ok, ok] + [failure] * (attempts-1) + [ok if attempts==3 else failure]
                if attempts == 3:
                    activation.reload_agent(b"test")
                else:
                    with self.assertRaises(subprocess.CalledProcessError):
                        activation.reload_agent(b"test")
                write.assert_called_once()
                self.assertEqual(sleep.call_count, attempts-1)
                self.assertEqual(run.call_count, attempts+2)
