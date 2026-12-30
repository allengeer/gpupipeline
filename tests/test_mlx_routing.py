import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gpu_pipeline.runtimes import RuntimeModel, LocalRuntimeBackend


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_outgoing_model(self):
        with tempfile.TemporaryDirectory() as tmp, patch("gpu_pipeline.runtimes._http_json") as http, \
                patch("gpu_pipeline.runtimes._stop_worker"), patch("gpu_pipeline.runtimes.subprocess.Popen") as spawn:
            spawn.return_value.poll.return_value = None
            paths = [Path(tmp, k).resolve() for k in ("a", "b")]
            for p in paths:
                p.mkdir()
            backend = LocalRuntimeBackend([RuntimeModel(p.name, "mlx", str(p), 1) for p in paths],
                                          log_dir=Path(tmp))
            for i, p in enumerate(paths):
                entries = [{"id": "cached"}]
                entries.insert(i, {"id": str(p)})
                http.side_effect = [{"data": entries}, {"choices": [{"message": {"content": "ok"}}]}]
                await backend.load_model(p.name)
                await backend.infer(p.name, "show files")
                self.assertEqual(http.call_args.args[1]["model"], str(p))
            await backend.unload_model("b")
            for entries in ([], [{"id": "cached"}], [{"id": str(paths[0])}] * 2):
                http.reset_mock()
                http.side_effect = [{"data": entries}]
                with self.assertRaisesRegex(RuntimeError, "configured model"):
                    await backend.load_model("a")
                self.assertEqual(http.call_count, 1)
                self.assertFalse(backend.is_model_loaded("a"))
