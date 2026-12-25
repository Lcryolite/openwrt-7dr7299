#!/usr/bin/env bash
set -euo pipefail

scripts=$(cd "$(dirname "$0")" && pwd)
source_dir=$(realpath "${1:?Expected a build tree}")
out=$(realpath -m "${2:?Expected a new artifact directory}")
official=$(sed -n 's/^official=//p' "$scripts/../configs/review-25.12.conf")
[[ $official =~ ^[0-9a-f]{40}$ ]]
cd "$source_dir"
for path in target/linux/generic/{backport-6.12/625-*,pending-6.12/{150-,151-,736-06-}*}.patch \
  package/base-files/files/{sbin/sysupgrade,etc/uci-defaults/11_network-migrate-bridges}; do
  git show "$official:$path" | cmp - "$path"
done
git diff --exit-code --stat "$official" -- \
  package/libs/{libpcap,mbedtls,openssl,uclient,ustream-ssl,zlib} \
  package/network/ipv6/odhcp6c package/network/services/{dnsmasq,dropbear,odhcpd,uhttpd} \
  package/system/{ca-certificates,procd} package/utils/{busybox,ucode} \
  package/network/services/hostapd/patches/{008-VLAN,040,041,042,043,050,927}'-*.patch'
cd "$source_dir/bin/targets/mediatek/filogic"
shopt -s nullglob
images=(*-tplink_tl-7dr7299-v1-squashfs-sysupgrade.itb)
[[ ${#images[@]} == 1 ]]
image=${images[0]}
prefix=${image%-squashfs-sysupgrade.itb}
manifest=$prefix.manifest
recovery=$prefix-initramfs-recovery.itb
for file in "$image" "$manifest" "$recovery" config.buildinfo; do
  [[ -s $file ]] || { echo "Missing $file" >&2; exit 1; }
done
sha256sum -c sha256sums --quiet
(( $(stat -c %s "$image") <= 96 * 1024 * 1024 ))
grep -E '^kernel - 6\.12\.123(~|[- ])' "$manifest"
for version in 'dnsmasq-full - 2.93-r6' 'dropbear - 2026.95-r2' 'libopenssl3 - 3.5.10-r1' \
  'busybox - 1.37.0-r8' 'ca-bundle - 20261130-r1' 'procd - 2026.03.13~58eb263d-r2' \
  'ucode - 2026.07.09~b885dd0f-r5' 'libucode20230711 - 2026.07.09~b885dd0f-r5' \
  'libustream-openssl20201210 - 2026.03.01~99f1c0db-r2' \
  'libuclient20201210 - 2026.06.07~daad21fa-r2' 'zlib - 1.3.2-r2' \
  'odhcp6c - 2026.06.27~10a52220-r4' 'odhcpd-ipv6only - 2026.12.14~f2d9ebda-r1' \
  'uhttpd - 2026.11.05~93b05e0b-r3' 'wpad-openssl - 2025.08.26~ca266cc2-r11' \
  'hnat-detect - 1-r4' 'mtwifi-cfg-ucode - 4-r2'; do
  grep -Fx "$version" "$manifest" || {
    echo "Missing reviewed package $version" >&2
    exit 1
  }
done
for package in fitblk kmod-pppoe ppp-mod-pppoe kmod-dsa-rtl837x kmod-phy-rtl8261d kmod-sfp \
  kmod-mt_wifi7 kmod-mt_hwifi kmod-mtk_pci kmod-mt7992 kmod-mediatek_hnat \
  kmod-mtk_wed kmod-warp mt7988-wo-firmware wifi-profile \
  luci-app-mtwifi-cfg luci-theme-bootstrap firewall4 kmod-dummy kmod-nft-fullcone; do
  grep -q "^$package - " "$manifest" || {
    echo "Missing $package" >&2
    exit 1
  }
done
if grep -Ei '^(swconfig|kmod-switch-rtl837x|kmod-mt7996e|kmod-mt7992-firmware|7dr7299-data|mihomo|dockerd|.*(maofan|nikki|oxidns|tailscale|istore|ksmbd|passwall|ipt-fullcone).*) - ' "$manifest"; then
  echo "Unexpected package in clean firmware" >&2
  exit 1
fi
/usr/bin/python3 "$scripts/verify-25.12-fit.py" "$image" "$recovery"
bash "$scripts/verify-25.12-board.sh" "$image" "$source_dir"
install -m 600 "$source_dir/.config" build.config
cmp build.config "$source_dir/.config"
mkdir "$out"
"$source_dir/staging_dir/host/bin/fwtool" -i "$out/metadata.json" "$image"
jq -e '.version.target == "mediatek/filogic" and
       (.supported_devices | index("tplink,tl-7dr7299-v1") != null)' "$out/metadata.json"
cp "$image" "$recovery" "$manifest" config.buildinfo "$out/"
cd "$out"
sha256sum *.itb *.manifest config.buildinfo metadata.json | tee SHA256SUMS
