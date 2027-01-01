#!/bin/bash
# Run only on a disposable GitHub-hosted macOS runner for a release tag.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_REF:-}" == refs/tags/v* ]] || exit 1
: "${LSO_IDENTITIES_P12:?Missing base64 Developer ID Application and Installer identities}"
: "${LSO_P12_PASSWORD:?Missing PKCS12 password}"
: "${LSO_NOTARY_KEY:?Missing base64 App Store Connect key}"
: "${LSO_KEY_ID:?Missing key ID}" "${LSO_ISSUER_ID:?Missing issuer ID}"
umask 077
work="$(mktemp -d)"
chain="$work/release.keychain-db"
password="$(openssl rand -hex 32)"
trap 'security delete-keychain "$chain" || true; rm -rf "$work"' EXIT
security create-keychain -p "$password" "$chain"
security unlock-keychain -p "$password" "$chain"
security list-keychains -d user -s "$chain" "$HOME/Library/Keychains/login.keychain-db"
printf '%s' "$LSO_IDENTITIES_P12" | base64 -D > "$work/lso.p12"
security import "$work/lso.p12" -k "$chain" -P "$LSO_P12_PASSWORD" -T /usr/bin/codesign -T /usr/bin/productsign
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$password" "$chain" >/dev/null
printf '%s' "$LSO_NOTARY_KEY" | base64 -D > "$work/notary.p8"
xcrun notarytool store-credentials LSO --key "$work/notary.p8" --key-id "$LSO_KEY_ID" --issuer "$LSO_ISSUER_ID" --keychain "$chain"
unset LSO_IDENTITIES_P12 LSO_P12_PASSWORD LSO_NOTARY_KEY
rm "$work/notary.p8" "$work/lso.p12"
umask 022
seed="${SPARKLE_SIGNING_SEED:?Missing update signing seed}"
unset SPARKLE_SIGNING_SEED
NOTARY_KEYCHAIN="$chain" SIGNING_MODE=release scripts/package_macos.sh
NOTARY_KEYCHAIN="$chain" SPARKLE_SIGNING_SEED="$seed" scripts/archive_update.sh
