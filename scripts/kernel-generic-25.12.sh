#!/usr/bin/env bash
set -euo pipefail

cd "${1:?Expected the pinned Wi-Fi 7 source tree}"
# Use ImmortalWrt's refreshed 6.12.122 series for stable kernel context,
# PPPoE socket reuse, bridge receive/ARP and PPE subflow expiry.
# git restore also retires now-upstream patches.
ref=${2:?Pass the reviewed ImmortalWrt commit}
git fetch --no-tags --depth=1 https://github.com/immortalwrt/immortalwrt.git "$ref"
# Martin Schiller's guard for the socket helper added in Linux 6.12.119.
git restore --source="$ref" --worktree -- \
  package/kernel/mac80211/patches/build/310-backports-handle-sk_requests_wifi_status-upstream-backport.patch
cd target/linux/generic
git restore --source="$ref" --worktree -- \
  backport-6.12/{610,611,612,613,630,780,781,782,783,784}-*.patch \
  backport-6.12/625-v7.4-pppoe-wait-for-rcu-readers-before-reusing-a-socket.patch \
  pending-6.12/{150,151,452,710,736-03,791}-*.patch \
  pending-6.12/736-06-net-mediatek-ppe-retire-expired-bridge-subflow.patch
