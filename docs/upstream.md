<div align="center">

# TP-Link TL-7DR7299 v1 · ImmortalWrt 6.6.94 Sealed

**面向主路由日常高负载场景的精简固化自编固件**  
保留原厂闭源 MT7992 Wi-Fi 7 与 HNAT/WED 硬件卸载 · 实机根治 WPA3 组播黑洞、代理卡死与下行跨终端错绑

**简体中文** · [English](./README_EN.md)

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

## 固件规格速览

| 项目 | 参数 |
| :--- | :--- |
| **目标机型** | TP-Link TL-7DR7299 v1（`tplink,tl-7dr7299-v1`） |
| **硬件平台** | MediaTek MT7988A（Cortex-A73）+ MT7992 闭源 Wi-Fi 7（`20240805` 固件） |
| **射频前端** | Radio 1：`iPA/iLNA` · Radio 2：`ePA/eLNA`（对齐已实测正常基线） |
| **源码底座** | `padavanonly/immortalwrt-mt798x-6.6`（`mt798x-mt799x-6.6-mtwifi` @ `6b7374feb`），Fork 自 [huladabang/openwrt-7dr7299](https://github.com/huladabang/openwrt-7dr7299) |
| **管理入口** | `http://192.168.6.1` · 用户 `root` · 初始密码为空（首登请立即修改） |
| **产物下载** | 前往 [Releases](https://github.com/Ecattea/openwrt-7dr7299/releases/latest) 获取 `.itb` 镜像、独立 `.ko` 模块与 `SHA256SUMS` |

## 核心修复亮点（相对上游底座）

本仓库所有驱动与内核修复均直接固化进 `/rom`（无 `/overlay` 模块覆盖），重点解决原版底座在 TL-7DR7299 实机上复现的 4 类顽疾：

| 缺陷域 | 实机症状与根因 | 固化修复方案 |
| :--- | :--- | :--- |
| **WPA3/PMF 组播与广播黑洞** | 双频开启纯 WPA3 后 ARP / mDNS / LocalSend 失效：`mt_wifi` WTBL 组密钥落盘异常（`Key Loc=8191`）、双频重载 teardown 竞态、`mt_hwifi` 将 BMC 帧送入 WED 丢包 | `980` + `980-110` + `070`：独立安装 PTK/GTK/IGTK/BIGTK、安全计数双频卸载、BMC 帧跳过 WED/HNAT |
| **代理大下载与 `sent_ppd` 卡死** | 非原厂 `do_hnat_cpu_to_ge()` 与 `mtk_poll_rx()` 未每 RX 描述符清零 `sent_ppd` 导致连接黑洞停流 | `010` + `999991`：移除非原厂回注路径 + 回移 `padavanonly 60d2c1ed` 每描述符重置 `sent_ppd` |
| **国内直连下行 PPE1 跨终端错绑** | Wi-Fi 两阶段预填（`UDF_HNAT_PRE_FILLED`）直接改写硬件槽且缺归属核验，并发同哈希组时把 PC 流错绑至另一终端 MAC/端口 | `999992` + `999993` + `999995`：统一多 PPE 分配、回移 MediaTek `foe_flow` 软件暂存 + 提交锁内流键复验、TX `dmac` + CT 归属守卫、只读 `flow_stats`（13 项计数）、安全 `hnat_warm_init`、桥接 `bfib1.ttl=0` |
| **删表、缓存、启停与 QDMA 边界** | 停用重装 SMA 定时器、无锁 `memset(0)` 删表、缺 `cah_lock` 缓存清理、停用清空 WDMA 回调、二进制 MAC 误用 `strncmp`、`fq_ring` 末项越界与 TX 描述符乱序 | `999994` + `999996` + `999997`：SMA 启停修正、安全 `__entry_delete()` / `__hnat_cache_clr()` / `hnat_flow_entry_delete_by_mac()` / `skb_cow_head()`、修复 `mtk_init_fq_dma()` `cnt - 1` 越界与 `dma_wmb()` 写序 |

<details>
<summary><strong>展开查看全部 11 份固化补丁明细（0-fuzz 校验通过）</strong></summary>

#### Wi-Fi 7 (`mt_wifi7` / `mt_hwifi`)
- [`patches/6.6/mt_wifi7/980-fix-wtbl-group-key-install.patch`](./patches/6.6/mt_wifi7/980-fix-wtbl-group-key-install.patch)：修复 `cmm_sec.c` 中 `if / else if` 互斥分支导致的 GTK/IGTK/BIGTK 漏装（`keyloc0=8191`）。
- [`patches/6.6/mt_wifi7/980-110-mt_wifi7-fix-multi-inf-active-cnt-and-teardown-guards.patch`](./patches/6.6/mt_wifi7/980-110-mt_wifi7-fix-multi-inf-active-cnt-and-teardown-guards.patch)：修正多接口活跃计数与 teardown 保护，防止单频重载误释放共享 WPA3/OWE 全局表。
- [`patches/6.6/mt_hwifi/070-mt_hwifi-skip-wed-hnat-hook-on-bmc-tx.patch`](./patches/6.6/mt_hwifi/070-mt_hwifi-skip-wed-hnat-hook-on-bmc-tx.patch)：使 `TK_MGMT_BMC` 广播/组播帧绕过 WED/HNAT 卸载钩子。

#### MediaTek HNAT & Ethernet (`mtk_hnat` / `mtk_eth_soc`)
- [`patches/6.6/mtk_hnat/010-mtkhnat-disable-cpu-to-ge.patch`](./patches/6.6/mtk_hnat/010-mtkhnat-disable-cpu-to-ge.patch)：禁用非原厂 `do_hnat_cpu_to_ge()`，避免本机回注触发 WAN 停流。
- [`patches/6.6/kernel/999991-7dr7299-mtk_eth_soc-reset-sent-ppd-per-rx-desc.patch`](./patches/6.6/kernel/999991-7dr7299-mtk_eth_soc-reset-sent-ppd-per-rx-desc.patch)：每 RX 描述符清零 `sent_ppd`（回移 `padavanonly 60d2c1ed`）。
- [`patches/6.6/kernel/999992-7dr7299-mtk_hnat-unify-multi-ppe-table-alloc.patch`](./patches/6.6/kernel/999992-7dr7299-mtk_hnat-unify-multi-ppe-table-alloc.patch)：统一多 PPE 表分配、降级容量一致与失败清理。
- [`patches/6.6/kernel/999993-7dr7299-mtk_hnat-use-foe-flow-for-whnat-tx-bind.patch`](./patches/6.6/kernel/999993-7dr7299-mtk_hnat-use-foe-flow-for-whnat-tx-bind.patch)：移除 `UDF_HNAT_PRE_FILLED`，回移 MediaTek `foe_flow` 软件候选表 + 提交锁内 `orig_pkt_type` 流键复验。
- [`patches/6.6/kernel/999994-7dr7299-mtk_hnat-fix-hook-toggle-sma-timer.patch`](./patches/6.6/kernel/999994-7dr7299-mtk_hnat-fix-hook-toggle-sma-timer.patch)：修复 `hook_toggle` 停用时误重装 `hnat_sma_build_entry_timer` 竞态。
- [`patches/6.6/kernel/999995-7dr7299-mtk_hnat-add-ownership-guards-and-flow-stats.patch`](./patches/6.6/kernel/999995-7dr7299-mtk_hnat-add-ownership-guards-and-flow-stats.patch)：TX `dmac` 归属守卫 + 组装/TX 轻量 `IPV4_HNAPT` CT 归属校验 + 只读 `/sys/kernel/debug/hnat/flow_stats`（13 项 `atomic64_t`）+ 安全 `hnat_warm_init` + 纯桥接流保持 `bfib1.ttl=0`（MTK `efde37b3`）。
- [`patches/6.6/kernel/999996-7dr7299-mtk_hnat-safe-entry-delete-cache-clr-and-cow.patch`](./patches/6.6/kernel/999996-7dr7299-mtk_hnat-safe-entry-delete-cache-clr-and-cow.patch)：回移 `__hnat_cache_clr()`（`cah_lock` + `PPE_CAH_DBG`）、`__entry_delete()`、`hnat_flow_entry_delete_by_mac()`、保留 `hnat_get_wdma_*`、修 `foe_clear_entry()` 与 Keepalive `skb_cow_head()`（MTK `1f00a035`）。
- [`patches/6.6/kernel/999997-7dr7299-mtk_eth_soc-fix-fq-ring-tail-and-tx-desc-order.patch`](./patches/6.6/kernel/999997-7dr7299-mtk_eth_soc-fix-fq-ring-tail-and-tx-desc-order.patch)：修复 `mtk_init_fq_dma()` `cnt - 1` 末项越界（不再覆写 `tx_ring[0]`）+ `mtk_tx_set_dma_desc_v2()` 先写 `txd4..txd8` 再 `dma_wmb()` + `WRITE_ONCE(desc->txd3, txd3)`。

</details>

## 预装与精简清单（共 373 包）

| 类别 | 包含内容 |
| :--- | :--- |
| **网络与代理** | **Nikki `v1.26.2`** + **Mihomo Meta `v1.19.32`**（固化 `kmod-dummy` / `kmod-tun` / `nft-tproxy` / `dnsmasq-full` / `yq`）、TurboACC（MTK HNAT / WED / WARP） |
| **管理界面与工具** | **Vantage `v1.3.3`** 主题与实时仪表盘、LuCI 文件管理器、中文语言包、`ttyd`（TurboACC 依赖链，**请勿卸载**）、`nlbwmon`、`miniupnpd-nftables`（默认可停用）、`avahi-dbus-daemon`、`tcpdump` / `jq` / `htop` / `openssh-sftp-server` |
| **USB 存储** | USB 3.0 + UAS + `ext4` / `exFAT` / `NTFS3` / `vfat` / `btrfs` 支持 |
| **主动精简移除** | iStore 及专用源/依赖（`luci-app-store`、`taskd` 等）、OpenClash / Ruby、Tailscale、Samba4 / `wsdd2`、eQoS、Docker、PassWall、DiskMan、ZeroTier 等 |

## 构建与刷机指南

<details>
<summary><strong>GitHub Actions 云端构建说明</strong></summary>

1. 进入仓库 **Actions** 页面，选择 **Build TL-7DR7299 closed-source Wi-Fi firmware**，点击 **Run workflow**。
2. `artifact_only` 默认为 `true`（仅上传 Actions Artifact，不直接覆盖发布 GitHub Release）；确认需要发版时再取消勾选。
3. CI 阶段已内置完整防回归门禁：
   - 核对 `.config` 无 iStore 与禁用包残留；
   - 限定 `*.c` / `*.h` 校验源码中已彻底移除 `UDF_HNAT_PRE_FILLED` / `is_hnat_pre_filled`；
   - 校验全部 7 份内核封箱补丁关键符号（`flow_stats`、`hnat_flow_entry_delete_by_mac`、`hnat_cache_clr`、`__entry_delete`、`synchronize_net` 等）已编入 `mtkhnat.ko`。

</details>

<details>
<summary><strong>刷机与保留配置核验清单</strong></summary>

- **仅刷 sysupgrade 镜像**：日常升级只选择 `immortalwrt-mediatek-filogic_a73-tplink_tl-7dr7299-v1-squashfs-sysupgrade.itb`，切勿误刷 `preloader.bin`、`bl31-uboot.fip` 或其他机型固件。
- **刷前核验哈希**：下载后对照对应 Release 附带的 `SHA256SUMS` 校验镜像完整性。
- **保留配置提示**：若自定义过 `/etc/nikki/ucode/hijack.ut`、`/etc/nikki/ucode/mixin.uc`、`/etc/opkg/distfeeds.conf` 或 `/etc/hotplug.d/iface/` 脚本，请提前登记至 `/etc/sysupgrade.conf` 并通过 `sysupgrade -l` 复核。

</details>

> [!WARNING]
> - 本固件使用自定义内核 `vermagic`，**切勿从第三方软件源安装 `kmod-*` 内核模块**。
> - **请勿卸载 `ttyd`**，其与 `luci-app-turboacc-mtk` 存在依赖关联。
> - 刷写第三方固件存在变砖风险，操作前请务必备份配置与关键分区，并确认设备具备可用的 TL-7DR7299 U-Boot 救砖环境。

## 致谢与参考

- 源码底座：[padavanonly/immortalwrt-mt798x-6.6](https://github.com/padavanonly/immortalwrt-mt798x-6.6) · [huladabang/openwrt-7dr7299](https://github.com/huladabang/openwrt-7dr7299)
- 驱动修复参考：[mediatek/mtk-openwrt-feeds](https://github.com/mediatek/mtk-openwrt-feeds) · [padavanonly/immortalwrt-mt798x-6.6#446](https://github.com/padavanonly/immortalwrt-mt798x-6.6/pull/446)（`sKyissKy`）
- 集成组件：[nikkinikki-org/OpenWrt-nikki](https://github.com/nikkinikki-org/OpenWrt-nikki) · [anothaDev/luci-theme-vantage](https://github.com/anothaDev/luci-theme-vantage)
