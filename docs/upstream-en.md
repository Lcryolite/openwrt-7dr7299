<div align="center">

# TP-Link TL-7DR7299 v1 · ImmortalWrt 6.6.94 Sealed

**Lean, hardened daily-driver firmware for TP-Link TL-7DR7299 v1**  
Full proprietary MT7992 Wi-Fi 7 &amp; HNAT/WED offload · On-device verified fixes for WPA3 multicast drops, proxy stalls &amp; cross-STA PPE misbinds

[简体中文](./README.md) · **English**

[![Latest Release](https://img.shields.io/github/v/release/Ecattea/openwrt-7dr7299?style=flat-square&label=Release&color=2563eb)](https://github.com/Ecattea/openwrt-7dr7299/releases/latest)
![Kernel](https://img.shields.io/badge/Kernel-Linux%206.6.94-0f766e?style=flat-square)
![Base](https://img.shields.io/badge/Base-padavanonly%406b7374feb-475569?style=flat-square)
![Patches](https://img.shields.io/badge/Driver%20Patches-11%20Baked--in-7c3aed?style=flat-square)

<br />

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/architecture-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="./docs/architecture-light.svg" />
  <img alt="TL-7DR7299 v1 6.6.94 Sealed Offload and Patch Architecture" src="./docs/architecture-light.svg" width="920" />
</picture>

</div>

## Firmware Overview

| Item | Specification |
| :--- | :--- |
| **Device** | TP-Link TL-7DR7299 v1 (`tplink,tl-7dr7299-v1`) |
| **Platform** | MediaTek MT7988A (Cortex-A73) + MT7992 proprietary Wi-Fi 7 (`20240805` firmware) |
| **RF Front End** | Radio 1: `iPA/iLNA` · Radio 2: `ePA/eLNA` (matching known-good baseline) |
| **Source Base** | `padavanonly/immortalwrt-mt798x-6.6` (`mt798x-mt799x-6.6-mtwifi` @ `6b7374feb`), forked from [huladabang/openwrt-7dr7299](https://github.com/huladabang/openwrt-7dr7299) |
| **Default Access** | `http://192.168.6.1` · User `root` · Empty initial password (set immediately on first login) |
| **Downloads** | See [Releases](https://github.com/Ecattea/openwrt-7dr7299/releases/latest) for `.itb` images, stripped `.ko` modules, and `SHA256SUMS` |

## Key Fixes Over Upstream

All 11 driver and kernel patches are baked directly into `/rom` (no `/overlay` module overrides), targeting four classes of hardware-reproduced defects on TL-7DR7299 v1:

| Problem Domain | Root Cause Reproduced on Device | Baked-in Fix |
| :--- | :--- | :--- |
| **WPA3/PMF Multicast & Broadcast Black Hole** | Pure WPA3 broke ARP / mDNS / LocalSend: `mt_wifi` WTBL GTK install failed (`Key Loc=8191`), dual-band teardown freed shared EC tables, and `mt_hwifi` routed BMC frames into WED | `980` + `980-110` + `070`: independent PTK/GTK/IGTK/BIGTK installs, safe multi-interface active counting, and BMC bypass around WED/HNAT |
| **Proxy Stalls & `sent_ppd` WAN Black Hole** | Non-stock `do_hnat_cpu_to_ge()` and stale `sent_ppd` across RX descriptors in `mtk_poll_rx()` stalled connections | `010` + `999991`: drop `do_hnat_cpu_to_ge()` + backport `padavanonly 60d2c1ed` per-descriptor `sent_ppd = 0` |
| **Downlink PPE1 Cross-STA Misbind** | Legacy two-stage `UDF_HNAT_PRE_FILLED` wrote directly into hardware PPE slots without ownership checks, misbinding PC downloads onto another STA's MAC/port under hash-bucket concurrency | `999992` + `999993` + `999995`: unified multi-PPE allocation, MediaTek `foe_flow` software staging + commit-lock key re-check, TX `dmac` + lightweight `IPV4_HNAPT` CT ownership guards, read-only `flow_stats` (13 counters), safe `hnat_warm_init`, and bridged `bfib1.ttl=0` |
| **Entry Delete, Cache Flush, Lifecycle & QDMA Edge Cases** | `hook_toggle` re-armed SMA timer on disable, lockless `memset(0)` entry deletion, missing `cah_lock`/`PPE_CAH_DBG` flush, cleared WDMA callbacks, `strncmp` on binary MACs, `fq_ring` tail overwrite into `tx_ring[0]`, and missing TX `dma_wmb()` | `999994` + `999996` + `999997`: SMA timer fix, safe `__entry_delete()` / `__hnat_cache_clr()` / `hnat_flow_entry_delete_by_mac()` / `skb_cow_head()`, `mtk_init_fq_dma()` `cnt - 1` tail fix, and `dma_wmb()` + `WRITE_ONCE(desc->txd3, txd3)` ordering |

<details>
<summary><strong>Expand all 11 baked-in patches (0-fuzz verified)</strong></summary>

#### Wi-Fi 7 (`mt_wifi7` / `mt_hwifi`)
- [`patches/6.6/mt_wifi7/980-fix-wtbl-group-key-install.patch`](./patches/6.6/mt_wifi7/980-fix-wtbl-group-key-install.patch): Converts mutually exclusive `if / else if` branches in `cmm_sec.c` into independent PTK/GTK, IGTK, and BIGTK installs (`keyloc0=8191` fix).
- [`patches/6.6/mt_wifi7/980-110-mt_wifi7-fix-multi-inf-active-cnt-and-teardown-guards.patch`](./patches/6.6/mt_wifi7/980-110-mt_wifi7-fix-multi-inf-active-cnt-and-teardown-guards.patch): Counts active adapters across `physical_device_list` to prevent single-band reloads from freeing shared WPA3/OWE EC tables.
- [`patches/6.6/mt_hwifi/070-mt_hwifi-skip-wed-hnat-hook-on-bmc-tx.patch`](./patches/6.6/mt_hwifi/070-mt_hwifi-skip-wed-hnat-hook-on-bmc-tx.patch): Excludes `TK_MGMT_BMC` broadcast/multicast frames from WED/HNAT offload hooks.

#### MediaTek HNAT & Ethernet (`mtk_hnat` / `mtk_eth_soc`)
- [`patches/6.6/mtk_hnat/010-mtkhnat-disable-cpu-to-ge.patch`](./patches/6.6/mtk_hnat/010-mtkhnat-disable-cpu-to-ge.patch): Disables non-stock `do_hnat_cpu_to_ge()` ping-pong path.
- [`patches/6.6/kernel/999991-7dr7299-mtk_eth_soc-reset-sent-ppd-per-rx-desc.patch`](./patches/6.6/kernel/999991-7dr7299-mtk_eth_soc-reset-sent-ppd-per-rx-desc.patch): Resets `sent_ppd = 0` per RX descriptor (`padavanonly 60d2c1ed`).
- [`patches/6.6/kernel/999992-7dr7299-mtk_hnat-unify-multi-ppe-table-alloc.patch`](./patches/6.6/kernel/999992-7dr7299-mtk_hnat-unify-multi-ppe-table-alloc.patch): Unifies multi-PPE table allocation, fallback sizing, and failure cleanup.
- [`patches/6.6/kernel/999993-7dr7299-mtk_hnat-use-foe-flow-for-whnat-tx-bind.patch`](./patches/6.6/kernel/999993-7dr7299-mtk_hnat-use-foe-flow-for-whnat-tx-bind.patch): Removes `UDF_HNAT_PRE_FILLED`, backports MediaTek `foe_flow` software staging + commit-lock `orig_pkt_type` key re-check.
- [`patches/6.6/kernel/999994-7dr7299-mtk_hnat-fix-hook-toggle-sma-timer.patch`](./patches/6.6/kernel/999994-7dr7299-mtk_hnat-fix-hook-toggle-sma-timer.patch): Prevents `hook_toggle` disable from re-arming `hnat_sma_build_entry_timer`.
- [`patches/6.6/kernel/999995-7dr7299-mtk_hnat-add-ownership-guards-and-flow-stats.patch`](./patches/6.6/kernel/999995-7dr7299-mtk_hnat-add-ownership-guards-and-flow-stats.patch): Adds TX `dmac` guard + lightweight `IPV4_HNAPT` CT ownership check, read-only `/sys/kernel/debug/hnat/flow_stats` (13 `atomic64_t` counters), safe `hnat_warm_init`, and bridged `bfib1.ttl=0` fix (MTK `efde37b3`).
- [`patches/6.6/kernel/999996-7dr7299-mtk_hnat-safe-entry-delete-cache-clr-and-cow.patch`](./patches/6.6/kernel/999996-7dr7299-mtk_hnat-safe-entry-delete-cache-clr-and-cow.patch): Backports `__hnat_cache_clr()` (`cah_lock` + `PPE_CAH_DBG`), `__entry_delete()`, `hnat_flow_entry_delete_by_mac()`, preserves `hnat_get_wdma_*` on disable, fixes `foe_clear_entry()`, and adds keepalive `skb_cow_head()` (MTK `1f00a035`).
- [`patches/6.6/kernel/999997-7dr7299-mtk_eth_soc-fix-fq-ring-tail-and-tx-desc-order.patch`](./patches/6.6/kernel/999997-7dr7299-mtk_eth_soc-fix-fq-ring-tail-and-tx-desc-order.patch): Fixes `mtk_init_fq_dma()` `cnt - 1` tail overwrite into `tx_ring[0]` and enforces `txd4..txd8` → `dma_wmb()` → `WRITE_ONCE(desc->txd3, txd3)` in `mtk_tx_set_dma_desc_v2()`.

</details>

## Package Selection (373 Packages Total)

| Group | Packages |
| :--- | :--- |
| **Networking & Proxy** | **Nikki `v1.26.2`** + **Mihomo Meta `v1.19.32`** (`kmod-dummy`, `kmod-tun`, `nft-tproxy`, `dnsmasq-full`, `yq`), TurboACC (MTK HNAT / WED / WARP) |
| **Web UI & Utilities** | **Vantage `v1.3.3`** theme & dashboard, LuCI file manager, Chinese localization, `ttyd` (required by TurboACC — **do not remove**), `nlbwmon`, `miniupnpd-nftables`, `avahi-dbus-daemon`, `tcpdump`, `jq`, `htop`, `openssh-sftp-server` |
| **USB Storage** | USB 3.0 + UAS + `ext4` / `exFAT` / `NTFS3` / `vfat` / `btrfs` |
| **Stripped** | iStore & dedicated feed/deps (`luci-app-store`, `taskd`, etc.), OpenClash / Ruby, Tailscale, Samba4 / `wsdd2`, eQoS, Docker, PassWall, DiskMan, ZeroTier |

## Build & Flashing

<details>
<summary><strong>GitHub Actions Build Workflow</strong></summary>

1. Open the **Actions** tab, select **Build TL-7DR7299 closed-source Wi-Fi firmware**, and click **Run workflow**.
2. `artifact_only` defaults to `true` (uploads Actions Artifacts only without publishing a Release); uncheck it only when intentionally cutting a release.
3. CI enforces automated verification gates:
   - Asserts iStore and stripped packages/feeds are absent from `.config`;
   - Verifies legacy `UDF_HNAT_PRE_FILLED` / `is_hnat_pre_filled` symbols are removed across `*.c` / `*.h`;
   - Verifies all 7 sealed kernel patches and exported `mtkhnat.ko` symbols (`flow_stats`, `hnat_flow_entry_delete_by_mac`, `hnat_cache_clr`, `__entry_delete`, `synchronize_net`).

</details>

<details>
<summary><strong>Flashing & Verification Checklist</strong></summary>

- **Use sysupgrade image only**: Flash `immortalwrt-mediatek-filogic_a73-tplink_tl-7dr7299-v1-squashfs-sysupgrade.itb` for routine upgrades. Never flash `preloader.bin`, `bl31-uboot.fip`, or images for other devices as sysupgrade.
- **Verify checksums**: Match the downloaded image against the `SHA256SUMS` file published with each Release before flashing.
- **Keep-settings tip**: Register custom files (e.g., `/etc/nikki/ucode/hijack.ut`, `/etc/nikki/ucode/mixin.uc`, `/etc/opkg/distfeeds.conf`, `/etc/hotplug.d/iface/*`) in `/etc/sysupgrade.conf` and review `sysupgrade -l` before upgrading.

</details>

> [!WARNING]
> - This build uses a custom kernel `vermagic`. **Do not install third-party `kmod-*` packages** built against different kernels.
> - **Do not uninstall `ttyd`** — removing it also removes `luci-app-turboacc-mtk`.
> - Flashing third-party firmware carries bricking risk. Back up your configuration and critical partitions beforehand, and ensure you have a working TL-7DR7299 U-Boot recovery setup.

## Credits & References

- Base firmware & repo: [padavanonly/immortalwrt-mt798x-6.6](https://github.com/padavanonly/immortalwrt-mt798x-6.6) · [huladabang/openwrt-7dr7299](https://github.com/huladabang/openwrt-7dr7299)
- Driver patch references: [mediatek/mtk-openwrt-feeds](https://github.com/mediatek/mtk-openwrt-feeds) · [padavanonly/immortalwrt-mt798x-6.6#446](https://github.com/padavanonly/immortalwrt-mt798x-6.6/pull/446) (`sKyissKy`)
- Bundled apps: [nikkinikki-org/OpenWrt-nikki](https://github.com/nikkinikki-org/OpenWrt-nikki) · [anothaDev/luci-theme-vantage](https://github.com/anothaDev/luci-theme-vantage)
