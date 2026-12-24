#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="$ROOT_DIR/immortalwrt"
JOBS="${JOBS:-12}"

cd "$SRC_DIR"

if [ ! -f .config ]; then
  "$ROOT_DIR/scripts/gen-config.sh"
fi

echo "=== [1/3] Downloading sources (dl/) ==="
export CURL_OPTIONS="${CURL_OPTIONS:---speed-time 25 --speed-limit 2048 --retry 2}"
make download -j8 || make download -j1 V=s

echo "=== [2/3] Compiling firmware (-j${JOBS}) ==="
make -j"${JOBS}" || make -j1 V=s

echo "=== [3/3] Verifying output artifacts ==="
OUT_DIR="$(find bin/targets/mediatek/filogic_a73 -maxdepth 0 -type d)"
ITB="$(find "$OUT_DIR" -maxdepth 1 -name '*tplink_tl-7dr7299-v1-squashfs-sysupgrade.itb' | head -n1)"
test -f "$ITB"
cp -f .config "$OUT_DIR/build.config"
make checksum
ls -lh "$ITB"
sha256sum "$ITB"
echo "BUILD COMPLETE: $ITB"
