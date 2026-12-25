#!/usr/bin/env bash
set -euo pipefail

cd "${1:?Expected the pinned Wi-Fi 7 source tree}"
# Use ImmortalWrt's refreshed 6.12.122 series only where the stable kernel
# changed the backport base. git restore also retires now-upstream patches.
ref=8ad73ba681cad9344e94cd4ca2093d681fe28471
git fetch --no-tags --depth=1 https://github.com/immortalwrt/immortalwrt.git "$ref"
cd target/linux/generic
git restore --source="$ref" --worktree -- \
  backport-6.12/{610,611,612,613,630,780,781,782,783,784}-*.patch \
  pending-6.12/{452,710,736-03,791}-*.patch
