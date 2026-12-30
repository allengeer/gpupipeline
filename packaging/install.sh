#!/bin/bash
set -euo pipefail

BUNDLE_DIR="$(cd -- "$(dirname -- "$0")" && pwd -P)"
if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  echo "GPU Pipeline requires an Apple Silicon Mac." >&2
  exit 1
fi

if [[ "$EUID" == 0 || "$(sw_vers -productVersion | cut -d. -f1)" -lt 14 ]]; then
  echo "Run as a signed-in user on macOS 14 or newer." >&2
  exit 1
fi
umask 077
unset PYTHONHOME PYTHONPATH
APP_HOME="$HOME/Library/Application Support/GPU Pipeline"
VENV="$APP_HOME/service-venv"
CONFIG="$APP_HOME/config.json"
PLIST="$HOME/Library/LaunchAgents/com.gpupipeline.service.plist"
LABEL="com.gpupipeline.service"
mkdir -p "$APP_HOME/logs" "$HOME/Library/LaunchAgents"

APP="/Applications/GPUPipelineDesktop.app"
if [[ -d "$BUNDLE_DIR/GPUPipelineDesktop.app" ]]; then
  APP="$HOME/Applications/GPUPipelineDesktop.app"
  mkdir -p "$HOME/Applications"
  ditto "$BUNDLE_DIR/GPUPipelineDesktop.app" "$APP"
fi
codesign --verify --deep --strict "$APP"
ditto "$BUNDLE_DIR/python" "$APP_HOME/python"
install -m 0600 "$BUNDLE_DIR/widget_bridge.py" "$APP_HOME/widget_bridge.py"
"$APP_HOME/python/bin/python3" -I -m venv "$VENV"
version="$(cat "$BUNDLE_DIR/VERSION")"
app_version="$(plutil -extract CFBundleShortVersionString raw "$APP/Contents/Info.plist")"
WHEEL="$BUNDLE_DIR/wheels/gpu_pipeline-$version-py3-none-any.whl"
if [[ "$app_version" != "$version" || ! -f "$WHEEL" ]]; then
  echo "Expected GPU Pipeline $version app and matching service wheel." >&2
  exit 1
fi
"$VENV/bin/python" -m pip install --no-index --upgrade --force-reinstall "$WHEEL"
if [[ -x "$APP_HOME/runtime-venv/bin/python" ]]; then
  "$APP_HOME/runtime-venv/bin/python" -m pip install --no-index --upgrade --force-reinstall "$WHEEL"
fi
if [[ -x "$APP_HOME/mflux-venv/bin/python" ]]; then
  "$APP_HOME/mflux-venv/bin/python" -m pip install --no-index --upgrade --force-reinstall "$WHEEL"
fi

if [[ ! -f "$CONFIG" ]]; then
  cp "$BUNDLE_DIR/config.template.json" "$CONFIG"
fi
if [[ -d "$BUNDLE_DIR/SwiftClient" ]]; then
  ditto "$BUNDLE_DIR/SwiftClient" "$APP_HOME/SwiftClient"
fi
if [[ -d "$BUNDLE_DIR/runtimes/stable-diffusion.cpp" ]]; then
  ditto "$BUNDLE_DIR/runtimes/stable-diffusion.cpp" "$APP_HOME/runtimes/stable-diffusion.cpp"
fi

