# GPU Pipeline for Apple Silicon

On macOS 14 or later, sign in and double-click **GPU-Pipeline-macos-arm64.pkg**. The installer requires administrator approval. The current test build is unsigned and has not been notarized. Gatekeeper may block it.

The installer puts GPUPipelineDesktop in Applications and the installer files in `/Library/Application Support/GPU Pipeline Installer`. It installs private Python 3.12, the scheduler and a read-only widget bridge for the signed-in user. It checks live status over 127.0.0.1 port 43827 and opens the cube menu-bar app. All three start at login. Only one account can use the port at a time. Other local processes can read status, including model paths.

Control-click the desktop, choose **Edit Widgets**, search for **GPU Pipeline**, and select a size. macOS controls placement and refresh. The alternative ZIP includes a per-user `./install.sh` and installs the app in ~/Applications.

## Updates

Starting with 0.3.1, the cube menu checks GitHub Releases at launch and daily while running. Checks include prereleases with a matching arm64 installer. Download Update opens your browser. Quit the cube app and open the downloaded package to complete installation. Remind Me Later defers the alert until the next daily check. Skip This Version hides that release from automatic checks. Check for Updates… ignores skips. Turn off Check Automatically to disable periodic checks. Failed automatic checks retry hourly.

## Models

Edit `~/Library/Application Support/GPU Pipeline/config.json` to add the models available on this Mac. The file starts with an empty catalog so installation can complete before any model is configured. A model entry looks like this:

```json
{
  "name": "my-gguf",
  "runtime": "llama.cpp",
  "path": "/path/to/model.gguf",
  "memory_bytes": 10000000000,
  "context_size": 8192,
  "gpu_layers": 99,
  "max_tokens": 2048
}
```

For MLX, set `runtime` to `mlx` and `path` to the model directory. Install `mlx-lm` into the service virtual environment if needed. Install a Metal-enabled `llama-server` separately. Model files and runtimes stay on the destination Mac and are never copied by this bundle.

After editing the catalog, restart with:

```sh
launchctl kickstart -k "gui/$(id -u)/com.gpupipeline.service"
```

The socket is `~/Library/Application Support/GPU Pipeline/pipeline.sock` and is accessible only to the current user. Client package sources are in `~/Library/Application Support/GPU Pipeline/SwiftClient`.

Each completed job result includes runtime-reported input, output, and total token counts, along with queue, model-load, inference, execution, and total elapsed seconds.

The service compares FIFO with pulling one of the next 16 requests forward, simulates model startup and inference durations, and only reorders when the priority- and age-weighted completion-time cost improves. It learns load and inference estimates from successful requests while running. Initial estimates are 5 seconds to load and 2 seconds to infer, and model entries can override them with `load_seconds` and `inference_seconds`.

## Stop and unregister

Run `"/Library/Application Support/GPU Pipeline Installer/uninstall.sh"` as the installing user, quit the cube menu app and remove the desktop widget. This preserves the applications, Python environments, logs, models and catalog. For the ZIP use its uninstall.sh.

## Build and release

Use an Apple Silicon Mac with full Xcode and uv. Run `scripts/package_macos.sh` then `scripts/test_macos_package.sh`. The build downloads Python and build dependencies. End users need neither Xcode nor Homebrew. Set SD_SERVER and SD_CPP_SOURCE only to include a separately built compatible Metal backend. Check its deployment target and linked libraries first.

GitHub Actions runs tests, the Swift build, llama.cpp CPU inference with a checksum-verified Stories15M fixture, and simulated residency trials. Download JSON and HTML from the benchmarks artifact. Full local catalog and GPU measurements require a configured Mac. For a new version update pyproject.toml and push a matching v-prefixed tag. Successful tag builds publish a GitHub prerelease with the PKG and SHA-256. Before general distribution, sign nested code with Developer ID Application, sign the product with Developer ID Installer, notarize, staple and test on a clean Mac.
