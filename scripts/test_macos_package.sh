#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../dist/GPU-Pipeline-macos-arm64"
export HOME="$(mktemp -d /private/tmp/gpu.XXXXXX)"
old="wheels/gpu_pipeline-0.0.0-py3-none-any.whl"
test ! -e "$old"
trap 'rm -rf "$HOME"; rm -f "$old"' EXIT
swiftc ../../SwiftClient/Sources/GPUWidgetHost/ServiceControls.swift ../../tests/ServiceControlsTests.swift -o "$HOME/menu-tests"
"$HOME/menu-tests"
xpc=GPUPipelineDesktop.app/Contents/XPCServices/ServiceControls.xpc
test "$(plutil -extract XPCService.ServiceType raw "$xpc/Contents/Info.plist")" = Application
codesign --verify --strict "$xpc"
touch "$old"
export GPU_PIPELINE_NO_LAUNCH=1
./install.sh
support="$HOME/Library/Application Support/GPU Pipeline"
echo '{"models":[],"memory_budget_bytes":1048576}' > "$support/config.json"
./install.sh
test "$("$support/service-venv/bin/python" -c 'from importlib.metadata import version; print(version("gpu-pipeline"))')" = "$(cat VERSION)"
test "$(plutil -extract CFBundleURLTypes.0.CFBundleURLSchemes.0 raw GPUPipelineDesktop.app/Contents/Info.plist)" = gpupipeline
plutil -lint "$HOME"/Library/LaunchAgents/*.plist
"$support/service-venv/bin/python" - <<'PY'
import asyncio, json, plistlib, subprocess
from pathlib import Path
import widget_bridge as bridge

async def check():
    for attempt in range(100):
        if bridge.SOCKET_PATH.exists():
            break
        await asyncio.sleep(.1)
    async with await asyncio.start_server(bridge.handle, bridge.HOST, 0) as server:
        reader, writer = await asyncio.open_connection(bridge.HOST, server.sockets[0].getsockname()[1])
        writer.write(b'{"op":"status"}\n')
        reply = json.loads(await asyncio.wait_for(reader.readline(), 5))
        print(reply)
        assert reply["memory_budget_bytes"] == 1048576
        writer.close()
        await writer.wait_closed()

agent = Path.home() / "Library/LaunchAgents/com.gpupipeline.service.plist"
args = plistlib.loads(agent.read_bytes())["ProgramArguments"]
with subprocess.Popen(args, cwd="/") as service:
    try:
        asyncio.run(check())
    finally:
        service.terminate()
PY
# Opt in only on a Mac with a GUI session. Never address the production label.
if [[ "${GPU_PIPELINE_TEST_AGENT:-0}" == 1 ]]; then
  "$support/service-venv/bin/python" - <<'PY'
import os, plistlib, time, uuid
from pathlib import Path
from gpu_pipeline import menu_scan as menu
assert str(Path.home()).startswith("/private/tmp/gpu.")
agent = plistlib.loads(menu.AGENT.read_bytes())
label = "com.gpupipeline.test." + uuid.uuid4().hex
agent["Label"] = label
agent["EnvironmentVariables"]["HOME"] = str(Path.home())
menu.LABEL = menu.DOMAIN + "/" + label
menu.AGENT = Path.home() / (label + ".plist")
menu.AGENT.write_bytes(plistlib.dumps(agent))
try:
    for action, expected in [("start", "Ready"), ("restart", "Ready"), ("stop", "Stopped")]:
        assert menu.run({"action": action})["state"] == expected
    time.sleep(2)
    assert menu.state() == "Stopped"
finally:
    menu.control("bootout", menu.LABEL)
PY
fi
