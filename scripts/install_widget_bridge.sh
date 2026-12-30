#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SUPPORT="$HOME/Library/Application Support/GPU Pipeline"
AGENTS="$HOME/Library/LaunchAgents"
PYTHON="$SUPPORT/venv/bin/python"
LABEL="com.gpupipeline.widget-bridge"

if [[ ! -x "$PYTHON" ]]; then
  echo "GPU Pipeline service Python was not found at $PYTHON" >&2
  exit 1
fi
mkdir -p "$SUPPORT/logs" "$AGENTS"
install -m 0644 "$ROOT/scripts/gpu_pipeline_widget_bridge.py" "$SUPPORT/widget_bridge.py"
cat > "$AGENTS/$LABEL.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$PYTHON</string><string>$SUPPORT/widget_bridge.py</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$SUPPORT/logs/widget-bridge.log</string>
  <key>StandardErrorPath</key><string>$SUPPORT/logs/widget-bridge.log</string>
</dict>
</plist>
PLIST
plutil -lint "$AGENTS/$LABEL.plist" >/dev/null
launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || true
launchctl bootstrap "gui/$(id -u)" "$AGENTS/$LABEL.plist"
launchctl kickstart -k "gui/$(id -u)/$LABEL"
echo "Installed read-only widget bridge on 127.0.0.1:43827"
