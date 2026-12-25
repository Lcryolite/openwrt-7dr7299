#!/usr/bin/env bash
set -euo pipefail

image=${1:?Expected a TL-7DR7299 sysupgrade FIT}
source_dir=${2:?Expected the prepared 25.12 build tree}
dtb=$(mktemp)
trap 'rm -f "$dtb"' EXIT
header=$(od -An -N4 -j4 --endian=big -tu4 "$image")
fdt_offset=$(fdtget -tu "$image" /images/fdt-1 data-offset)
fdt_size=$(fdtget -tu "$image" /images/fdt-1 data-size)
root_offset=$(fdtget -tu "$image" /images/rootfs-1 data-offset)
dd if="$image" of="$dtb" iflag=skip_bytes,count_bytes skip="$((header + fdt_offset))" \
  count="$fdt_size" status=none

expect() {
  local actual
  actual=$(fdtget "$dtb" "$1" "$2")
  if [[ $actual != "$3" ]]; then
    echo "$1 $2 expected '$3', got '$actual'" >&2
    exit 1
  fi
}

factory=$(fdtget "$dtb" /__symbols__ factory)
wifi=$(fdtget "$dtb" /__symbols__ pcie0)/pcie@0,0/mt7992@0,0
expect "$factory" label Factory
[[ $(fdtget -tx "$dtb" "$factory" reg) == "180000 400000" ]]
fdtget "$dtb" "$factory" read-only >/dev/null
expect "$wifi" compatible mediatek,mt7992
expect "$wifi" mediatek,mtd-eeprom "$(fdtget "$dtb" "$factory" phandle) 0"
eeprom=$(fdtget "$dtb" /__symbols__ eeprom_factory_0)
expect "$wifi" nvmem-cells "$(fdtget "$dtb" "$eeprom" phandle)"
[[ $(fdtget -tx "$dtb" "$eeprom" reg) == "0 1e00" ]]

wed=$(fdtget "$dtb" /__symbols__ wed)
expect "$wed" wed_num 3
expect "$wed" pci_slot_map "0 1 2"
expect "$wed" compatible mediatek,wed
wdma=$(fdtget "$dtb" /__symbols__ wdma)
expect "$wdma" compatible mediatek,wed-wdma
[[ $(fdtget -tx "$dtb" "$wdma" reg) == "0 15104800 0 400 0 15104c00 0 400 0 15105000 0 400" ]]
for name in wed wed1 wed2; do
  node=$(fdtget "$dtb" /__symbols__ "$name")
  [[ $(fdtget -tx "$dtb" "$node" reg) == "0 15010000 0 2000 0 15012000 0 2000 0 15014000 0 2000" ]]
  expect "$node" interrupts "0 205 4 0 206 4 0 270 4"
done
expect "$(fdtget "$dtb" /__symbols__ wed1)" compatible mediatek,wed2
expect "$(fdtget "$dtb" /__symbols__ wed2)" compatible mediatek,wed3

ccif=$(fdtget "$dtb" /__symbols__ ap2woccif)
boot=$(fdtget "$dtb" /__symbols__ cpu_boot)
expect "$ccif" compatible mediatek,ap2woccif
expect "$ccif" interrupts "0 211 4 0 212 4 0 272 4"
expect "$boot" compatible mediatek,wocpu_boot
[[ $(fdtget -tx "$dtb" "$ccif" reg) == "0 151a5000 0 1000 0 152a5000 0 1000 0 153a5000 0 1000" ]]
[[ $(fdtget -tx "$dtb" "$boot" reg) == "0 15194000 0 1000 0 15294000 0 1000 0 15394000 0 1000" ]]

eth=$(fdtget "$dtb" /__symbols__ eth)
for dev in "$eth" "$eth"/mac@{0,1,2}; do
  expect "$dev" status okay
done
if fdtget -p "$dtb" "$eth" | grep -Fxq mediatek,wed; then
  echo "Ethernet must leave the WED instances to WARP" >&2
  exit 1
fi
gsw=$(fdtget "$dtb" /__symbols__ switch)
expect "$gsw" dsa,member "0 0"
expect "$gsw/ports/port@6" ethernet "$(fdtget "$dtb" "$eth/mac@0" phandle)"
switch=$eth/mdio-bus/switch@1d
expect "$(fdtget "$dtb" /__symbols__ gsw_port2)" label lan1
expect "$(fdtget "$dtb" /__symbols__ gsw_port3)" label lan2
expect "$eth/mac@1" phy-handle "$(fdtget "$dtb" "$eth/mdio-bus/ethernet-phy@1" phandle)"
expect "$switch" compatible realtek,rtl8372n
fdtget -tx "$dtb" "$switch" extra-init | awk '
  NF % 3 { exit 1 }
  {
    for (i = 1; i <= NF; i += 3)
      if ($i == "65d8" && $(i+2) == "0") masks[$(i+1)]++
  }
  END {
    if (length(masks) != 4 || masks["8"] != 1 || masks["40"] != 1 ||
        masks["400"] != 1 || masks["40000"] != 1) exit 1
  }
