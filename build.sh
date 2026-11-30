#!/bin/bash
# Usage: ./build.sh [version]  -> tv2lox_v<version>.zip (plugin.cfg at archive root)
set -euo pipefail
cd "$(dirname "$0")"
VER="${1:-$(grep -m1 '^VERSION=' plugin.cfg | cut -d= -f2)}"
OUT="tv2lox_v${VER}.zip"
for s in 64 128 256 512; do [ -f "icons/icon_${s}.png" ] || { echo "ERROR: icons/icon_${s}.png missing"; exit 1; }; done
grep -q "^VERSION=${VER}$" plugin.cfg || { echo "ERROR: plugin.cfg VERSION != ${VER}"; exit 1; }
rm -f "$OUT"
zip -qr "$OUT" . -x '.git/*' '.github/*' 'tests/*' '*/__pycache__/*' '*.pyc' '*.zip' 'build.sh' 'release.cfg' 'templates/*' 'CHANGELOG.md' '.DS_Store'
unzip -l "$OUT" | grep -qE ' plugin\.cfg$' || { echo "ERROR: plugin.cfg not at archive root"; exit 1; }
echo "Built $OUT"
