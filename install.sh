#!/bin/bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "$0")" && pwd -P)"
"$ROOT/scripts/package_macos.sh"
exec "$ROOT/dist/GPU-Pipeline-macos-arm64/install.sh" "$@"
