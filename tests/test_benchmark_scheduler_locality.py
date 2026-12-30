import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from benchmark_scheduler_locality import FIFOPipeline, queued_case, summarize
from history import render_html


class SchedulerLocalityBenchmarkTests(unittest.TestCase):
    def test_fifo_control_chooses_oldest_queued_item(self):
        pipeline = FIFOPipeline(None)
        newer = SimpleNamespace(request=SimpleNamespace(submitted_at=2.0))
        older = SimpleNamespace(request=SimpleNamespace(submitted_at=1.0))
        pipeline._queue = [newer, older]
        self.assertIs(pipeline._choose_next(), older)

    def test_queue_shapes_cover_six_models_priorities_and_reuse(self):
        names = ["gemma", "qwen4", "qwen3", "rank", "embed", "glm"]
        late = queued_case("resident-last", names, "gemma")
        self.assertEqual(len(late), 6)
        self.assertEqual(late[-1]["model"], "gemma")
        priority = queued_case("priority-override", names, "gemma")
        self.assertEqual(priority[0]["priority"], 1)
        hotset = queued_case("hot-model-reuse", names, "gemma")
        self.assertEqual(len(hotset), 7)
        self.assertEqual(hotset[0]["model"], hotset[2]["model"])

    def test_scheduler_report_renders_policy_order_comparison(self):
        metric = summarize([.01, .02])
        run = {
            "run_version": "000010", "recorded_at": "2026-01-01T00:00:00+00:00",
            "mode": "scheduler-locality", "model": "a, b, c, d", "models": ["a", "b", "c", "d"],
            "iterations": 8, "steady_state_wall_latency": metric, "queue_latency": metric,
            "execution_latency": metric, "output_tokens_per_second": 50,
            "policy_results": [{"policy": "locality", "repetition": 1,
                "submitted_order": ["b", "c", "d", "a"], "dispatch_order": ["a", "b", "c", "d"],
                "resident_model": "a", "resident_request_dispatch_position": 1,
                "switch_load_count": 3, "switch_load_seconds": 2.5,
                "queue_latency": metric, "output_token_rate": 55}],
        }
        with tempfile.TemporaryDirectory() as directory:
            page = Path(directory) / "index.html"
            render_html([run], page)
            content = page.read_text()
            self.assertIn("scheduler locality / 4 models", content)
            self.assertIn("View 1 scheduler trial(s)", content)
            self.assertIn("a → b → c → d", content)


if __name__ == "__main__":
    unittest.main()
