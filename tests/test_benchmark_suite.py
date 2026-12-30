import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
import benchmark_suite
from history import render_html


class BenchmarkSuiteTests(unittest.TestCase):
    def test_prompt_builder_produces_requested_size(self):
        self.assertEqual(len(benchmark_suite.make_prompt("abc", 101)), 101)

    def test_stats_include_tail_latency(self):
        result = benchmark_suite.stats([0.001, 0.002, 0.003, 0.004, 0.020])
        self.assertEqual(result["count"], 5)
        self.assertEqual(result["max_ms"], 20)
        self.assertGreaterEqual(result["p95_ms"], result["p50_ms"])

    def test_percentile_interpolates_small_samples(self):
        result = benchmark_suite.stats([0.010, 0.020])
        self.assertAlmostEqual(result["p50_ms"], 15.0)
        self.assertAlmostEqual(result["p95_ms"], 19.5)

    def test_html_renders_suite_matrix_details(self):
        run = {
            "run_version": "000001", "recorded_at": "2026-01-01T00:00:00+00:00",
            "mode": "real-runtime-suite", "model": "fake", "iterations": 2,
            "steady_state_wall_latency": benchmark_suite.stats([0.01, 0.02]),
            "queue_latency": benchmark_suite.stats([0.001, 0.001]),
            "execution_latency": benchmark_suite.stats([0.009, 0.019]),
            "model_results": [{"model": "fake", "status": "completed",
                "cold_first_request": {"wall_ms": 1000},
                "scenarios": [{"prompt_characters": 128, "max_tokens": 32, "concurrency": 2,
                    "requests": 2, "wall_latency": benchmark_suite.stats([0.01, 0.02]),
                    "queue_latency": benchmark_suite.stats([0.001, 0.002]),
                    "inference_latency": benchmark_suite.stats([0.009, 0.019]),
                    "output_token_rate": 50}]}],
        }
        with tempfile.TemporaryDirectory() as directory:
            page = Path(directory) / "index.html"
            render_html([run], page)
            text = page.read_text()
            self.assertIn("View 1 workload result row(s)", text)
            self.assertIn("Output tokens/sec", text)
            self.assertIn("128", text)


if __name__ == "__main__":
    unittest.main()