' || { echo "Unexpected RTL8372N LED polarity masks" >&2; exit 1; }
expect "$switch/ports/port@3" ethernet "$(fdtget "$dtb" "$eth/mac@2" phandle)"
tag=${3:-mxl862_8021q}
expect "$switch/ports/port@3" dsa-tag-protocol "$tag"
expect "$switch" dsa,member "1 0"
hnat=$(fdtget "$dtb" /__symbols__ hnat)
expect "$hnat" status okay
expect "$hnat" mtketh-soc "$(fdtget "$dtb" "$eth" phandle)"
expect "$hnat" mtketh-ppe-num 3
expect "$hnat" mtketh-max-gmac 3
expect "$hnat" mtketh-wan eth1
expect "$hnat" mtketh-lan lan
case "$tag" in
  rtl8_4) expect "$hnat" mtketh-lan2 eth2 ;;
  mxl862_8021q) expect "$hnat" mtketh-lan2 sfp ;;
  *) echo "Unexpected DSA protocol $tag" >&2; exit 1 ;;
esac
kernel_config=$source_dir/build_dir/target-aarch64_cortex-a53_musl/linux-mediatek_filogic/linux-6.12.123/.config
for symbol in MEDIATEK_NETSYS_V3 NET_DSA_TAG_MTK "NET_DSA_TAG_${tag^^}" DEBUG_FS; do
  grep -Fx "CONFIG_$symbol=y" "$kernel_config"
done
grep -Fx 'CONFIG_NET_MEDIATEK_HNAT=m' "$kernel_config"
expect "$switch/ports/port@3/fixed-link" speed 10000
for port in 4 5 6 7; do
  expect "$switch/ports/port@$port" label "lan$((port - 1))"
  expect "$switch/ports/port@$port" phy-handle "$(fdtget "$dtb" "$switch/mdio/phy@$port" phandle)"
done
expect "$switch/ports/port@8" label sfp
expect "$switch/ports/port@8" managed in-band-status

read_image_file() {
  unsquashfs -cat -o "$((header + root_offset))" "$image" "$1"
}

read_image_file etc/board.d/02_network | grep -A1 -F 'tplink,tl-7dr7299-v1)' |
  grep -F 'ucidef_set_interfaces_lan_wan "lan1 lan2 lan3 lan4 lan5 lan6 sfp" "eth1"'
read_image_file etc/config/mtkhnat | awk '
  $1 == "config" { global = ($2 == "global" && $3 == "global") }
  global && $1 == "option" && $2 == "enable" { enabled = $3 }
  END { exit enabled != 1 }
' || { echo "HNAT must be enabled on first boot" >&2; exit 1; }
read_image_file etc/modules.d/42-dsa-rtl837x | grep -Fx rtl8372n_dsa
read_image_file etc/uci-defaults/99-hnat-detect | grep -F '/usr/share/hnat-detect/firewall.sh'
l1=$(read_image_file etc/wireless/l1profile.dat)
grep -Fx 'INDEX0=MT7992' <<< "$l1"
grep -Fx 'INDEX0_EEPROM_offset=0x0' <<< "$l1"
grep -Fx 'INDEX0_EEPROM_size=0x15c800' <<< "$l1"
grep -Fx 'INDEX0_main_ifname=ra0;rai0' <<< "$l1"
grep -Fx 'INDEX0_apcli_ifname=apcli;apclii' <<< "$l1"
profile=/etc/wireless/mediatek/mt7992
grep -Fx "INDEX0_profile_path=$profile.1.dat" <<< "$l1"
wrapper=$(read_image_file "${profile#/}.1.dat")
grep -Fx 'WHNAT=1' <<< "$wrapper"
for band in 0 1; do
  path=$profile.b$band.dat
  grep -Fx "BN${band}_profile_path=$path" <<< "$wrapper"
  mode=$((22 + band))
  read_image_file "${path#/}" | grep -E "^WirelessMode=$mode(;$mode)*$"
done
read_image_file etc/modules.d/66-mt7992 | grep -F 'mt7992 option_type=5 rro_mode=4'
read_image_file lib/wifi/mtwifi.uc | grep -A1 -F '"type": "mtwifi"' | grep -F '"disabled": "1"'
read_image_file lib/wifi/mtwifi.uc | grep -Fx '        "noscan": 0,'
for path in lib/wifi/mtwifi.uc usr/share/ucode/mtwifi/converter.uc; do
  read_image_file "$path" | cmp - "$source_dir/package/mtk/applications/mtwifi-cfg-ucode/files/$path"
done
for path in usr/share/ucode/hnat/{detect,utils/sysnet,utils/fw4_parser}.uc; do
  read_image_file "$path" | cmp - "$source_dir/package/mtk/applications/hnat-detect/files/$path"
done

read_image_file sbin/sysupgrade | grep -F "list_conffiles | awk '{ print \$1 }' | sort -u"
read_image_file etc/uci-defaults/11_network-migrate-bridges |
  grep -F '[ -z "$ifname" ] && [ -n "$device" ] && [ "$device" != "br-$config" ]'
for path in sbin/sysupgrade etc/uci-defaults/11_network-migrate-bridges; do
  read_image_file "$path" | cmp - "$source_dir/package/base-files/files/$path"
done
