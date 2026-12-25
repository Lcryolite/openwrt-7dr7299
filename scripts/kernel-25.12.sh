#!/usr/bin/env bash
set -euo pipefail

source_dir=${1:?usage: kernel-25.12.sh SOURCE_DIR OFFICIAL_COMMIT}
version_file="$source_dir/target/linux/generic/kernel-6.12"

# Refuse unexpected baselines so a source update requires a patch review.
grep -Fxq 'LINUX_VERSION-6.12 = .118' "$version_file" || {
  echo 'Expected Linux 6.12.118 in the pinned Wi-Fi 7 source tree' >&2
  exit 1
}

# https://cdn.kernel.org/pub/linux/kernel/v6.x/sha256sums.asc
cat > "$version_file" <<'KERNEL'
LINUX_VERSION-6.12 = .123
LINUX_KERNEL_HASH-6.12.123 = 392e4f76ff9c70efabf4dc6d35ed340934b8b8c58e1c02fe8e19c53d842d37d5
KERNEL

scripts=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
bash "$scripts/kernel-generic-25.12.sh" "$source_dir" "$2"

patches="$source_dir/target/linux/mediatek/patches-6.12"
# Linux 6.12.123 already checks for missing RX descriptors. Keep the
# vendor prefetch reset hunk that follows the upstreamed descriptor fix.
wed="$patches/999-wed-03-fix-wdma-rx-hang-on-wed1-after-SER.patch"
grep -q '^@@ .* mtk_wdma_rx_reset(' "$wed"
sed -i '/^@@ .* mtk_wdma_rx_reset(/,/^@@ .* mtk_wed_reset_dma(/{ /^@@ .* mtk_wed_reset_dma(/!d; }' "$wed"
grep -q '^@@ .* mtk_wed_reset_dma(' "$wed"

# Rebase RSS, tunnel and PPD hunks around the per-packet DMA reset.
# Account for aligned QoS and TTL extensions and preserve WED cleanup.
patch -f -F0 -p1 -d "$patches" < "$scripts/../patches/25.12/kernel/001-rebase-mediatek-6.12.123.patch"
