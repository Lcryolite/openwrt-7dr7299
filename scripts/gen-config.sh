#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="$ROOT_DIR/immortalwrt"
SEED="$ROOT_DIR/configs/tl-7dr7299-v1.seed.config"

cd "$SRC_DIR"

cp defconfig/mt7988_mt7992.config .config
cat "$SEED" >> .config
printf 'CONFIG_GOLANG_EXTERNAL_BOOTSTRAP_ROOT="%s"\n' "$(go env GOROOT)" >> .config
make defconfig

echo "=== Verifying required config invariants ==="
required=(
  "CONFIG_TARGET_mediatek_filogic_a73_DEVICE_tplink_tl-7dr7299-v1=y"
  "CONFIG_MTK_WIFI7_FIRST_IF_IPAILNA=y"
  "# CONFIG_MTK_WIFI7_FIRST_IF_EPAELNA is not set"
  "CONFIG_MTK_WIFI7_SECOND_IF_EPAELNA=y"
  "CONFIG_PACKAGE_luci-theme-bootstrap=y"
  "CONFIG_PACKAGE_luci-theme-maofan=y"
  "CONFIG_PACKAGE_luci-app-maofan=y"
  "CONFIG_PACKAGE_maofan-data=y"
  "CONFIG_PACKAGE_luci-app-mtwifi-cfg=y"
  "CONFIG_PACKAGE_luci-app-turboacc-mtk=y"
  "CONFIG_PACKAGE_nikki=y"
  "CONFIG_PACKAGE_7dr7299-data=y"
  "CONFIG_PACKAGE_default-settings-chn=y"
  "CONFIG_PACKAGE_luci-i18n-base-zh-cn=y"
  "CONFIG_PACKAGE_mihomo-meta=y"
  "CONFIG_PACKAGE_luci-app-nikki=y"
  "CONFIG_PACKAGE_luci-app-oxidns=y"
  "CONFIG_PACKAGE_tailscale=y"
  "CONFIG_PACKAGE_luci-app-tailscale-community=y"
  "CONFIG_PACKAGE_ksmbd-server=y"
  "CONFIG_PACKAGE_luci-app-ksmbd=y"
  "CONFIG_PACKAGE_zram-swap=y"
  "CONFIG_PACKAGE_kmod-tcp-bbr=y"
  "CONFIG_PACKAGE_kmod-nft-fullcone=y"
)
for line in "${required[@]}"; do
  grep -Fqx "$line" .config || { echo "MISSING REQUIRED: $line"; exit 1; }
done

forbidden=(
  "CONFIG_PACKAGE_kmod-ipt-fullconenat"
  "CONFIG_PACKAGE_samba4-server"
  "CONFIG_PACKAGE_luci-app-samba4"
  "CONFIG_PACKAGE_autosamba"
  "CONFIG_PACKAGE_luci-theme-argon"
  "CONFIG_PACKAGE_avahi-dbus-daemon"
  "CONFIG_PACKAGE_luci-app-store"
  "CONFIG_PACKAGE_luci-app-eqos-mtk"
  "CONFIG_PACKAGE_luci-app-upnp"
  "CONFIG_PACKAGE_luci-app-nlbwmon"
  "CONFIG_PACKAGE_kmod-fs-btrfs"
  "CONFIG_PACKAGE_kmod-bonding"
  "CONFIG_PACKAGE_kmod-nf-ipvs"
  "CONFIG_PACKAGE_ebtables-legacy"
)
for sym in "${forbidden[@]}"; do
  if grep -qxE "${sym}=[ym]" .config; then
    echo "FORBIDDEN PACKAGE STILL ENABLED: $sym"
    exit 1
  fi
done

echo "ALL CONFIG INVARIANTS PASSED."
