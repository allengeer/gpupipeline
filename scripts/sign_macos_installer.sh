#!/bin/bash
set -euo pipefail
pkg="${1:?Supply the package containing LSO-signed code}"
identity="Developer ID Installer: Lone Star Observatories LLC (Z4XV8FPRJF)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
productsign --timestamp --sign "$identity" "$pkg" "$tmp/signed.pkg"
pkgutil --check-signature "$tmp/signed.pkg" | grep -F "$identity"
set -- --keychain-profile "${NOTARY_PROFILE:-LSO}"
if [[ -n "${NOTARY_KEYCHAIN:-}" ]]; then set -- "$@" --keychain "$NOTARY_KEYCHAIN"; fi
xcrun notarytool submit "$tmp/signed.pkg" "$@" --wait --output-format json > "$tmp/result.json"
cat "$tmp/result.json"
test "$(plutil -extract status raw "$tmp/result.json")" = Accepted
xcrun stapler staple "$tmp/signed.pkg"
xcrun stapler validate "$tmp/signed.pkg"
spctl --assess --type install --verbose "$tmp/signed.pkg"
mv "$tmp/signed.pkg" "$pkg"
(cd "$(dirname "$pkg")" && shasum -a 256 "$(basename "$pkg")" > "$(basename "$pkg").sha256")
