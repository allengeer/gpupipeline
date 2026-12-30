"""Run with python3 tests/client_regressions.py from a macOS checkout."""
import asyncio
from contextlib import asynccontextmanager, suppress
import json
import os
from pathlib import Path
import sys
import tempfile
import tomllib
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gpu_pipeline import InferenceClient, InferenceOutput, InferencePipeline, ModelSpec, PipelineService
from gpu_pipeline.runtimes import RuntimeModel

APPS = ("World Builder", "LLM Studio", "zshart")
MODEL = "local-chat"


class Backend:
    memory_budget_bytes = 100

    def __init__(self, directory):
        self.models = {MODEL: RuntimeModel(MODEL, "mlx", str(directory), 40)}
        self.loaded = False

    def model_spec(self, model):
        return ModelSpec(model, self.models[model].memory_bytes)

    async def load_model(self, model):
        if self.loaded:
            raise RuntimeError("second model load")
        self.loaded = True

    async def unload_model(self, model):
        self.loaded = False

    async def infer(self, model, context):
        if not self.loaded:
            raise RuntimeError("model unavailable")
        prompt = context["messages"][-1]["content"]
        answer = {"Name a harbor": "Moon Quay", "Hello": "Welcome", "lst": "ls"}[prompt]
        return InferenceOutput(answer, 3, 2, 5, "runtime")


@asynccontextmanager
async def service(directory):
    path = directory / "pipeline.sock"
    server = PipelineService(InferencePipeline(Backend(directory)), path)
    task = asyncio.create_task(server.serve_forever())
    try:
        while not path.exists():
            if task.done():
                raise RuntimeError("service stopped during startup")
            await asyncio.sleep(.01)
        yield path
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


async def process(*args):
    child = await asyncio.create_subprocess_exec(*args)
    try:
        require(await child.wait() == 0, f"{Path(args[0]).name} exited {child.returncode}")
    finally:
        if child.returncode is None:
            with suppress(ProcessLookupError):
                child.kill()
            await child.wait()


async def world(path, row):
    probe = path.parent / "world"
    row["operation"] = "compile Swift client"
    async with asyncio.timeout(90):
        await process("swiftc", "-parse-as-library",
                      ROOT / "SwiftClient/Sources/GPUPipelineClient/InferenceClient.swift",
                      ROOT / "tests/WorldStudioRegression.swift", "-o", probe)
    row["operation"] = "assistant reply"
    async with asyncio.timeout(10):
        await process(probe, path)


@asynccontextmanager
async def exchange(path, message):
    reader, writer = await asyncio.open_unix_connection(path)
    try:
        writer.write(json.dumps(message).encode() + b"\n")
        await writer.drain()
        yield reader
    finally:
        writer.close()
        await writer.wait_closed()


async def studio(path, row):
    for recover in (False, True):
        request_id = str(uuid.uuid4())
        request = dict(op="submit", request_id=request_id, client="llm-studio",
                       model=MODEL, priority=1,
                       context={"messages": [{"role": "user", "content": "Hello"}]})
        row["operation"] = "submit"
        async with exchange(path, request) as reader:
            ack = json.loads(await reader.readline())
            require(ack["event"] == "accepted" and ack["request_id"] == request_id,
                    "invalid acceptance")
            if not recover:
                row["operation"] = "chat completion"
                reply = json.loads(await reader.readline())
                require(reply["event"] == "completed", "missing completion")
        if recover:
            row["operation"] = "wait after disconnect"
            async with exchange(path, dict(op="wait", request_id=request_id)) as reader:
                reply = json.loads(await reader.readline())
        result = reply["result"]
        require(result["request_id"] == request_id and result["status"] == "succeeded",
                "wrong or unsuccessful job")
        # Fields consumed by LLM Studio's OpenAI-compatible response adapter.
        message = {"role": "assistant", "content": result["output"]}
        usage = (result["input_tokens"], result["output_tokens"], result["total_tokens"])
        require(message["content"] == "Welcome" and usage == (3, 2, 5), "invalid chat or usage")


async def shell(path, row):
    row["operation"] = "local model discovery"
    client = InferenceClient(path, client_name="zshart")
    model = next(m for m in await client.models() if m["name"] == MODEL)
    location = Path(model["path"])
    require(model["runtime"] in ("mlx", "llama.cpp") and location.is_absolute()
            and location.exists() and location == path.parent, "unavailable local model")
    row["operation"] = "command suggestion"
    job = await client.submit(MODEL, {"messages": [{"role": "user", "content": "lst"}]})
    result = await job.result()
    require(not result.get("error") and result["output"] == "ls", "invalid suggestion")


CASES = dict(zip(APPS, (world, studio, shell), strict=True))


async def run(version, cases=CASES, timeout=110):
    rows = [dict(version=version, app=app, operation="startup", outcome="missing") for app in APPS]
    for row in rows:
        case = cases.get(row["app"])
        if case is None:
            continue
        try:
            with tempfile.TemporaryDirectory(dir="/tmp") as directory:
                async with asyncio.timeout(timeout if case is world else min(timeout, 10)):
                    async with service(Path(directory)) as path:
                        await case(path, row)
            row["outcome"] = "passed"
        except TimeoutError:
            row["outcome"] = "timeout"
        except Exception as exc:
            row.update(outcome="failed", detail=f"{type(exc).__name__}: {exc}")
    return rows


def report(rows, destination, summary=None):
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(rows, indent=2) + "\n")
    lines = ["| Version | App | Operation | Outcome |", "|---|---|---|---|"]
    for row in rows:
        lines.append("| {version} | {app} | {operation} | {outcome} |".format(**row))
    print(destination.read_text())
    if summary:
        with open(summary, "a") as stream:
            print("\n".join(lines), file=stream)
    return int(tuple(r["app"] for r in rows) != APPS or any(r["outcome"] != "passed" for r in rows))


if __name__ == "__main__":
    version = "v" + tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    tag = os.environ.get("RELEASE_TAG", version)
    results = asyncio.run(run(tag))
    if tag != version:
        for row in results:
            row.update(outcome="failed", operation="version check", detail=f"checkout is {version}")
    sys.exit(report(results, ROOT / "build/reports/client-regressions.json",
                    os.environ.get("GITHUB_STEP_SUMMARY")))
