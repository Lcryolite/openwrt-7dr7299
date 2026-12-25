# ImmortalWrt 25.12 for TP-Link TL-7DR7299 v1

**Experimental · Linux 6.12.123 · MT7988 and MT7992**

This checkout is the build root. It includes the Wi-Fi 7 SDK, board support,
five local feeds, driver sources and the firmware files for this profile.
The [clean workflow](.github/workflows/clean.yml) builds the checked-out
revision. Preparing the board requires no other repositories or Git history.

## Build

Use a clean checkout on Linux with the host packages listed in the workflow.
Run these commands at the repository root.

```sh
bash scripts/prepare-25.12.sh
make -j8 download
make -j4
bash scripts/verify-25.12.sh . artifacts
(cd artifacts && sha256sum -c SHA256SUMS)
```

The first command links the bundled feeds and generates `.config` for this
board. It stops if a local configuration already exists. Use `make defconfig`
to refresh an existing configuration. For a disconnected build, populate
`dl/` with the results of `make download` for the same configuration first.
Linux, the compiler and ordinary package archives still use the standard
OpenWrt download and hash checks.

The verification step checks the reviewed sources, both FITs, board layout,
installed drivers, configuration and package versions. It writes a new
`artifacts/` directory with the sysupgrade and recovery images, manifest,
`config.buildinfo`, metadata, verified `dsa-tag-protocol`, HNAT counter
decoder and checksums. Keep the complete `.config`, signing keys and build
outputs private.

### Seven-port routing

The default image uses MTK tags on LAN1–2 and `mxl862_8021q` on LAN3–6
and SFP. All seven ports can participate in HNAT for eligible unicast
flows to and from the eth1 WAN. Keep the active ports of each switch on
one unfiltered bridge. Linux bridges traffic between Realtek ports.
Splitting a switch across bridges or enabling VLAN filtering returns
that switch to software routing. Filtering a shared bridge affects both
switches. Check `/sys/kernel/debug/hnat/hnat_stats` for the live GDMA
targets and verify flow counters under load. Hardware validation is pending. See the
[port checks and fallback build](docs/25.12-compatibility.md#mxl-acceptance-checks).

For RTL8_4 local switching and software routing on LAN3–6 and SFP, build
with `make -j4 TL_7DR7299_MXL=0 world` and verify with
`bash scripts/verify-25.12.sh . rtl8-4-artifacts rtl8_4`.

## Source layout

| Component | Maintained files |
| --- | --- |
| Board | [DTS](target/linux/mediatek/dts/mt7988a-tplink-tl-7dr7299-v1.dts), [image recipe](target/linux/mediatek/image/filogic.mk), [platform files](target/linux/mediatek/filogic/base-files) |
| Wireless | [MAC](package/mtk/drivers/mt_wifi7/src), [HIF](package/mtk/drivers/mt_hwifi/src), [OSAL](package/mtk/drivers/mt_wifi_osal/src), [WARP](package/mtk/drivers/warp/src) |
| Ethernet | [HNAT](target/linux/mediatek/files-6.12/drivers/net/ethernet/mediatek/mtk_hnat), [RTL837x](package/kernel/rtl837x-dsa/src), [RTL8261D](package/kernel/rtl8261d/src) |
| System | [MediaTek utilities](package/mtk/applications), [feeds](feeds-src), [board profile](configs/tl-7dr7299-v1.25.12.config) |

Edit these sources directly. The kernel still uses OpenWrt's normal patch
series for changes to upstream Linux files. See the [maintenance guide](docs/25.12-maintenance.md)
for upstream history, attribution, licensing and updates.

## Device status

The profile uses LuCI Bootstrap, APK, DSA, nftables, HNAT and WED. Use Ethernet
for initial setup. New radios start disabled. Configure the root password and
wireless security first. Review network, VLAN and DNS settings before migrating
from [24.10](https://github.com/Lcryolite/openwrt-7dr7299/tree/24.10).

Hardware and upgrade testing remain outstanding. See the [hardware checks](docs/25.12-compatibility.md),
[package review](docs/25.12-packages.md) and [kernel review](docs/25.12-review.md).
