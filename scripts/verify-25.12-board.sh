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

expect_enabled() {
  local status
  # DT nodes without a status property are enabled.
  status=$(fdtget -d okay "$dtb" "$1" status)
  if [[ $status != okay && $status != ok ]]; then
    echo "$1 must be enabled, got status '$status'" >&2
    exit 1
  fi
  if (( $# == 2 )); then
    expect "$1" reg "$2"
  fi
}

fdtget -ts "$dtb" / compatible | grep -E '^tplink,tl-7dr7299-v1( |$)'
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

expect "$(fdtget "$dtb" /__symbols__ ssusb1)" status okay
eth=$(fdtget "$dtb" /__symbols__ eth)
expect "$eth" status okay
for mac in 0 1 2; do
  expect "$eth/mac@$mac" status okay
  expect "$eth/mac@$mac" reg "$mac"
done
if fdtget -p "$dtb" "$eth" | grep -Fxq mediatek,wed; then
  echo "Ethernet must leave the WED instances to WARP" >&2
  exit 1
fi
expect "$eth/mac@0" phy-mode internal
expect "$eth/mac@1" phy-mode usxgmii
expect "$eth/mac@1" managed in-band-status
expect "$eth/mac@2" phy-mode 10gbase-r
expect_enabled "$eth/mdio-bus"
wan_phy=$eth/mdio-bus/ethernet-phy@1
expect_enabled "$wan_phy" 1
expect "$eth/mac@1" phy-handle "$(fdtget "$dtb" "$wan_phy" phandle)"

gsw=$(fdtget "$dtb" /__symbols__ switch)
expect "$gsw" status okay
expect "$gsw" dsa,member "0 0"
for port in 0 1; do
  expect "$gsw/ports/port@$port" reg "$port"
  expect "$gsw/ports/port@$port" status disabled
done
expect_enabled "$gsw/ports/port@6" 6
expect "$gsw/ports/port@6" phy-mode internal
expect "$gsw/ports/port@6" ethernet "$(fdtget "$dtb" "$eth/mac@0" phandle)"
switch=$eth/mdio-bus/switch@1d
expect_enabled "$switch" 29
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
expect_enabled "$switch/ports/port@3" 3
expect "$switch/ports/port@3" phy-mode 10gbase-r
expect "$switch/ports/port@3" ethernet "$(fdtget "$dtb" "$eth/mac@2" phandle)"
for link in "$eth"/mac@{0,2} "$gsw/ports/port@6" "$switch/ports/port@3"; do
  expect "$link/fixed-link" speed 10000
  fdtget "$dtb" "$link/fixed-link" full-duplex >/dev/null
done
tag=${3:-mxl862_8021q}
expect "$switch/ports/port@3" dsa-tag-protocol "$tag"
expect "$switch" dsa,member "1 0"

for port in 2 3 4 5 6 7; do
  if (( port < 4 )); then
    node=$gsw/ports/port@$port
    phy=$gsw/mdio/ethernet-phy@$port
  else
    node=$switch/ports/port@$port
    phy=$switch/mdio/phy@$port
  fi
  expect_enabled "$node" "$port"
  expect_enabled "$phy" "$port"
  expect "$node" label "lan$((port - 1))"
  expect "$node" phy-mode internal
  expect "$node" phy-handle "$(fdtget "$dtb" "$phy" phandle)"
done
sfp=$(fdtget "$dtb" /__symbols__ sfp0)
i2c=$(fdtget "$dtb" /__symbols__ i2c1)
expect_enabled "$switch/ports/port@8" 8
expect "$switch/ports/port@8" label sfp
expect "$switch/ports/port@8" phy-mode 10gbase-r
expect "$switch/ports/port@8" managed in-band-status
expect "$switch/ports/port@8" sfp "$(fdtget "$dtb" "$sfp" phandle)"
expect_enabled "$sfp"
expect "$sfp" compatible sff,sfp
expect "$sfp" i2c-bus "$(fdtget "$dtb" "$i2c" phandle)"
expect "$i2c" status okay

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
kernel_version=6.12.123
kernel_config=$source_dir/build_dir/target-aarch64_cortex-a53_musl/linux-mediatek_filogic/linux-$kernel_version/.config
for symbol in MEDIATEK_NETSYS_V3 BRIDGE_VLAN_FILTERING NET_DSA_TAG_MTK "NET_DSA_TAG_${tag^^}" DEBUG_FS LEDS_TRIGGER_NETDEV; do
  grep -Fx "CONFIG_$symbol=y" "$kernel_config"
done
grep -Fx 'CONFIG_NET_MEDIATEK_HNAT=m' "$kernel_config"

read_image_file() {
  unsquashfs -cat -o "$((header + root_offset))" "$image" "$1"
}

check_board_default() {
  read_image_file "etc/board.d/$1" | awk -v expected="$2" '
    { $1 = $1 }
    /^tplink,tl-7dr7299-v1[|)]/ { board = 1 }
    $0 == ";;" { board = 0 }
    board && $0 == expected { found++ }
    END { exit found != 1 }
  ' || { echo "Missing or duplicate TL-7DR7299 default in $1" >&2; exit 1; }
}

check_board_default 01_leds 'ucidef_set_led_netdev "sfp" "SFP+" "green:sfp" "sfp" "link tx rx"'
check_board_default 05_compat-version 'ucidef_set_compat_version "1.1"'
read_image_file etc/board.d/02_network | awk '
  /^[[:space:]]*(#|$)/ { next }
  { $1 = $1 }
  $0 == "mediatek_setup_interfaces()" { setup = 1 }
  $0 == "}" { setup = 0 }
  setup && /(^|[|])tplink,tl-7dr7299-v1[|)]/ { branches++ }
  setup && $0 == "tplink,tl-7dr7299-v1)" { board = (previous == ";;" || previous == "case $board in") }
  $0 == ";;" { board = 0 }
  board && /ucidef_set_interface(s_lan_wan|_lan|_wan)?[[:space:]]/ { writes++ }
  board && $0 == "ucidef_set_interfaces_lan_wan \"lan1 lan2 lan3 lan4 lan5 lan6 sfp\" \"eth1\"" { ports = 1 }
  board && $0 == "ucidef_set_interface \"lan\" ipaddr \"192.168.6.1\"" { lan = 1 }
  /(^|[^0-9.])192\.168\.6\.1([^0-9.]|$)/ { addresses++ }
  { previous = $0 }
  END { exit !(branches == 1 && writes == 2 && ports && lan && addresses == 1) }
' || { echo "Expected TL-7DR7299 ports and a board-only LAN address of 192.168.6.1" >&2; exit 1; }
read_image_file bin/config_generate | grep -F 'lan) ipad=${ipaddr:-"192.168.1.1"} ;;'

commands=(sbin/block usr/sbin/ethtool etc/init.d/fstab
  usr/sbin/pppd usr/lib/pppd/2.5.5/pppoe.so lib/netifd/proto/ppp.sh lib/netifd/ppp-net-init)
listing=$(unsquashfs -ll -o "$((header + root_offset))" "$image" "${commands[@]}" etc/rc.d/S11fstab etc/board.d)
if grep -Fq 'squashfs-root/etc/board.d/99-lan-ip' <<< "$listing"; then
  echo "99-lan-ip would override the board LAN address" >&2
  exit 1
fi
for path in "${commands[@]}"; do
  grep -E "^-..x.* [1-9][0-9]* .* squashfs-root/$path$" <<< "$listing" || {
    echo "Missing executable /$path" >&2
    exit 1
  }
done
ppp_files="$source_dir/package/network/services/ppp/files"
read_image_file lib/netifd/proto/ppp.sh | cmp - "$ppp_files/ppp.sh"
read_image_file lib/netifd/ppp-net-init | cmp - "$ppp_files/lib/netifd/ppp-net-init"
read_image_file etc/capabilities/pppd.json | cmp - "$ppp_files/pppd.capabilities"
read_image_file usr/share/acl.d/pppd.json | cmp - "$ppp_files/pppd_acl.json"
grep -F 'squashfs-root/etc/rc.d/S11fstab -> ../init.d/fstab' <<< "$listing"
read_image_file etc/init.d/fstab | cmp - "$source_dir/package/system/fstools/files/fstab.init"
read_image_file etc/hotplug.d/block/10-mount | cmp - "$source_dir/package/system/fstools/files/mount.hotplug"
path=etc/uci-defaults/09-7dr7299-fstab
read_image_file "$path" | cmp - "$source_dir/target/linux/mediatek/filogic/base-files/$path"
read_image_file "$path" | grep -F "option anon_usb_ext4 '1'"

read_image_file sbin/block | strings | grep -Fx anon_usb_ext4
read_image_file etc/modules.d/54-usb-xhci-hcd | grep -Fx xhci-hcd
read_image_file etc/modules.d/54-usb-xhci-mtk | grep -Fx xhci-mtk-hcd
read_image_file etc/modules.d/usb-storage | grep -Fx usb-storage
read_image_file etc/modules.d/usb-storage-uas | grep -Fx uas
read_image_file etc/modules.d/30-fs-ext4 | grep -Fx ext4
for driver in USB_XHCI_HCD:xhci-hcd USB_XHCI_MTK:xhci-mtk-hcd USB_STORAGE:usb-storage \
    USB_UAS:uas SCSI:scsi_mod BLK_DEV_SD:sd_mod EXT4_FS:ext4; do
  symbol=CONFIG_${driver%:*}
  module=${driver#*:}.ko
  if grep -Fx "$symbol=y" "$kernel_config"; then
    read_image_file "lib/modules/$kernel_version/modules.builtin" | grep -Fx "$module"
  else
    grep -Fx "$symbol=m" "$kernel_config"
    read_image_file "lib/modules/$kernel_version/$module" >/dev/null
  fi
done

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
