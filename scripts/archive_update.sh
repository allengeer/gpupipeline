#!/bin/bash
set -euo pipefail
app=dist/GPU-Pipeline-macos-arm64/GPUPipelineDesktop.app
archive=dist/GPUPipelineDesktop.zip
: "${SPARKLE_SIGNING_SEED:?Missing release seed}"
seed="$SPARKLE_SIGNING_SEED"
unset SPARKLE_SIGNING_SEED
codesign --verify --strict --deep -R='anchor apple generic and certificate leaf[subject.OU] = "Z4XV8FPRJF"' "$app"
ditto -c -k --keepParent "$app" "$archive"
xcrun notarytool submit "$archive" --keychain-profile LSO --keychain "$NOTARY_KEYCHAIN" --wait
xcrun stapler staple "$app"
xcrun stapler validate "$app"
spctl --assess --type execute "$app"
rm "$archive"
ditto -c -k --keepParent "$app" "$archive"
printf '%s\n' "$seed" | swift scripts/sign_feed.swift "$archive" "$app/Contents/Info.plist" >dist/appcast.xml
(cd dist && shasum -a 256 GPUPipelineDesktop.zip appcast.xml > updates.sha256)
