import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gpu_pipeline import InferenceClient, InferenceOutput, InferencePipeline, InferenceRequest, ModelSpec, PipelineService
from gpu_pipeline.pipeline import PipelineConfig, _Queued
from gpu_pipeline.runtimes import LocalRuntimeBackend, RuntimeModel


class FakeBackend:
    memory_budget_bytes = 100

    def __init__(self):
        self.loaded = set()
        self.events = []

    def model_spec(self, model):
        try:
            memory = {"small": 40, "large": 80}[model]
        except KeyError as exc:
            raise ValueError(f"Unknown model {model!r}") from exc
        return ModelSpec(model, memory, load_seconds=1)

    async def load_model(self, model):
        self.events.append(("load", model))
        self.loaded.add(model)

    async def unload_model(self, model):
        self.events.append(("unload", model))
        self.loaded.remove(model)

    async def infer(self, model, context):
        self.events.append(("infer", model, context))
        await asyncio.sleep(0)
        return f"{model}:{context}"


class FailingBackend(FakeBackend):
    async def infer(self, model, context):
        if context == "fail":
            raise ValueError("intentional failure")
        return await super().infer(model, context)


class PipelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_submit_and_callback(self):
        backend = FakeBackend()
        pipeline = InferencePipeline(backend)
        notified = []
        result = await pipeline.submit(InferenceRequest("small", "hello"), notified.append)
        self.assertEqual(result.output, "small:hello")
        self.assertEqual(notified, [result])
        await pipeline.close(unload_models=True)
        self.assertEqual(backend.loaded, set())

    async def test_result_includes_token_usage_and_timings(self):
        class UsageBackend(FakeBackend):
            async def infer(self, model, context):
                return InferenceOutput("answer", 25, 4, 29, "runtime")

        pipeline = InferencePipeline(UsageBackend())
        result = await pipeline.submit(InferenceRequest("small", "question"))
        self.assertEqual((result.input_tokens, result.output_tokens, result.total_tokens), (25, 4, 29))
        self.assertEqual(result.token_count_source, "runtime")
        self.assertGreaterEqual(result.total_seconds, result.execution_seconds)
        self.assertGreaterEqual(result.execution_seconds, result.inference_seconds)
        self.assertGreaterEqual(result.model_load_seconds, 0)
        await pipeline.close()

    async def test_switch_saving_pulls_matching_model_ahead_of_fifo(self):
        class CostBackend(FakeBackend):
            def model_spec(self, model):
                return ModelSpec(model, 40, load_seconds=10, inference_seconds=1)

        pipeline = InferencePipeline(CostBackend())
        pipeline._resident["small"] = 40
        loop = asyncio.get_running_loop()
        def queued(model, priority=0):
            request = InferenceRequest(model, "x", priority=priority, submitted_at=asyncio.get_running_loop().time())
            return _Queued(request, loop.create_future(), None, None)

        older_other_model = queued("large")
        later_resident_model = queued("small")
        pipeline._queue.extend([older_other_model, later_resident_model])
        self.assertIs(pipeline._choose_next(), later_resident_model)

    async def test_high_priority_fifo_item_wins_over_switch_saving(self):
        class CostBackend(FakeBackend):
            def model_spec(self, model):
                return ModelSpec(model, 40, load_seconds=10, inference_seconds=1)

        pipeline = InferencePipeline(CostBackend())
        pipeline._resident["small"] = 40
        loop = asyncio.get_running_loop()
        def queued(model, priority=0):
            request = InferenceRequest(model, "x", priority=priority, submitted_at=asyncio.get_running_loop().time())
            return _Queued(request, loop.create_future(), None, None)

        older_high_priority = queued("large", priority=25)
        later_resident_model = queued("small")
        pipeline._queue.extend([older_high_priority, later_resident_model])
        self.assertIs(pipeline._choose_next(), older_high_priority)

    async def test_memory_budget_evicts_lru_model(self):
        backend = FakeBackend()
        pipeline = InferencePipeline(backend)
        await pipeline.submit(InferenceRequest("small", 1))
        await pipeline.submit(InferenceRequest("large", 2))
        self.assertIn(("unload", "small"), backend.events)
        self.assertEqual(pipeline.resident_models, ("large",))
        await pipeline.close()

    async def test_resident_pair_is_reused_when_backend_allows_two_slots(self):
        class TwoSlotBackend(FakeBackend):
            max_resident_models = 2

            def model_spec(self, model):
                if model in {"small", "second"}:
                    return ModelSpec(model, 40, load_seconds=1)
                return super().model_spec(model)

            async def unload_model(self, model):
                self.events.append(("unload", model))
                self.loaded.discard(model)

        backend = TwoSlotBackend()
        pipeline = InferencePipeline(backend)
        for model in ("small", "second", "small", "second"):
            result = await pipeline.submit(InferenceRequest(model, "x"))
            self.assertEqual(result.status.value, "succeeded")
        self.assertEqual([event for event in backend.events if event[0] == "load"],
                         [("load", "small"), ("load", "second")])
        self.assertEqual(pipeline.resident_models, ("small", "second"))
        await pipeline.close(unload_models=True)

    async def test_dispatch_cost_recognizes_any_loaded_model_in_resident_set(self):
        class TwoSlotBackend(FakeBackend):
            max_resident_models = 2

            def model_spec(self, model):
                return ModelSpec(model, 40, load_seconds=10, inference_seconds=2)

        pipeline = InferencePipeline(TwoSlotBackend())
        pipeline._resident.update({"small": 40, "second": 40})
        loop = asyncio.get_running_loop()
        now = loop.time()
        items = [_Queued(InferenceRequest(name, "x", submitted_at=now), loop.create_future(), None, None)
                 for name in ("small", "second")]
        # Both are warm, so only the two two-second inference costs accrue.
        self.assertAlmostEqual(pipeline._completion_cost(items, now), 6.0)

    async def test_oversized_model_returns_failure(self):
        backend = FakeBackend()
        backend.model_spec = lambda model: ModelSpec(model, 101)
        pipeline = InferencePipeline(backend)
        result = await pipeline.submit(InferenceRequest("oversized", None))
        self.assertEqual(result.status.value, "failed")
        self.assertIn("MemoryError", result.error)
        await pipeline.close()

    async def test_unix_socket_client_receives_completion(self):
        class UsageBackend(FakeBackend):
            async def infer(self, model, context):
                return InferenceOutput("small:hello", 11, 3, 14, "runtime")

        backend = UsageBackend()
        pipeline = InferencePipeline(backend)
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "service.sock"
            service = PipelineService(pipeline, socket_path)
            server_task = asyncio.create_task(service.serve_forever())
            for _ in range(100):
                if socket_path.exists():
                    break
                await asyncio.sleep(0.01)
            client = InferenceClient(socket_path, client_name="test-client")
            result = await client.infer("small", {"prompt": "hello"})
            self.assertEqual(result["status"], "succeeded")
            self.assertEqual(result["output"], "small:hello")
            self.assertEqual((result["input_tokens"], result["output_tokens"], result["total_tokens"]), (11, 3, 14))
            self.assertEqual(result["token_count_source"], "runtime")
            self.assertGreaterEqual(result["total_seconds"], result["execution_seconds"])
            status = await client.get(result["request_id"])
            self.assertEqual(status["status"], "succeeded")
            server_task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await server_task

    async def test_loads_model_once_while_resident(self):
        backend = FakeBackend()
        pipeline = InferencePipeline(backend)
        await asyncio.gather(*(pipeline.submit(InferenceRequest("small", i)) for i in range(5)))
        self.assertEqual([event for event in backend.events if event[:2] == ("load", "small")], [("load", "small")])
        await pipeline.close()

    async def test_failure_is_returned_and_worker_keeps_running(self):
        backend = FailingBackend()
        pipeline = InferencePipeline(backend)
        failed, passed = await asyncio.gather(
            pipeline.submit(InferenceRequest("small", "fail")),
            pipeline.submit(InferenceRequest("small", "ok")),
        )
        self.assertEqual(failed.status.value, "failed")
        self.assertIn("ValueError: intentional failure", failed.error)
        self.assertEqual(passed.output, "small:ok")
        await pipeline.close()

    async def test_close_unloads_all_resident_models(self):
        backend = FakeBackend()
        pipeline = InferencePipeline(backend)
        await pipeline.submit(InferenceRequest("small", 1))
        await pipeline.close(unload_models=True)
        self.assertEqual(backend.loaded, set())
        with self.assertRaisesRegex(RuntimeError, "closed"):
            await pipeline.submit(InferenceRequest("small", 2))

    async def test_queue_limit_rejects_excess_request(self):
        class SlowBackend(FakeBackend):
            async def infer(self, model, context):
                await asyncio.sleep(0.03)
                return context

        pipeline = InferencePipeline(SlowBackend(), PipelineConfig(max_queue_size=1))
        first = asyncio.create_task(pipeline.submit(InferenceRequest("small", 1)))
        await asyncio.sleep(0.005)
        second = asyncio.create_task(pipeline.submit(InferenceRequest("small", 2)))
        await asyncio.sleep(0.005)
        with self.assertRaises(asyncio.QueueFull):
            await pipeline.submit(InferenceRequest("small", 3))
        await asyncio.gather(first, second)
        await pipeline.close()


class ServiceProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "service.sock"
        self.backend = FakeBackend()
        self.backend.models = {
            "small": type("Model", (), {"runtime": "fake", "path": "", "memory_bytes": 40, "context_size": 0})()
        }
        self.pipeline = InferencePipeline(self.backend)
        self.service = PipelineService(self.pipeline, self.path)
        self.task = asyncio.create_task(self.service.serve_forever())
        for _ in range(200):
            if self.path.exists():
                break
            await asyncio.sleep(0.005)

    async def asyncTearDown(self):
        self.task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await self.task
        self.temp.cleanup()

    async def test_ping_status_and_models(self):
        client = InferenceClient(self.path)
        response, _, writer = await client._call({"op": "ping"})
        writer.close()
        self.assertTrue(response["ok"])
        status = await client.status()
        self.assertEqual(status["queued"], 0)
        self.assertEqual(status["resident_models"], [])
        self.assertEqual(status["jobs"], 0)
        self.assertIsNone(status["active_model"])
        self.assertIsNone(status["loading_model"])
        self.assertEqual(status["memory_budget_bytes"], self.backend.memory_budget_bytes)
        self.assertEqual(status["queue"], [])
        self.assertEqual([model["name"] for model in status["models"]], ["small"])
        self.assertEqual((await client.models())[0]["name"], "small")

    async def test_unknown_model_and_duplicate_id_are_rejected(self):
        client = InferenceClient(self.path)
        with self.assertRaisesRegex(RuntimeError, "Unknown model"):
            await client.submit("missing", "hello")
        handle = await client.submit("small", "one", request_id="same")
        with self.assertRaisesRegex(RuntimeError, "duplicate request_id"):
            await client.submit("small", "two", request_id="same")
        self.assertEqual((await handle.result())["status"], "succeeded")

    async def test_get_unknown_id_returns_error(self):
        with self.assertRaisesRegex(RuntimeError, "unknown request_id"):
            await InferenceClient(self.path).get("missing")


class RuntimeAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_infer_builds_openai_payload_and_extracts_content(self):
        class Process:
            def poll(self): return None

        class Log:
            pass

        model = RuntimeModel("qwen3-local", "mlx", "/model", 1)
        backend = LocalRuntimeBackend([model], log_dir=Path(tempfile.gettempdir()))
        backend._active = type("Active", (), {
            "model": model, "process": Process(), "base_url": "http://localhost/v1",
            "api_model": "actual-id", "token": None,
        })()
        captured = {}
        def fake_http(url, payload, token, timeout):
            captured.update(url=url, payload=payload, token=token, timeout=timeout)
            return {
                "choices": [{"message": {"content": "answer"}}],
                "usage": {"prompt_tokens": 42, "completion_tokens": 7, "total_tokens": 49},
            }
        with patch("gpu_pipeline.runtimes._http_json", side_effect=fake_http):
            result = await backend.infer("qwen3-local", {"prompt": "hi", "options": {"max_tokens": 12}})
        self.assertEqual(result.text, "answer")
        self.assertEqual(result.input_tokens, 42)
        self.assertEqual(result.output_tokens, 7)
        self.assertEqual(result.total_tokens, 49)
        self.assertEqual(result.token_count_source, "runtime")
        self.assertEqual(captured["payload"]["model"], "actual-id")
        self.assertEqual(captured["payload"]["messages"], [{"role": "user", "content": "hi"}])
        self.assertEqual(captured["payload"]["max_tokens"], 12)
        self.assertEqual(captured["payload"]["chat_template_kwargs"], {"enable_thinking": False})

    async def test_infer_rejects_invalid_context_and_unloaded_runtime(self):
        backend = LocalRuntimeBackend([], log_dir=Path(tempfile.gettempdir()))
        with self.assertRaisesRegex(RuntimeError, "not loaded"):
            await backend.infer("model", "hello")
        class Process:
            def poll(self): return None
        model = RuntimeModel("m", "mlx", "/model", 1)
        backend._active = type("Active", (), {"model": model, "process": Process()})()
        with self.assertRaisesRegex(ValueError, "non-empty array"):
            await backend.infer("m", {"messages": []})

    async def test_embedding_task_uses_embeddings_endpoint(self):
        class Process:
            def poll(self): return None
        model = RuntimeModel("embed", "llama.cpp", "/model", 1, task="embedding")
        backend = LocalRuntimeBackend([model], log_dir=Path(tempfile.gettempdir()))
        backend._active = type("Active", (), {
            "model": model, "process": Process(), "base_url": "http://localhost/v1",
            "api_model": "embed-id", "token": None,
        })()
        captured = {}
        def fake_http(url, payload, token, timeout):
            captured.update(url=url, payload=payload)
            return {"data": [{"embedding": [0.1, 0.2]}], "usage": {"prompt_tokens": 7}}
        with patch("gpu_pipeline.runtimes._http_json", side_effect=fake_http):
            result = await backend.infer("embed", {"input": "semantic search"})
        self.assertEqual(captured["url"], "http://localhost/v1/embeddings")
        self.assertEqual(captured["payload"]["input"], "semantic search")
        self.assertEqual(result.text, [0.1, 0.2])
        self.assertEqual(result.input_tokens, 7)

    async def test_rerank_task_uses_rerank_endpoint(self):
        class Process:
            def poll(self): return None
        model = RuntimeModel("rank", "llama.cpp", "/model", 1, task="rerank")
        backend = LocalRuntimeBackend([model], log_dir=Path(tempfile.gettempdir()))
        backend._active = type("Active", (), {
            "model": model, "process": Process(), "base_url": "http://localhost/v1",
            "api_model": "rank-id", "token": None,
        })()
        captured = {}
        def fake_http(url, payload, token, timeout):
            captured.update(url=url, payload=payload)
            return {"results": [{"index": 0, "relevance_score": 0.9}],
                    "usage": {"prompt_tokens": 17}}
        with patch("gpu_pipeline.runtimes._http_json", side_effect=fake_http):
            result = await backend.infer("rank", {"query": "q", "documents": ["d"]})
        self.assertEqual(captured["url"], "http://localhost/v1/rerank")
        self.assertEqual(captured["payload"]["documents"], ["d"])
        self.assertEqual(result.text[0]["relevance_score"], 0.9)
        self.assertEqual(result.input_tokens, 17)

    async def test_ltx_encoder_task_uses_encode_endpoint(self):
        class Process:
            def poll(self): return None
        model = RuntimeModel("gemma4", "mlx", "/model", 1, task="ltx-encoder")
        backend = LocalRuntimeBackend([model], log_dir=Path(tempfile.gettempdir()))
        backend._active = type("Active", (), {
            "model": model, "process": Process(), "base_url": "http://localhost/v1",
            "api_model": "ltx-gemma", "token": None,
        })()
        captured = {}
        def fake_http(url, payload, token, timeout):
            captured.update(url=url, payload=payload)
            return {"summary": {"encoded_tokens": 12, "layer_count": 49},
                    "usage": {"input_tokens": 12, "total_tokens": 12}}
        with patch("gpu_pipeline.runtimes._http_json", side_effect=fake_http):
            result = await backend.infer("gemma4", {"input": "a prompt", "max_length": 32})
        self.assertEqual(captured["url"], "http://localhost/v1/encode")
        self.assertEqual(captured["payload"], {"input": "a prompt", "max_length": 32})
        self.assertEqual(result.text["layer_count"], 49)
        self.assertEqual(result.input_tokens, 12)

    async def test_multimodal_chat_accepts_image_audio_and_video_frame_paths(self):
        import base64
        class Process:
            def poll(self): return None
        model = RuntimeModel("vision", "llama.cpp", "/model", 1, task="multimodal-chat",
                             mmproj_path="/projector", modalities=("text", "image", "audio", "video"))
        backend = LocalRuntimeBackend([model], log_dir=Path(tempfile.gettempdir()))
        backend._active = type("Active", (), {
            "model": model, "process": Process(), "base_url": "http://localhost/v1",
            "api_model": "vision-id", "token": None,
        })()
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "pixel.png"
            image.write_bytes(b"fake-image")
            audio = Path(directory) / "sample.wav"
            audio.write_bytes(b"fake-audio")
            captured = {}
            def fake_http(url, payload, token, timeout):
                captured.update(url=url, payload=payload)
                return {"choices": [{"message": {"content": "seen"}}],
                        "usage": {"prompt_tokens": 5, "completion_tokens": 1}}
            with patch("gpu_pipeline.runtimes._http_json", side_effect=fake_http):
                result = await backend.infer("vision", {
                    "text": "inspect these inputs", "image": str(image), "audio": str(audio),
                    "video_frames": [str(image)], "options": {"max_tokens": 8},
                })
        self.assertEqual(result.text, "seen")
        parts = captured["payload"]["messages"][0]["content"]
        self.assertEqual([part["type"] for part in parts],
                         ["text", "image_url", "input_audio", "image_url"])
        self.assertTrue(parts[1]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertEqual(base64.b64decode(parts[2]["input_audio"]["data"]), b"fake-audio")

    async def test_typed_media_rejects_missing_path_with_specific_error(self):
        with self.assertRaisesRegex(FileNotFoundError, "media input file does not exist"):
            from gpu_pipeline.runtimes import _normalize_chat_context
            _normalize_chat_context({"image": "/no/such/image.png"})

    async def test_mlx_vlm_task_preserves_typed_local_image_context(self):
        class Process:
            def poll(self): return None
        model = RuntimeModel("ocr", "mlx-vlm", "/model", 1, task="vision", modalities=("image", "text"))
        backend = LocalRuntimeBackend([model], log_dir=Path(tempfile.gettempdir()))
        backend._active = type("Active", (), {
            "model": model, "process": Process(), "base_url": "http://localhost/v1",
            "api_model": "ocr", "token": None,
        })()
        captured = {}
        def fake_http(url, payload, token, timeout):
            captured.update(url=url, payload=payload)
            return {"output": "recognized words"}
        with patch("gpu_pipeline.runtimes._http_json", side_effect=fake_http):
            result = await backend.infer("ocr", {"text": "read", "image": {"path": "/tmp/test.png"}})
        self.assertEqual(captured["url"], "http://localhost/v1/infer")
        self.assertEqual(captured["payload"]["image"]["path"], "/tmp/test.png")
        self.assertEqual(result.text, "recognized words")

    def test_runtime_config_allows_empty_catalog_for_portable_install(self):
        from gpu_pipeline.runtimes import load_runtime_config
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.json"
            config.write_text(json.dumps({"memory_budget_bytes": 0, "models": []}))
            models, budget = load_runtime_config(config)
            self.assertEqual(models, [])
            self.assertGreater(budget, 0)


if __name__ == "__main__":
    unittest.main()
