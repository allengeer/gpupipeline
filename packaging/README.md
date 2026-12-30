# GPU Pipeline for Apple Silicon

On macOS 14 or later, sign in and double-click **GPU-Pipeline-macos-arm64.pkg**. The installer requires administrator approval. The updated v0.3.1 installer is signed by Lone Star Observatories LLC and notarized by Apple. Users of the original unsigned v0.3.1 should quit the menu-bar app and reinstall manually. The new bundle ID may require adding the widget again.

The installer puts GPUPipelineDesktop in Applications and the installer files in `/Library/Application Support/GPU Pipeline Installer`. It installs private Python 3.12, the scheduler and a read-only widget bridge for the signed-in user. It checks live status over 127.0.0.1 port 43827 and opens the GPU Pipeline menu-bar app. All three start at login. Only one account can use the port at a time. Other local processes can read status, including model paths.

Control-click the desktop, choose **Edit Widgets**, search for **GPU Pipeline**, and select a size. macOS controls placement and refresh. The alternative ZIP includes a per-user `./install.sh` and installs the app in ~/Applications.

## Updates

Click the widget to open or bring forward GPU Pipeline Monitor. Choose **About GPU Pipeline** from the menu bar to see the installed version, build number, release notes and update controls. **Check for Updates…** also appears directly in the menu.

Starting with 0.3.3, the app checks GitHub Releases on launch when due and every six hours while running, including prereleases with a matching Apple Silicon installer. Failed automatic checks retry hourly. **Remind Me Later** defers until the next check. **Skip This Version** hides only that version. Manual checks ignore skips. Turn off **Check Automatically** to disable background checks.

Finish running jobs before choosing **Install and Restart…**. The app checks the installer against the GitHub SHA-256 digest and LSO installer signature, then opens macOS Installer. Approve installation there. The installer preserves your catalog, restarts the service and widget bridge, checks status and relaunches the menu-bar app. Cancelling before installation leaves the current version running. Builds before 0.3.3 require opening the downloaded package yourself. Users upgrading from the original cube widget may need to add the butler widget again.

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

Run `"/Library/Application Support/GPU Pipeline Installer/uninstall.sh"` as the installing user, quit the GPU Pipeline menu app and remove the desktop widget. This preserves the applications, Python environments, logs, models and catalog. For the ZIP use its uninstall.sh.

## Build and release

Use an Apple Silicon Mac with full Xcode and uv. Run `scripts/package_macos.sh` then `scripts/test_macos_package.sh`. The build downloads Python and build dependencies. End users need neither Xcode nor Homebrew. Set SD_SERVER and SD_CPP_SOURCE only to include a separately built compatible Metal backend. Check its deployment target and linked libraries first.

GitHub Actions runs tests, the Swift build, llama.cpp CPU inference with a checksum-verified Stories15M fixture, and simulated residency trials. Download JSON and HTML from the benchmarks artifact. Full local catalog and GPU measurements require a configured Mac. For a new version update pyproject.toml and push a matching v-prefixed tag. Tagged builds require LSO signing and notarization before publishing the package and checksum. Development builds remain unsigned.

For local release builds, install the Lone Star Observatories Developer ID Application and Developer ID Installer identities in Keychain and configure a notarytool profile named LSO. Run `SIGNING_MODE=release scripts/package_macos.sh`. The release script verifies the installer signature, waits for Apple acceptance, staples the ticket and checks Gatekeeper. Only distribute the PKG from a successful release build. The ZIP does not receive a ticket.

The tagged workflow uses a disposable macOS runner. Configure protected signing secrets before tagging. LSO_IDENTITIES_P12 holds the base64 PKCS#12 export of both Developer ID identities, LSO_P12_PASSWORD unlocks it, and LSO_NOTARY_KEY holds the base64 App Store Connect private key corresponding to LSO_KEY_ID and LSO_ISSUER_ID. Restrict tag creation to trusted maintainers. Never commit these values.
