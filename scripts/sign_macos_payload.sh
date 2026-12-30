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
sign_code "$helper"
codesign --verify --deep --strict -R='anchor apple generic and certificate leaf[subject.OU] = "Z4XV8FPRJF"' "$helper"
sign_code --entitlements "$root/SwiftClient/Sources/GPUPipelineWidget/GPUPipelineWidget.entitlements" "$app/Contents/PlugIns/GPUPipelineWidget.appex"
sign_code --entitlements "$root/SwiftClient/Sources/GPUWidgetHost/GPUPipelineDesktop.entitlements" "$app"
codesign --verify --deep --strict -R='anchor apple generic and certificate leaf[subject.OU] = "Z4XV8FPRJF"' "$app"