"$VENV/bin/python" - "$VENV/bin/gpu-pipeline" "$CONFIG" "$APP_HOME/logs/service.log" "$PLIST" "$APP" <<'PY'
import os, plistlib, sys
executable, config, log_path, plist_path, app = sys.argv[1:]
application_home = os.path.dirname(os.path.dirname(os.path.dirname(executable)))
runtime_python = os.path.join(application_home, "runtime-venv", "bin", "python")
mflux_python = os.path.join(application_home, "mflux-venv", "bin", "python")
sd_server = os.path.join(application_home, "runtimes", "stable-diffusion.cpp", "sd-server")
environment = {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"}
if os.path.isfile(runtime_python):
    for key in ("MLX_LTX_ENCODER_PYTHON", "MLX_VLM_PYTHON", "MLX_AUDIO_PYTHON",
                "MLX_IMAGE_PYTHON", "COREML_PYTHON"):
        environment[key] = runtime_python
if os.path.isfile(mflux_python):
    environment["MFLUX_PYTHON"] = mflux_python
if os.path.isfile(sd_server):
    environment["SD_SERVER"] = sd_server
plist = {
    "Label": "com.gpupipeline.service",
    "ProgramArguments": [executable, "serve", "--config", config],
    "RunAtLoad": True,
    "KeepAlive": True,
    "StandardOutPath": log_path,
    "StandardErrorPath": log_path,
    "EnvironmentVariables": environment,
}
with open(plist_path, "wb") as output:
    plistlib.dump(plist, output)
plist["Label"] = "com.gpupipeline.widget-bridge"
plist["ProgramArguments"] = [os.path.join(os.path.dirname(executable), "python"),
                            os.path.join(application_home, "widget_bridge.py")]
plist["StandardOutPath"] = plist["StandardErrorPath"] = os.path.join(application_home, "logs", "widget-bridge.log")
with open(os.path.join(os.path.dirname(plist_path), plist["Label"] + ".plist"), "wb") as output:
    plistlib.dump(plist, output)
label = "com.gpupipeline.desktop-login"
with open(os.path.join(os.path.dirname(plist_path), label + ".plist"), "wb") as output:
    plistlib.dump({"Label": label, "RunAtLoad": True,
                   "ProgramArguments": ["/usr/bin/open", "-g", app]}, output)
PY

UID_VALUE="$(id -u)"
if [[ "${GPU_PIPELINE_NO_LAUNCH:-0}" == "1" ]]; then
  echo "GPU Pipeline installed. LaunchAgent startup was skipped by request."
else
  # Stop only the current user's installed host before loading the replacement.
  host_pattern='^(/Applications|/Users/[^/]+/Applications)/(GPUPipelineDesktop[.]localized/)?GPUPipelineDesktop[.]app/Contents/MacOS/GPUPipelineDesktop( |$)'
  /usr/bin/pkill -TERM -u "$UID_VALUE" -f "$host_pattern" || true
  for attempt in {1..50}; do
    /usr/bin/pgrep -u "$UID_VALUE" -f "$host_pattern" >/dev/null || break
    sleep 0.1
  done
  if /usr/bin/pgrep -u "$UID_VALUE" -f "$host_pattern" >/dev/null; then
    echo "Quit GPU Pipeline and retry installation." >&2
    exit 1
  fi
  # macOS may retain the 0.3.1 host in a localized folder. Its widget
  # incorrectly advertises version 1.0 and can outrank the installed build.
  legacy="/Applications/GPUPipelineDesktop.localized/GPUPipelineDesktop.app"
  widget="Contents/PlugIns/GPUPipelineWidget.appex"
  if [[ "$APP" == /Applications/GPUPipelineDesktop.app && -d "$legacy/$widget" ]] &&
     [[ "$(plutil -extract CFBundleIdentifier raw "$legacy/$widget/Contents/Info.plist")" == codes.lonestar.gpupipeline.widget ]] &&
     [[ "$(plutil -extract CFBundleShortVersionString raw "$legacy/Contents/Info.plist")" == 0.3.1 ]]; then
    /usr/bin/pluginkit -r "$legacy/$widget" || true
    /System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -u "$legacy" || true
    /usr/bin/pluginkit -a "$APP/$widget" || true
    /usr/bin/pkill -TERM -u "$UID_VALUE" -f '^/Applications/GPUPipelineDesktop[.]localized/GPUPipelineDesktop[.]app/Contents/PlugIns/GPUPipelineWidget[.]appex/Contents/MacOS/GPUPipelineWidget( |$)' || true
  fi
  for LABEL in com.gpupipeline.service com.gpupipeline.widget-bridge com.gpupipeline.desktop-login; do
    PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
    launchctl enable "gui/$UID_VALUE/$LABEL"
    launchctl bootout "gui/$UID_VALUE/$LABEL" >/dev/null 2>&1 || true
    bootstrapped=0
    bootstrap_output=""
    for attempt in 1 2 3 4 5; do
      if bootstrap_output="$(launchctl bootstrap "gui/$UID_VALUE" "$PLIST" 2>&1)"; then
        bootstrapped=1
        break
      fi
      sleep 1
    done
    if [[ "$bootstrapped" != "1" ]]; then
      printf '%s\n' "$bootstrap_output" >&2
      echo "Could not register LaunchAgent. Check $PLIST and $APP_HOME/logs/service.log." >&2
      exit 1
    fi
  done
  "$VENV/bin/python" - <<'PY'
import json, socket, time
for _ in range(30):
    try:
        with socket.create_connection(("127.0.0.1", 43827), timeout=2) as sock:
            sock.sendall(b'{"op":"status"}\n')
            if "memory_budget_bytes" in json.loads(sock.makefile().readline()):
                break
    except (OSError, ValueError):
        pass
    time.sleep(0.5)
else:
    raise SystemExit("Widget status unavailable. Check GPU Pipeline/logs and port 43827.")
PY
  open -g "$APP"
  echo "GPU Pipeline installed and started."
fi
echo "Edit: $CONFIG"
echo "Socket: $APP_HOME/pipeline.sock"
