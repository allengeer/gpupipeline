#!/bin/bash
set -euo pipefail
stage="${1:?Supply the staged GPU Pipeline directory}"
root="$(cd "$(dirname "$0")/.." && pwd -P)"
identity="Developer ID Application: Lone Star Observatories LLC (Z4XV8FPRJF)"
app="$stage/GPUPipelineDesktop.app"
sign_code() {
  codesign --force --options runtime --timestamp --sign "$identity" "$@"
}
while IFS= read -r -d '' binary; do
  sign_code "$binary"
  codesign --verify --strict "$binary"
done < <(find "$stage/python" -type f \( -name '*.dylib' -o -name '*.so' -o -path '*/bin/python3.[0-9]*' \) ! -name '*-config' -print0)
if [[ -d "$stage/runtimes" ]]; then
  for binary in "$stage"/runtimes/stable-diffusion.cpp/{*.dylib,sd-cli,sd-server}; do
    sign_code "$binary"
  done
fi
helper="$app/Contents/Helpers/GPUPipelineMonitor.app"
sign_code "$app/Contents/Helpers/PipelineActivation.app"
sign_code "$app/Contents/XPCServices/ServiceControls.xpc"
codesign --verify --strict -R='anchor apple generic and certificate leaf[subject.OU] = "Z4XV8FPRJF"' "$app/Contents/XPCServices/ServiceControls.xpc"
sparkle="$app/Contents/Frameworks/Sparkle.framework"
for nested in "$sparkle"/Versions/B/XPCServices/*.xpc "$sparkle"/Versions/B/Updater.app "$sparkle"/Versions/B/Autoupdate; do
  sign_code --preserve-metadata=entitlements "$nested"
done
sign_code "$sparkle"
sign_code "$helper"
codesign --verify --deep --strict -R='anchor apple generic and certificate leaf[subject.OU] = "Z4XV8FPRJF"' "$helper"
sign_code --entitlements "$root/SwiftClient/Sources/GPUPipelineWidget/GPUPipelineWidget.entitlements" "$app/Contents/PlugIns/GPUPipelineWidget.appex"
sign_code --entitlements "$root/SwiftClient/Sources/GPUWidgetHost/GPUPipelineDesktop.entitlements" "$app"
codesign --verify --deep --strict -R='anchor apple generic and certificate leaf[subject.OU] = "Z4XV8FPRJF"' "$app"
