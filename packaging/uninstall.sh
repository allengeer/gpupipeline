#!/bin/bash
set -euo pipefail
for label in com.gpupipeline.desktop-login com.gpupipeline.widget-bridge com.gpupipeline.service; do
  launchctl bootout "gui/$(id -u)/$label" >/dev/null 2>&1 || true
  rm -f "$HOME/Library/LaunchAgents/$label.plist"
done
echo "Both agents unregistered. Applications, runtimes, configuration and user data retained."
