#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
if (( $# )); then
  echo "Usage: scripts/prepare-25.12.sh (run in a clean source checkout)" >&2
  exit 2
fi
if [[ -e .config || -e feeds.conf ]]; then
  echo "Found .config or feeds.conf. Use a clean checkout or update your existing configuration with make defconfig." >&2
  exit 1
fi

./scripts/feeds update -a
./scripts/feeds install -a
bash scripts/profile-25.12.sh "$PWD"
