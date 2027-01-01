#!/bin/bash
set -euo pipefail
stage="$1"
root="$(cd "$(dirname "$0")/.." && pwd)"
helper="$stage/GPUPipelineDesktop.app/Contents/Helpers/PipelineActivation.app"
mkdir -p "$helper/Contents/MacOS" "$helper/Contents/Resources"
cp "$root/packaging/activate.py" "$stage/VERSION" "$stage"/wheels/gpu_pipeline-*.whl "$helper/Contents/Resources/"
swiftc -O -target arm64-apple-macos14.0 "$root/packaging/Activation.swift" -o "$helper/Contents/MacOS/PipelineActivation"
cat > "$helper/Contents/Info.plist" <<PLIST
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>PipelineActivation</string>
<key>CFBundleIdentifier</key><string>codes.lonestar.gpupipeline.activation</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$(cat "$stage/VERSION")</string>
<key>CFBundleVersion</key><string>13</string>
<key>LSUIElement</key><true/>
</dict></plist>
PLIST
codesign -f -s - "$helper"
