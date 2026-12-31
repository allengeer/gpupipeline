#!/bin/bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd -P)"
DIST="$ROOT/dist"
NAME="GPU-Pipeline-macos-arm64"
STAGE="$DIST/$NAME"
rm -rf "$STAGE"
mkdir -p "$STAGE/wheels"
bundle_sd() {
: "${SD_CPP_SOURCE:?Set SD_CPP_SOURCE to the stable-diffusion.cpp source directory}"
if [[ ! -x "$SD_SERVER" ]]; then
  echo "Build stable-diffusion.cpp with Metal or set SD_SERVER to its sd-server binary." >&2
  exit 1
fi
mkdir -p "$STAGE/runtimes/stable-diffusion.cpp"
cp "$SD_SERVER" "$STAGE/runtimes/stable-diffusion.cpp/sd-server"
cp "$SD_CPP_SOURCE/LICENSE" "$STAGE/runtimes/stable-diffusion.cpp/stable-diffusion.cpp-LICENSE"
while IFS= read -r dependency; do
  case "$dependency" in
    /opt/homebrew/*/libssl.*.dylib|/opt/homebrew/*/libcrypto.*.dylib)
      cp -L "$dependency" "$STAGE/runtimes/stable-diffusion.cpp/"
      library="$(basename "$dependency")"
      install_name_tool -change "$dependency" "@loader_path/$library" "$STAGE/runtimes/stable-diffusion.cpp/sd-server"
      openssl_license="$(dirname "$(dirname "$dependency")")/LICENSE.txt"
      if [[ -f "$openssl_license" && ! -f "$STAGE/runtimes/stable-diffusion.cpp/OpenSSL-LICENSE.txt" ]]; then
        cp "$openssl_license" "$STAGE/runtimes/stable-diffusion.cpp/OpenSSL-LICENSE.txt"
      fi
      ;;
  esac
done < <(otool -L "$STAGE/runtimes/stable-diffusion.cpp/sd-server" | awk 'NR > 1 {print $1}')
runtime="$STAGE/runtimes/stable-diffusion.cpp"
cp "$(dirname "$SD_SERVER")/sd-cli" "$runtime/sd-cli"
for binary in "$runtime/sd-cli" "$runtime"/libssl*.dylib; do
  chmod u+w "$binary"
  while read -r dependency; do
    case "$dependency" in
      /opt/homebrew/*/libcrypto.*.dylib|/opt/homebrew/*/libssl.*.dylib)
        [[ "$(basename "$binary")" == "$(basename "$dependency")" ]] && continue
        install_name_tool -change "$dependency" "@loader_path/$(basename "$dependency")" "$binary" ;;
    esac
  done < <(otool -L "$binary" | awk 'NR > 1 {print $1}')
  codesign --force --sign - "$binary"
done
codesign --force --sign - "$runtime/sd-server"
}
if [[ -n "${SD_SERVER:-}" ]]; then bundle_sd; fi
uv build --wheel --out-dir "$STAGE/wheels" "$ROOT"
cp "$ROOT/packaging/README.md" "$ROOT/packaging/config.template.json" "$ROOT/packaging/install.sh" "$ROOT/packaging/uninstall.sh" "$STAGE/"
mkdir -p "$STAGE/docs"
cp -R "$ROOT/docs/models" "$STAGE/docs/"
cp "$ROOT/docs/app-adoption.md" "$STAGE/docs/"
chmod +x "$STAGE/install.sh" "$STAGE/uninstall.sh"
mkdir "$STAGE/SwiftClient"
cp "$ROOT/SwiftClient/Package.swift" "$STAGE/SwiftClient/"
for source in GPUPipelineClient GPUPipelineMonitor ClientExample; do
  ditto "$ROOT/SwiftClient/Sources/$source" "$STAGE/SwiftClient/Sources/$source"
done
WORK="$ROOT/build/macos-package"
rm -rf "$WORK"
mkdir -p "$WORK/scripts" "$WORK/root/Applications"
cp "$ROOT/packaging/postinstall" "$WORK/scripts/"
cp "$ROOT/scripts/gpu_pipeline_widget_bridge.py" "$STAGE/widget_bridge.py"
uv python install 3.12 --install-dir "$ROOT/build/python" --no-bin
ditto "$(cd "$ROOT/build/python/cpython-3.12-macos-aarch64-none" && pwd -P)" "$STAGE/python"
version=$("$STAGE/python/bin/python3" -IB -c 'import sys,tomllib; print(tomllib.load(open(sys.argv[1],"rb"))["project"]["version"])' "$ROOT/pyproject.toml")
echo "$version" > "$STAGE/VERSION"
xcodebuild -project "$ROOT/SwiftClient/GPUPipelineDesktop.xcodeproj" \
  -scheme GPUPipelineDesktop -configuration Release -derivedDataPath "$ROOT/build/mac" \
  -destination 'platform=macOS,arch=arm64' ARCHS=arm64 CODE_SIGN_INJECT_BASE_ENTITLEMENTS=NO \
  SPARKLE_PUBLIC_KEY="${SPARKLE_PUBLIC_KEY:-}" MARKETING_VERSION="$version" CODE_SIGN_IDENTITY=- CODE_SIGN_STYLE=Manual build
