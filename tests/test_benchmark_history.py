import json
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from history import append_run, load_history, render_html


def sample_run(iterations=10):
    stats = {"mean_ms": 1.25, "p50_ms": 1.0, "p95_ms": 2.0}
    return {
        "benchmark": "gpu-pipeline-overhead", "iterations": iterations,
        "inference_delay_ms": 0, "pipeline_submit": stats,
        "unix_socket_client_round_trip": stats,
    }


class BenchmarkHistoryTests(unittest.TestCase):
    def test_runs_append_with_monotonic_versions_and_render(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            history_path = root / "history.json"
            first = append_run(history_path, sample_run())
            second = append_run(history_path, sample_run(20))
            runs = load_history(history_path)
            self.assertEqual((first["run_version"], second["run_version"]), ("000001", "000002"))
            self.assertEqual(len(runs), 2)
            self.assertTrue(runs[0]["recorded_at"].endswith("+00:00"))
            page = root / "index.html"
            render_html(runs, page)
            content = page.read_text()
            self.assertIn("GPU Pipeline Benchmark History", content)
            self.assertIn("v000002", content)
            self.assertIn("2 run(s)", content)

    def test_unknown_history_schema_fails_clearly(self):
        with tempfile.TemporaryDirectory() as directory:
            history_path = Path(directory) / "history.json"
            history_path.write_text(json.dumps({"schema_version": 99, "runs": []}))
            with self.assertRaisesRegex(ValueError, "Unsupported benchmark history schema"):
                load_history(history_path)

    def test_all_models_history_renders_success_fail_and_unsupported_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "index.html"
            render_html([{
                "mode": "all-local-models", "run_version": "000001", "recorded_at": "now",
                "catalog_count": 3, "completed_count": 1, "failed_count": 1, "unsupported_count": 1,
                "steady_state_wall_latency": {"mean_ms": 5.0, "p95_ms": 5.0},
                "model_load_latency": {"mean_ms": 2.0}, "inference_latency": {"mean_ms": 3.0},
                "model_results": [
                    {"name": "vision", "status": "completed", "modalities": ["image"],
                     "task": "vision", "runtime": "mlx-vlm", "context_type": "text+image",
                     "model_load_ms": 2.0, "inference_ms": 3.0, "wall_ms": 5.0,
                     "output_preview": "recognized"},
                    {"name": "broken", "status": "failed", "modalities": ["audio"], "error": "runtime failed"},
                    {"name": "unsupported", "status": "unsupported", "modalities": ["video"],
                     "reason": "runtime unavailable"},
                ],
            }], destination)
            page = destination.read_text()
            self.assertIn("vision", page)
            self.assertIn("unsupported", page)
            self.assertIn("runtime failed", page)
            self.assertIn("Timing breakdown and request flow", page)
            self.assertIn("latency-chart", page)
            self.assertIn("model_load_ms", page)
            self.assertIn("Wall time", page)


if __name__ == "__main__":
    unittest.main()
