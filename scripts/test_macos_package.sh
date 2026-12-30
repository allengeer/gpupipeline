#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../dist/GPU-Pipeline-macos-arm64"
export HOME="$(mktemp -d /tmp/gpu.XXXXXX)"
trap 'rm -rf "$HOME"' EXIT
export GPU_PIPELINE_NO_LAUNCH=1
./install.sh
support="$HOME/Library/Application Support/GPU Pipeline"
echo '{"models":[],"memory_budget_bytes":1048576}' > "$support/config.json"
./install.sh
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