APP=GPUPipelineDesktop.app
ditto "$ROOT/build/mac/Build/Products/Release/$APP" "$STAGE/$APP"
test -d "$STAGE/$APP/Contents/PlugIns/GPUPipelineWidget.appex"
test "$(plutil -extract CFBundleIdentifier raw "$STAGE/$APP/Contents/Info.plist")" = codes.lonestar.gpupipeline
test "$(plutil -extract CFBundleIdentifier raw "$STAGE/$APP/Contents/PlugIns/GPUPipelineWidget.appex/Contents/Info.plist")" = codes.lonestar.gpupipeline.widget
swift build --package-path "$ROOT/SwiftClient" -c release --product GPUPipelineMonitor --arch arm64
bin="$(swift build --package-path "$ROOT/SwiftClient" -c release --arch arm64 --show-bin-path)"
helper="$STAGE/$APP/Contents/Helpers/GPUPipelineMonitor.app"
mkdir -p "$helper/Contents/MacOS" "$helper/Contents/Resources"
ditto "$bin/GPUPipelineMonitor" "$helper/Contents/MacOS/GPUPipelineMonitor"
resources="GPUPipelineClient_GPUPipelineMonitor.bundle"
ditto "$bin/$resources" "$helper/Contents/Resources/$resources"
cat > "$helper/Contents/Info.plist" <<PLIST
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>GPUPipelineMonitor</string>
<key>CFBundleIdentifier</key><string>codes.lonestar.gpupipeline.monitor</string>
<key>CFBundleName</key><string>GPU Pipeline Monitor</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$version</string>
<key>CFBundleVersion</key><string>13</string>
<key>NSPrincipalClass</key><string>NSApplication</string>
</dict></plist>
PLIST
"$ROOT/scripts/embed_activation.sh" "$STAGE"
case "${SIGNING_MODE:-development}" in
  development)
    sparkle="$STAGE/$APP/Contents/Frameworks/Sparkle.framework"
    for nested in "$sparkle"/Versions/B/XPCServices/*.xpc "$sparkle"/Versions/B/Updater.app "$sparkle"/Versions/B/Autoupdate; do
      codesign --force --sign - --preserve-metadata=entitlements "$nested"
    done
    codesign --force --sign - "$sparkle"
    codesign --force --sign - "$helper"
    codesign --force --sign - --entitlements "$ROOT/SwiftClient/Sources/GPUWidgetHost/GPUPipelineDesktop.entitlements" "$STAGE/$APP"
    ;;
  payload|release) "$ROOT/scripts/sign_macos_payload.sh" "$STAGE" ;;
  *) echo "Unknown SIGNING_MODE" >&2; exit 1 ;;
esac
codesign --verify --deep --strict "$STAGE/$APP"
rm -f "$DIST/$NAME.zip"
(cd "$DIST" && /usr/bin/zip -qy -r -X "$NAME.zip" "$NAME")
PAYLOAD="$WORK/root/Library/Application Support/GPU Pipeline Installer"
ditto "$STAGE" "$PAYLOAD"
mv "$PAYLOAD/$APP" "$WORK/root/Applications/"
pkgbuild --analyze --root "$WORK/root" "$WORK/components.plist"
"$STAGE/python/bin/python3" -IB - "$WORK/components.plist" "$version" <<'PY'
import plistlib, sys
with open(sys.argv[1], 'rb') as f:
    components = plistlib.load(f)
for component in components:
    # The original 0.3.0 app had a placeholder 1.0 marketing version.
    if sys.argv[2].startswith("0."):
        component['BundleIsVersionChecked'] = False
        component['BundleHasStrictIdentifier'] = False
    component['BundleIsRelocatable'] = False
    component['BundleOverwriteAction'] = 'upgrade'
with open(sys.argv[1], 'wb') as f:
    plistlib.dump(components, f)
PY
pkgbuild --root "$WORK/root" --component-plist "$WORK/components.plist" \
  --scripts "$WORK/scripts" --identifier com.gpupipeline.installer \
  --version "$version" --install-location / "$WORK/core.pkg"
echo '<plist version="1.0"><dict><key>arch</key><array><string>arm64</string></array><key>os</key><array><string>14.0</string></array></dict></plist>' > "$WORK/requirements.plist"
productbuild --synthesize --product "$WORK/requirements.plist" --package "$WORK/core.pkg" "$WORK/Distribution"
sed -i '' '/<installer-gui-script/a\
    <title>GPU Pipeline</title>\
    <domains enable_anywhere="false" enable_currentUserHome="false" enable_localSystem="true"/>\
    <conclusion file="conclusion.html"/>
' "$WORK/Distribution"
productbuild --distribution "$WORK/Distribution" --resources "$ROOT/packaging/resources" --package-path "$WORK" "$DIST/$NAME.pkg"
if [[ "${SIGNING_MODE:-development}" == release ]]; then
  "$ROOT/scripts/sign_macos_installer.sh" "$DIST/$NAME.pkg"
fi
(cd "$DIST" && for file in "$NAME.zip" "$NAME.pkg"; do shasum -a 256 "$file" > "$file.sha256"; done)
echo "Created $DIST/$NAME.pkg and ZIP"
