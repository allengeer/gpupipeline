"""Paired 20-job bursts. Run from the checkout in the image/Core ML runtime venv."""
import asyncio
import json
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gpu_pipeline.pipeline import InferencePipeline, PipelineConfig
from gpu_pipeline.runtimes import LocalRuntimeBackend, load_runtime_config
from gpu_pipeline.service import default_paths
from gpu_pipeline.types import InferenceRequest, RequestStatus

OUT = Path("build/mixed-queue")
MODELS = dict(E="Qwen3-Embedding-0.6B", R="Qwen3-Reranker-0.6B",
              D="Depth-Anything-V2-Small-CoreML", F="RIFE-4.25",
              U="Real-ESRGAN-x4plus")
# One-based priority positions. Each job uses independent, pre-existing inputs.
CASES = {
    "Sports highlights": ("ERDFU" * 4, {}, "finish line replay"),
    "Product catalog": ("EERUDEERUDEERUDFERUD", {8: 3, 18: 3}, "red commuter bike"),
    "Live newsroom": ("FFDEURFFDERUFFDEURFF", {6: 8, 11: 8, 20: 8}, "evening train arrival"),
    "Property tours": ("DDUUEFRDDUUEFRDDUUER", {17: 5}, "sunlit corner room"),
    "Archive backfill": ("EEEE" "RRRR" "DDDD" "FFFF" "UUUU", {}, "historic city footage"),
}


def requests_for(case):
    order, priorities, query = CASES[case]
    assert len(order) == 20 and set(order) == set(MODELS)
    jobs = []
    for i, key in enumerate(order, 1):
        size = (96, 128, 160)[i % 3]
        paths = []
        if key in "DFU":
            for offset in range(2 if key == "F" else 1):
                path = OUT / f"frame-{i}-{offset}.png"
                image = Image.new("RGB", (size, size), (31, 72, 94))
                draw = ImageDraw.Draw(image)
                x = i * 2 + offset * 8
                draw.rectangle((0, size // 2, size, size), fill="tan")
                draw.ellipse((x, 24, x + 36, 60), fill="coral")
                image.save(path)
                paths.append(str(path.resolve()))
        if key == "E":
            context = {"input": f"{query}, clip {i}, camera {i % 3}"}
        elif key == "R":
            context = {"query": query, "documents": [
                f"{query} from camera {i}", "weather forecast", "marathon start",
                "bicycle repairs", "room with windows", "station platform"][:3 + i % 4]}
        elif key == "F":
            context = dict(frame1=paths[0], frame2=paths[1], timestep=(1 + i % 3) / 4)
        else:
            context = {"image": paths[0]}
        jobs.append(InferenceRequest(MODELS[key], context, request_id=str(i),
                                     priority=priorities.get(i, 0)))
    return jobs


class Burst(InferencePipeline):
    async def _run(self):
        await self.ready.wait()
        await super()._run()

    def _choose_next(self):
        item = super()._choose_next()
        self.dispatch.append(int(item.request.request_id))
        return item


async def trial(case, policy, models, budget):
    jobs = requests_for(case)
    backend = LocalRuntimeBackend(models, log_dir=OUT / "logs")
    backend.memory_budget_bytes = budget
    config = PipelineConfig(lookahead_requests=1) if policy == "FIFO" else PipelineConfig()
    pipeline = Burst(backend, config)
    pipeline.ready = asyncio.Event()
    pipeline.dispatch = []
    tasks = [asyncio.create_task(pipeline.submit(job)) for job in jobs]
    try:
        await asyncio.sleep(0)
        depth = pipeline.queued_count
        if depth != 20:
            raise RuntimeError(f"Unexpected queue depth {depth}")
        start = time.perf_counter()
        pipeline.ready.set()
        results = await asyncio.gather(*tasks)
        elapsed = time.perf_counter() - start
        records = []
        for job, result in zip(jobs, results):
            if result.status != RequestStatus.SUCCEEDED or not result.output:
                raise RuntimeError(f"{job.model}: {result.error or 'empty output'}")
            if job.model == MODELS["U"]:
                path = Path(result.output["path"])
                if path.parent != Path.home() / "Library/Application Support/GPU Pipeline/generated-images":
                    raise ValueError("Unexpected image location")
                with Image.open(path) as image:
                    image.verify()
                if path.match("upscale-*.png"):
                    path.unlink()
            records.append(dict(priority=job.priority, latency=result.total_seconds,
                                load=result.model_load_seconds, inference=result.inference_seconds,
                                queued=result.queued_seconds))
        return dict(case=case, policy=policy, depth=depth, order=CASES[case][0],
                    dispatch=pipeline.dispatch, seconds=elapsed, jobs=records)
    finally:
        pipeline.ready.set()
        await pipeline.close(unload_models=True)


def summarize(rows):
    """Verify paired dispatch traces before reporting throughput."""
    totals = {"FIFO": 0.0, "Default": 0.0}
    for case, (order, _, _) in CASES.items():
        times = {"FIFO": 0.0, "Default": 0.0}
        seen = set()
        for row in rows:
            if row["case"] != case:
                continue
            dispatch = row["dispatch"]
            policy = row["policy"]
            positions = list(range(1, 21))
            if (sorted(dispatch) != positions or row["depth"] != 20
                    or row["order"] != order or len(row["jobs"]) != 20
                    or (policy == "FIFO" and dispatch != positions)):
                raise ValueError(f"Invalid dispatch trace for {case}")
            pair = (row["round"], policy)
            if pair in seen:
                raise ValueError(f"Duplicate run for {case}")
            seen.add(pair)
            times[policy] += row["seconds"]
            totals[policy] += row["seconds"]
        if seen != {(n, p) for n in (1, 2) for p in times}:
            raise ValueError(f"Incomplete comparison for {case}")
        fifo, default = times["FIFO"] / 2, times["Default"] / 2
        print(f"{case}: mean FIFO {fifo:.3f}s, default {default:.3f}s, {fifo/default:.2f}x")
    print(f"Overall throughput ratio: {totals['FIFO']/totals['Default']:.2f}x")


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    models, budget = load_runtime_config(default_paths()[0])
    models = [m for m in models if m.name in MODELS.values()]
    if len(models) != 5:
        raise ValueError(f"Configure all five models: {MODELS}")
    for case in CASES:
        requests_for(case)
    rows = []
    for n, policies in enumerate([("FIFO", "Default"), ("Default", "FIFO")], 1):
        for case in CASES:
            for policy in policies:
                row = await trial(case, policy, models, budget)
                rows.append(dict(round=n, **row))
                (OUT / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
                print(n, case, policy, round(row["seconds"], 3), row["dispatch"], flush=True)
    summarize(rows)


if __name__ == "__main__":
    asyncio.run(main())
