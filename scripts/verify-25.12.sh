#!/usr/bin/env bash
set -euo pipefail

scripts=$(cd "$(dirname "$0")" && pwd)
source_dir=$(realpath "${1:?Expected a build tree}")
out=$(realpath -m "${2:?Expected a new artifact directory}")
tag=${3:-mxl862_8021q}
cd "$source_dir"
bash "$scripts/reviewed-files-25.12.sh" | diff -u "$scripts/../configs/review-25.12.sha256" -
if compgen -G 'package/network/services/hostapd/patches/050-*.patch' >/dev/null; then
  echo "Unexpected hostapd association pruning patch" >&2
  exit 1
fi
cd "$source_dir/bin/targets/mediatek/filogic"
shopt -s nullglob
images=(*-tplink_tl-7dr7299-v1-squashfs-sysupgrade.itb)
[[ ${#images[@]} == 1 ]]
image=${images[0]}
prefix=${image%-squashfs-sysupgrade.itb}
manifest=$prefix.manifest
recovery=$prefix-initramfs-recovery.itb
for file in "$image" "$manifest" "$recovery" config.buildinfo build.config; do
  [[ -s $file ]] || { echo "Missing $file" >&2; exit 1; }
done
grep -Eq '^[0-9a-f]{64} \*build\.config$' sha256sums || {
  echo "Missing build.config in sha256sums" >&2
  exit 1
}
sha256sum -c sha256sums --quiet
cmp build.config "$source_dir/.config"
(( $(stat -c %s "$image") <= 96 * 1024 * 1024 ))
grep -E '^kernel - 6\.12\.123(~|[- ])' "$manifest"
for version in 'apk-openssl - 3.0.15-r1' 'busybox - 1.38.0-r9' 'dnsmasq-full - 2.93-r8' \
  'dropbear - 2026.95-r2' 'libopenssl3 - 3.5.10-r1' \
  'ca-bundle - 20261130-r1' 'procd - 2026.03.13~58eb263d-r2' \
  'ucode - 2026.07.09~b885dd0f-r5' 'libucode20230711 - 2026.07.09~b885dd0f-r5' \
  'libustream-openssl20201210 - 2026.03.01~99f1c0db-r2' \
  'libuclient20201210 - 2026.06.07~daad21fa-r2' 'zlib - 1.3.2-r2' \
  'odhcp6c - 2026.06.27~10a52220-r4' 'odhcpd-ipv6only - 2026.12.14~f2d9ebda-r1' \
  'ppp - 2.5.5-r2' 'ppp-mod-pppoe - 2.5.5-r2' \
  'mt7988-wo-firmware - 20261224-r1' 'eip197-mini-firmware - 20261224-r1' \
  'uhttpd - 2026.11.05~93b05e0b-r3' 'wpad-openssl - 2025.08.26~ca266cc2-r11' \
  'kmod-dsa-rtl837x - 6.12.123.2026.07.30~e306c165-r10' 'ip-bridge - 6.18.0-r2' \
  'kmod-mt_wifi7 - 6.12.123.2025.06.13~415824-r2' \
  'block-mount - 2026.05.23~16718b6e-r3' \
  'hnat-detect - 1-r7' 'mtwifi-cfg-ucode - 4-r2'; do
  grep -Fx "$version" "$manifest" || {
    echo "Missing reviewed package $version" >&2
    exit 1
  }
done
for package in fitblk kmod-pppoe kmod-phy-rtl8261d kmod-sfp \
  ethtool-full kmod-scsi-core kmod-usb-xhci-mtk kmod-usb3 kmod-usb-storage kmod-usb-storage-uas kmod-fs-ext4 \
  kmod-mt_hwifi kmod-mtk_pci kmod-mt7992 kmod-mediatek_hnat mtkhnat_util \
  kmod-mtk_wed kmod-warp wifi-profile \
  luci-app-mtwifi-cfg luci-theme-bootstrap firewall4 kmod-dummy kmod-nft-fullcone; do
  grep -q "^$package - " "$manifest" || {
    echo "Missing $package" >&2
    exit 1
  }
done
if grep -Ei '^(automount|ethtool|swconfig|kmod-switch-rtl837x|kmod-mt7996e|kmod-mt7992-firmware|7dr7299-data|mihomo|dockerd|.*(maofan|nikki|oxidns|tailscale|istore|ksmbd|passwall|ipt-fullcone).*) - ' "$manifest"; then
  echo "Unexpected package in clean firmware" >&2
  exit 1
fi
/usr/bin/python3 "$scripts/verify-25.12-fit.py" "$image" "$recovery" "$source_dir"
bash "$scripts/verify-25.12-board.sh" "$image" "$source_dir" "$tag"
mkdir "$out"
"$source_dir/staging_dir/host/bin/fwtool" -i "$out/metadata.json" "$image"
jq -e '.version.target == "mediatek/filogic" and
       .compat_version == "1.1" and (.compat_message | contains("DSA")) and
       (.new_supported_devices | index("tplink,tl-7dr7299-v1") != null)' "$out/metadata.json"
cp "$image" "$recovery" "$manifest" config.buildinfo "$scripts/hnat-25.12.awk" \
  "$scripts/rtl-vlan-sample.sh" "$scripts/rtl-vlan-check.awk" \
  "$scripts/check-vlan-isolation.py" "$scripts/mxl-vid-plan.py" "$out/"
cd "$out"
printf '%s\n' "$tag" > dsa-tag-protocol
sha256sum *.itb *.manifest config.buildinfo metadata.json dsa-tag-protocol hnat-25.12.awk \
  rtl-vlan-sample.sh rtl-vlan-check.awk check-vlan-isolation.py mxl-vid-plan.py | tee SHA256SUMS
