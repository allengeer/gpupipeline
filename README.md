# GPU Pipeline

**120 inference requests in 49.1% less time on M4 Max**

[0.10.0 development build](docs/release-0.10.0.md) · Menu bar service controls and model rescanning

[0.9.0 release candidate](docs/release-0.9.0.md) · Upgrade steps, checkpoint support and measured render times

<a href="https://github.com/cogforce/gpupipeline/wiki/Mixed-Queue-Experiment">
  <img width="100%" src="docs/benchmarks/robot-race.png" alt="A sweating old robot struggles with eight alternating blocks. The GPU Pipeline robot races ahead carrying four blue blocks on one tray and four orange blocks on the other.">
</a>

GPU Pipeline gives your apps a shared queue for local AI inference on Apple Silicon. It can run jobs that use the model already in memory before switching models, while accounting for priority and how long each job has waited.

In our [M4 Max retrieval benchmark](#retrieval-benchmark-on-apple-m4-max), GPU Pipeline completed the same 120 requests in **25.61 seconds instead of 50.35** by cutting model loads from 84 to 40 compared with first-in, first-out scheduling.

**[See the benchmarks](https://github.com/cogforce/gpupipeline/wiki/Benchmarks)** · [Help us benchmark on different devices!](https://github.com/cogforce/gpupipeline/wiki/Benchmarks#help-us-benchmark-on-different-devices)

## Install with Homebrew

Use the [shared Homebrew tap](https://github.com/cogforce/brews) on Apple Silicon with macOS 14 or later.

```sh
brew tap cogforce/brews https://github.com/cogforce/brews.git
brew trust --cask cogforce/brews/gpu-pipeline
brew install --cask cogforce/brews/gpu-pipeline
```

Skip the trust command if your Homebrew version doesn’t support it. If you already installed GPU Pipeline outside Homebrew, keep using the original installer. For a previous tap, see the [migration guide](https://github.com/cogforce/brews#moving-from-separate-taps).

### Manage the Homebrew installation

Quit clients and finish active jobs before upgrading. Check whether LLM Studio or another client still needs the service before removing it.

To upgrade, run

```sh
brew update
brew upgrade --cask cogforce/brews/gpu-pipeline
```

To uninstall, run `brew uninstall --cask cogforce/brews/gpu-pipeline`. Keep the [shared tap](https://github.com/cogforce/brews) if you use its other casks. [View the cask definition](https://github.com/cogforce/brews/blob/main/Casks/gpu-pipeline.rb).

## Editing images with Klein and LoRAs

Open **Monitor and Image Editor** from the menu bar, then **Image Editor**. Configure a Klein GGUF checkpoint, matching VAE and text encoder first. Choose **Scan folders** to preview local LoRAs. Confirm the checkpoint family of uncertain matches before using them.

Add reference images in prompt order. Add several layers to blend styles in one pass, or choose **Add stage** to edit the preceding result. Save a recipe to reuse the inputs and settings. See [adapter setup, compatibility and client examples](docs/app-adoption.md#klein-image-recipes).

## Current implementation

GPU Pipeline runs as a per-user service. Clients connect over a permission-restricted Unix domain socket. The service manages model processes and runs one inference request at a time.

- `llama.cpp` models are started with `llama-server`, Metal layers enabled by the configured GPU-layer count, and a private loopback API key.
- MLX models are started with `mlx_lm.server`.
- The client-facing interface is newline-delimited JSON over a Unix socket. The runtime adapters use each runtime's OpenAI-compatible loopback API internally.
- Only one model runtime is resident at a time. Requests use the bounded load-aware dispatch policy below.
- A completion result remains queryable for the life of the service. A client can disconnect after acceptance and reconnect with the returned request ID.
- Results include input, output, and total token counts when the runtime reports usage, plus queue, model-load, inference, execution, and end-to-end timings.
- Model memory values are estimates. Give them headroom for context/KV cache and runtime allocations.

## Dispatch and model-switch tradeoff

At each dispatch, the scheduler compares FIFO order with plans that pull one of the next 16 requests to the front. It simulates model loads and inference durations for each plan, then minimizes the weighted sum of predicted request completion times. A later request moves ahead only when the estimated reduction in total completion cost is positive. Otherwise FIFO order is preserved.

Each request's weight is `1 + max(priority, 0) + age_seconds * aging_points_per_second`. This makes high-priority and long-waiting requests more expensive to delay. The default aging rate is `0.1`. Initial model estimates are 5 seconds to load and 2 seconds to infer. Optional `load_seconds` and `inference_seconds` values in each model catalog entry override those defaults. Successful runtime timings update estimates with an exponential moving average, weighted 70% prior estimate and 30% latest measurement. Learned estimates last for the current service process and are relearned after restart.

This short-horizon heuristic handles common model-locality wins without exhaustively searching every queue permutation. `lookahead_requests` and the aging rate can be adjusted through `PipelineConfig` when embedding the Python library.

## Retrieval benchmark on Apple M4 Max

GPU Pipeline's default scheduler delivered **1.97× the throughput of first-in, first-out (FIFO) scheduling** across five synthetic workloads using real Qwen3 embedding and reranking models. Each policy processed the same 120 requests. Reusing the loaded model reduced loads from 84 to 40 and total time from 50.35 to 25.61 seconds **(49.1% less time)**.

| Workload | FIFO | Default scheduler | Speedup |
| --- | ---: | ---: | ---: |
| Help desk | 3.388 s | 1.322 s | 2.56× |
| Store search | 2.916 s | 1.247 s | 2.34× |
| Code search | 2.289 s | 1.232 s | 1.86× |
| Legal archive | 2.336 s | 1.288 s | 1.81× |
| Newsroom batch | 1.279 s | 1.296 s | 0.99× |

Times are medians of four six-request batches per policy. Interleaved jobs benefited most. The newsroom batch already grouped requests by model and ran about 1% slower with the default scheduler. These measurements isolate scheduling within GPU Pipeline on one Mac.

[See all 240 request timings, test conditions and reproduction code](https://github.com/cogforce/gpupipeline/wiki/Retrieval-Experiment).

## Five models in a 20-job queue

Five synthetic workloads each placed **20 independent jobs from five models** in the queue before dispatch. Across two rounds per policy on an Apple M4 Max, GPU Pipeline's default scheduler completed 200 jobs in **96.03 s** versus **197.35 s** with first-in, first-out (FIFO) scheduling. That gives **2.05× throughput** and **51.3% less elapsed time**. Model loads fell from 144 to 61.

| Workload | FIFO mean | Default mean | Speedup | Loads across both rounds, FIFO → default |
| --- | --- | --- | --- | --- |
| Sports highlights | 24.93 s | 10.12 s | 2.46× | 40 → 11 |
| Product catalog | 31.04 s | 9.44 s | 3.29× | 34 → 14 |
| Live newsroom | 18.55 s | 6.80 s | 2.73× | 32 → 10 |
| Property tours | 16.67 s | 14.12 s | 1.18× | 28 → 16 |
| Archive backfill | 7.48 s | 7.53 s | 0.99× | 10 → 10 |

Each time is the mean of two 20-job batches with the policy order reversed in round two. The archive control already grouped jobs by model and showed no benefit. Two unusually slow Core ML loads affected the product catalog FIFO result. Excluding that workload entirely gives **1.75× throughput**. These are scheduling results on a shared Mac with real inference and small synthetic inputs.

### How reordering saves time

Each color represents a model. Running jobs 1, 3 and 5 together, then 2, 4 and 6, cuts five model switches down to one.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/benchmarks/queue-banner-dark.png">
  <img src="docs/benchmarks/queue-banner.png" alt="Six jobs alternate between blue and orange. GPU Pipeline groups matching colors so the queue pauses only once to switch models.">
</picture>

[See the measured 20-job example](https://github.com/cogforce/gpupipeline/wiki/Benchmarks#how-reordering-saves-time)

[Detailed results, priority latency and reproduction steps](https://github.com/cogforce/gpupipeline/wiki/Mixed-Queue-Experiment) · [400 job timings](docs/benchmarks/mixed-queue.csv) · [Benchmark script](benchmarks/benchmark_mixed_queue.py)

## Start the service

Install the package in a Python 3.11+ environment:

```sh
python3 -m pip install -e .
gpu-pipeline init-config
```

Download the [macOS installer](https://github.com/cogforce/gpupipeline/releases) for Apple Silicon, macOS 14+. Double-click the PKG to install private Python, start the scheduler and bridge, and open the menu-bar app. Choose **Edit Widgets → GPU Pipeline** on the desktop. The updated v0.3.1 installer is signed by Lone Star Observatories LLC and notarized by Apple. Models and inference engines are separate. See [installation and release instructions](packaging/README.md).


Edit `~/Library/Application Support/GPU Pipeline/config.json`, set model paths and memory estimates, then start the foreground service:

```sh
gpu-pipeline serve
```

The generated config is only an example. Set `runtime` to `llama.cpp` or `mlx`, and `path` to a GGUF file or an MLX model directory. `memory_budget_bytes: 0` chooses physical memory less a 4 GiB reserve. Set an explicit, more conservative budget if other applications use substantial unified memory.

For llama.cpp, install a Metal-enabled `llama-server` and optionally set `LLAMA_SERVER` to its executable. For MLX, install `mlx-lm` in the service's Python environment or set `MLX_LM_SERVER` to the `mlx_lm.server` executable.

The additional local catalog entries use separate runtime packages. Set up the
persistent Python 3.12 environment with:

```sh
RUNTIME="$HOME/Library/Application Support/GPU Pipeline/runtime-venv"
python3.12 -m venv "$RUNTIME"
"$RUNTIME/bin/python" -m pip install --upgrade pip
"$RUNTIME/bin/python" -m pip install mlx-lm mlx-vlm mlx-audio coremltools
"$RUNTIME/bin/python" -m pip install \
  "ltx-core-mlx @ git+https://github.com/dgrauet/ltx-2-mlx.git#subdirectory=packages/ltx-core-mlx" \
  "git+https://github.com/xocialize/realesrgan-mlx.git" \
  "git+https://github.com/xocialize/rife-mlx.git"
```

When this runtime environment exists, the LaunchAgent installer points the
LTX, MLX-VLM, MLX-Audio, MLX image, and Core ML adapters at its Python
executable. The normal `mlx-lm` chat runtime stays in the main service
environment.

Example catalog entries:

```json
{
  "name": "my-gguf",
  "runtime": "llama.cpp",
  "path": "/Volumes/RAIDS/llms/model.gguf",
  "memory_bytes": 14000000000,
  "context_size": 8192,
  "gpu_layers": 99,
  "max_tokens": 2048
}
```

```json
{
  "name": "my-mlx",
  "runtime": "mlx",
  "path": "/Volumes/RAIDS/llms/MLX-model",
  "memory_bytes": 14000000000,
  "context_size": 8192,
  "max_tokens": 2048
}
```

## Client example

```python
import asyncio
from gpu_pipeline import InferenceClient

async def main():
    client = InferenceClient(client_name="world-studio")
    handle = await client.submit(
        "my-gguf",
        {"messages": [{"role": "user", "content": "Explain this code"}]},
        priority=1,
    )
    result = await handle.result()
    print(result["output"])

asyncio.run(main())
```

The socket protocol also supports `ping`, `models`, `status`, `get`, and `wait`. `submit` returns an accepted event immediately and sends a completion event on the same connection. If the connection drops, use `client.get(request_id)` or `client.get(request_id, wait=True)`.

Swift clients can use the package in [`SwiftClient/`](SwiftClient/). `InferenceClient.submit` returns a `JobHandle` immediately after acceptance, then `await job.result()` receives the completion. Build the package with `cd SwiftClient && swift build`. `ClientExample` shows the request shape.

The Swift package includes a compact macOS monitor preview. Start the service, then run `cd SwiftClient && swift run GPUPipelineMonitor`.

For a real desktop widget, open [`SwiftClient/GPUPipelineDesktop.xcodeproj`](SwiftClient/GPUPipelineDesktop.xcodeproj) in Xcode and run the `GPUPipelineDesktop` scheme. The app adds a menu-bar status item and embeds the WidgetKit extension. Then right-click the desktop, choose **Edit Widgets**, and add **GPU Pipeline**. Each widget shows estimated model memory against the configured GPU Pipeline budget. The segmented bar fills at 100%, and the percentage can exceed 100%. An unlimited budget shows “No limit”. GPU utilization, macOS memory pressure and sample age are separate readings. A separate indicator shows paused loads. WidgetKit controls refresh timing. Stale or unavailable samples are marked, and memory estimates come from the model catalog.

The sandboxed widget cannot connect directly to the service's Unix socket. The installer starts the read-only loopback status bridge automatically. It listens only on `127.0.0.1:43827`, accepts status requests only, and leaves the existing Unix socket and service process untouched.

See [`docs/app-adoption.md`](docs/app-adoption.md) for concrete integration guidance for LLM Studio and World Studio, including the request/result contract and existing app-specific constraints.

See the [0.8.1 socket snapshot](docs/models/catalog.md) for a compact listing and live query example. See the [model catalog](docs/models/README.md) for per-alias input, platform/framework, output, and prompting-format references.

## Scope and next steps

Click the widget to open or bring forward GPU Pipeline Monitor. Select **About GPU Pipeline** from the menu bar for version details and **Check for Updates…**. The [0.9.0 update guide](docs/installer-free-updates.md) covers the one-time transition from 0.8.1 and subsequent signed desktop updates. The durable queue retains completed results for seven days. Token streaming is unsupported. Client adoption guidance for LLM Studio and World Studio is in [`docs/app-adoption.md`](docs/app-adoption.md).

### Next release · source builds

Preview local GGUF, MLX and Core ML models with `gpu-pipeline discover ~/Models`. Review uncertain matches and conflicts. Repeat with `--apply` and confirm to back up the catalog and add eligible entries. Restart the service to reload it.

Use `models()` to find models that accept both a prompt and reference images. For example, inside an async Python function with a connected client and a configured Klein alias:

```python
result = await client.infer("flux2-klein-gguf", {
    "prompt": "Keep the building and change the sky to dusk",
    "reference_images": ["/absolute/path/to/building.png"],
})
```

[Chain jobs, check progress or cancel by ID](docs/app-adoption.md#next-release-controls). Critical macOS memory pressure pauses new model loads. Jobs that can use the resident model may continue. GPU utilization is informational.

### FLUX.2 Klein image generation

Image generation supports both the optional MFlux adapter and a packaged Metal build of stable-diffusion.cpp. The GGUF worker uses `runtime: "stable-diffusion.cpp"`, `task: "image-generation"`, the diffusion GGUF as `path`, and companion `sdcpp_llm_path` and `sdcpp_vae_path` files. When SD_SERVER and SD_CPP_SOURCE are set, the macOS package script bundles the stable-diffusion.cpp server and its Homebrew OpenSSL dylibs, then configures the LaunchAgent. The MFlux adapter remains available for local safetensors model directories.

Submit a text prompt through the normal client API. Optional parameters include `width`, `height`, `steps`, `seed`, and `guidance`.

```python
result = await client.infer("flux2-klein-mlx", {
    "prompt": "A quiet mountain observatory at dusk",
    "width": 512,
    "height": 512,
    "steps": 20,
    "guidance": 1.5,
})
print(result["output"]["path"])
```

Generated PNGs are saved in `~/Library/Application Support/GPU Pipeline/generated-images/`. The stable-diffusion.cpp worker accepts optional `image_paths` in the context. When paths are present it sends a multipart edit request with all reference images. The current configured GGUF is FLUX.2 Klein 4B Q4_K_M and uses the local Qwen3 4B GGUF and FLUX.2 VAE companion files.

## Tests and benchmarks

Run the unit and Unix-socket integration tests with:

```sh
python3 -m unittest discover -s tests -v
```

The suite covers scheduler lifecycle and queue limits, model residency and
memory-budget eviction, inference failures, the client/service protocol, and
runtime request formatting. Runtime process startup is intentionally not
required by the unit tests.

Run an actual inference benchmark against the configured model:

```sh
python3 benchmarks/benchmark_pipeline.py --iterations 100 --warmup 10
```

The default uses the first model in the service config, starts its configured
runtime, records the cold first request separately, then measures warm requests
through the Unix-socket service. It reports wall, queue, and execution latency,
request throughput, and output characters per second. `--model NAME` selects a
catalog model, `--config PATH` selects a config, `--max-tokens` sets the
completion budget, and `--concurrency` submits multiple clients together.
Execution latency for the cold request includes runtime startup and model load.
The benchmark reports runtime-provided token counts and generated tokens per
second when the runtime returns usage. Character rate is included as a fallback.

Use `--synthetic` to measure scheduler and socket overhead separately. That
mode accepts `--inference-delay-ms` for a controlled fake delay. Each run is appended to
`benchmarks/results/history.json` with a UTC timestamp and monotonically
increasing run version. The benchmark regenerates
`benchmarks/results/index.html`, a standalone table view of the full history.
Open that file in a browser to review prior runs. Pass `--output-dir PATH` to
store the JSON history and HTML report elsewhere.

For a workload matrix, run:

```sh
python3 benchmarks/benchmark_suite.py --models all
```

The suite crosses prompt sizes, completion budgets, and concurrent request
counts for each selected model. Defaults are 128, 1,024, and 4,096 prompt
characters, 32, 128, and 512 maximum output tokens, concurrency levels 1, 2,
and 4, three measured batches per cell, and one discarded warm-up batch per
cell. It records cold startup and model-load latency separately, then reports
wall, queue, model-load, and inference latency, request throughput, and runtime
reported generated tokens per second when available. Expand a suite run in the
HTML report to inspect each matrix cell. Use `--models MODEL[,MODEL...]` or
`--models first` to narrow the model selection. The default is the first
configured model because a full catalog sweep can take a long time.
While running, the suite writes progress to stderr after each cold-start,
warm-up batch, and measured batch. Progress includes the active model and case,
completed versus planned requests, elapsed time, a token-throughput-based ETA,
and aggregate latency and token-rate scores so far. It prints the final JSON
report and saves the detailed run to the same history files.

To isolate the scheduler's model-residency decision, use the paired locality
benchmark:

```sh
python3 benchmarks/benchmark_scheduler_locality.py \
  --config benchmarks/configs/scheduler-six-models.example.json \
  --models gemma4-mlx,qwen4-35b,qwen3-8b,qwen3-reranker-0.6b,qwen3-embedding-0.6b,glm-4.7-flash
```

The six names must exist in the selected config. Each paired trial calibrates
all models and compares residency-aware dispatch against a FIFO control for
four queue shapes. These include a late resident request, a resident request
already at the front, a high-priority nonresident request, and a repeated
hot-model request. The workload anchors the resident model with a longer
inference, then queues all six models before observing dispatch. The report
shows dispatch order, resident-request reordering, model-load counts and time,
queue latency, and token rates. `--resident-model` selects the anchor model,
`--anchor-tokens` and `--queued-tokens` set workload sizes, and
`--repetitions` controls paired trials.

To compare queue timing when a pair of models fits together against one
individually fitting model that competes for the same memory budget, use the
residency-set benchmark:

```sh
python3 benchmarks/benchmark_residency_sets.py \
  --config benchmarks/configs/scheduler-six-models.example.json \
  --pair-models qwen3-reranker-0.6b qwen3-embedding-0.6b \
  --solo-model qwen3-8b \
  --memory-budget-bytes 11811160064
```

It compares FIFO and locality-aware dispatch with one and two resident slots
across pair-reuse and pair-plus-solo queue shapes. By default it uses
configured load and inference estimates with a scaled synthetic backend. The
report labels these as simulated timings. It does not load model weights or
measure Metal performance. The local runtime backend still supports one
resident model, so hardware measurements of simultaneous model residency need
the multi-model runtime backend first. Results are saved under
`benchmarks/results/residency-sets/`.

The example catalog points at local model paths. It sets `task` to `embedding`
or `rerank` for the two Qwen3 specialist models, which use llama.cpp's dedicated
endpoints. The Gemma4 directory is loaded by the LTX-2-MLX Gemma4 text encoder.
Install the LTX package and its MLX dependencies into a compatible Python
environment, then set `MLX_LTX_ENCODER_PYTHON` to that environment's Python
executable. For example, in a Python 3.11+ MLX environment:

```sh
python3 -m pip install mlx-lm
python3 -m pip install \
  "ltx-core-mlx @ git+https://github.com/dgrauet/ltx-2-mlx.git#subdirectory=packages/ltx-core-mlx"
export MLX_LTX_ENCODER_PYTHON="$(python3 -c 'import sys; print(sys.executable)')"
```

This adapter runs Gemma text encoding only and reports sequence length, hidden
size, layer count, and token count to the benchmark without serializing the
large hidden-state tensors. The benchmark uses the requested token budget as
its encoder sequence length, capped at 1,024 tokens. It accepts both the
LTX-pack tensor layout and the local Hugging Face MLX export layout.

To discover the current top-level contents of `/Volumes/RAIDS/llms` and run one
cold model load plus one modality-appropriate inference for each integrated
runtime, use:

```sh
export MLX_LTX_ENCODER_PYTHON=/path/to/mlx-env/bin/python
export MLX_VLM_PYTHON=/path/to/mlx-env/bin/python
export MLX_AUDIO_PYTHON=/path/to/mlx-env/bin/python
export MLX_IMAGE_PYTHON=/path/to/mlx-env/bin/python
export COREML_PYTHON=/path/to/mlx-env/bin/python
python3 benchmarks/benchmark_all_models.py --models all
```

The MLX environment needs `mlx-lm`, `ltx-core-mlx`, `mlx-vlm`, `mlx-audio`,
and `coremltools`. Image-upscale and RIFE adapters use the local packages
`realesrgan-mlx` and `rife-mlx` from their project repositories.

The suite creates valid image and WAV fixtures. The service accepts text,
image paths or base64 data, audio paths or base64 data, and video represented
as a sequence of image frames. A local-model report includes every discovered
bundle, input type, load latency, inference latency, output preview, and an
explicit status. Models whose runtimes are not integrated are marked
`unsupported` with a reason. Models whose runtime starts but cannot load or
infer are marked `failed`. Results append to the JSON history and the HTML
history page in `benchmarks/results/all-models/`.

For llama.cpp multimodal GGUFs, configure `mmproj_path` in `RuntimeModel` or a
runtime catalog entry. The benchmark discovers adjacent `mmproj-*.gguf` files
and sends image inputs through chat completions. The generic API payload keeps
modality-specific fields intact, allowing model adapters to consume audio,
image, video-frame, embedding, reranking, and generated-audio outputs without
coercing them to plain text.

## Contributing

Tried GPU Pipeline on another Mac? I’d love to hear how it went. See [CONTRIBUTING.md](CONTRIBUTING.md) for ways to help and what to expect when you open a pull request.

If GPU Pipeline saves you time, you can [buy me a coffee](https://buymeacoffee.com/allengeer).
