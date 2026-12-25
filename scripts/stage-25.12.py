#!/usr/bin/env python3
"""Stage a TL-7DR7299 v1 source overlay without changing the input checkout."""

import argparse
import hashlib
from pathlib import Path
import subprocess

BASE = "c98177b34b330217b1a32b2cb693e44e93dd0a35"
LEDE = "coolsnowwolf/lede"
BOARD = f"{LEDE}/1d585dc90248b09ff61358e504edf2a302d3493a"
SWITCH = f"{LEDE}/d72da634462e60f63b7391e3bea867bfdae6f4a8"
PCS = "FROZENJJ/openwrt-7dr7299/fab5577a11fa8361bef3963d840d9184f63fcbf1"
SOC = "target/linux/mediatek"
DSA = "package/kernel/rtl837x-dsa"
PHY = "package/kernel/rtl8261d/Makefile"
FILES = f"{SOC}/filogic/base-files"

# Board integration follows FROZENJJ and hxchtiewei's prepare-6.12.sh.
DEVICE = """define Device/tplink_tl-7dr7299-v1
  DEVICE_MODEL := TL-7DR7299
  DEVICE_VARIANT := v1
  DEVICE_DTS := mt7988a-tplink-tl-7dr7299-v1
  $(call Device/tplink_tl-7dr-common)
  DEVICE_DTS_LOADADDR := 0x47f00000
  KERNEL_LOADADDR := 0x48000000
  DEVICE_PACKAGES += kmod-dsa-rtl837x kmod-phy-rtl8261d kmod-sfp kmod-usb3 mt7988-wo-firmware
  ARTIFACTS :=
endef
TARGET_DEVICES += tplink_tl-7dr7299-v1

"""
NETWORK = """\ttplink,tl-7dr7299-v1)
\t\tucidef_set_interfaces_lan_wan "lan1 lan2 lan3 lan4 lan5 lan6 sfp" "eth1"
\t\t;;
"""


def download(source, path, digest):
    url = f"https://raw.githubusercontent.com/{source}/{path}"
    data = subprocess.check_output(["curl", "-q", "-fsSL", "--retry", "2",
                                    "--max-time", "45", url])
    if hashlib.sha256(data).hexdigest() != digest:
        raise SystemExit(f"Unexpected SHA-256 for {url}")
    return data.decode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Git repository containing " + BASE)
    parser.add_argument("output", type=Path, help="New directory for review")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output directory")

    def insert(path, anchor, addition, count=1):
        data = subprocess.check_output(
            ["git", "-C", args.source, "show", f"{BASE}:{path}"]
        ).decode()
        if data.count(anchor) != count or "7dr7299" in data:
            raise SystemExit(f"Unexpected board definitions in {path}")
        return data.replace(anchor, addition + anchor)

    group = "\ttplink,tl-7dr7230-v1|\\\n"
    dts = f"{SOC}/dts/mt7988a-tplink-tl-7dr7299-v1.dts"
    reset = f"{SOC}/patches-6.12/738-net-phy-reset-before-reading-id-when-requested.patch"
    guard = f"{DSA}/patches/001-guard-optional-mxl862xx-tag-protocol.patch"
    image = f"{SOC}/image/filogic.mk"
    network = f"{FILES}/etc/board.d/02_network"
    upgrade = f"{FILES}/lib/upgrade/platform.sh"
    files = {
        image: insert(image, "define Device/tplink_tl-7dr7230-v1\n", DEVICE),
        network: insert(network, group, NETWORK),
        upgrade: insert(upgrade, group, "\ttplink,tl-7dr7299-v1|\\\n", 2),
        PHY: (Path(__file__).resolve().parents[1] / "immortalwrt" / PHY).read_text(),
        dts: download(BOARD, dts, "e4589a95b347b533d920242929f793dd61b0bdaaafca9f839dfc8014c9967565"),
        reset: download(BOARD, reset, "5ff8f619be1053fb198bc34e965d30fbeaaf5887f2449e870756fe044dc50f12"),
        f"{DSA}/Makefile": download(SWITCH, f"{DSA}/Makefile",
                                    "239ece23cfccd624f2de7ec8d1c15f406d5666a6f2f2177a9f0236e2e246605b"),
        guard: download(SWITCH, guard, "92f4af6846e5a5ca412d34cb62cd3d686c42815bd8b9afe807e98baf4ce9f96b"),
        f"{DSA}/patches/002-phylink-get-state.patch": download(
            PCS, "patches/6.12/rtl837x-phylink-get-state.patch",
            "e9cd7c3f1529e484b9c53c6acb915ad2aa3588bbe0422d5f4d0e3739d2b7699c"
        ).replace("\r\n", "\n"),
    }
    patches = Path(__file__).resolve().parents[1] / "patches/25.12"
    bmc = patches.parent / "6.6/mt_hwifi/070-mt_hwifi-skip-wed-hnat-hook-on-bmc-tx.patch"
    files["package/mtk/drivers/mt_wifi7/patches/028-skip-wed-on-bmc-tx.patch"] = bmc.read_text()
    for name in ("029-mt-hwifi-wed-fallback-and-rro.patch",
                 "030-mt-wifi7-per-command-keys-and-mlo.patch",
                 "031-mt-wifi7-fe-recovery-and-rx-hooks.patch",
                 "032-mt-hwifi-wed-irq-errors.patch",
                 "033-mt-hwifi-bound-rx-copy-and-napi.patch",
                 "034-mt-hwifi-unwind-pci-rro-and-wed-start.patch",
                 "035-mt-hwifi-serialize-tx-kicks-and-reuse-napi-skbs.patch",
                 "036-mt-hwifi-unwind-wdma-start-failures.patch",
                 "037-mt-hwifi-bound-mlo-aggregation-and-release-phys.patch",
                 "038-mt-hwifi-validate-bmac-rx-descriptor-lengths.patch",
                 "039-mt-wifi7-unwind-partial-radio-registration.patch",
                 "040-mt-hwifi-batch-irq-and-trim-rx-poll.patch",
                 "041-mt-wifi7-refresh-offload-on-restart.patch",
                 "042-mt-hwifi-quiesce-wed-irq-before-napi-teardown.patch",
                 "043-mt-wifi7-balance-station-lookup-rcu.patch",
                 "044-mt-hwifi-match-cut-through-tx-dma-mappings.patch",
                 "045-mt-hwifi-account-tx-only-napi-polls.patch",
                 "046-mt-wifi7-balance-mlo-idle-check.patch",
                 "047-mt-wifi7-fix-block-ack-session-allocation.patch",
                 "048-mt7992-serialize-fe-recovery-and-check-dma-restart.patch",
                 "049-mt-hwifi-unwind-failed-wed-recovery.patch",
                 "050-mt-hwifi-preserve-optional-rx-chain-rcpi.patch",
                 "051-mt-wifi7-fix-rssi-chain-averaging-and-ack-rcpi.patch",
                 "052-mt-wifi7-isolate-radio-rssi-polling-and-averages.patch",
                 "053-mt-wifi7-initialize-partial-management-rssi-samples.patch",
                 "054-mt-wifi7-scan-the-active-ht40-channel-pair.patch",
                 "055-mt-wifi7-rank-acs-by-measured-channel-occupancy.patch",
                 "056-mt-wifi7-fix-smart-carrier-sense-traffic-accounting.patch",
                 "057-mt-wifi7-fix-apcli-roaming-candidates-and-beacon-rssi.patch",
                 "058-mt-wifi7-ignore-missing-ap-rssi-samples.patch",
                 "059-mt-wifi7-keep-beacons-and-channel-ownership-through-acs.patch",
                 "060-mt-wifi7-prefer-measured-channels-and-cleaner-ht40-extension.patch",
                 "061-mt-wifi7-isolate-rejected-channel-scan-settings.patch"):
        files[f"package/mtk/drivers/mt_wifi7/patches/{name}"] = (patches / name).read_text()
    for name in ("010-warp-wed-instance-config.patch", "011-warp-bind-and-unwind-wed-client.patch",
                 "012-warp-wo-dma-and-irq-lifetime.patch", "013-warp-validate-wo-firmware-regions.patch",
                 "014-warp-unwind-wed-and-wdma-rings.patch", "015-warp-wo-command-lifetime.patch",
                 "016-warp-bound-buffer-pools-and-unwind-dma.patch",
                 "017-warp-propagate-wdma-start-errors.patch",
                 "018-warp-check-wo-rings-and-recover-wed-reset.patch",
                 "019-warp-keep-wo-registers-through-reset-and-check-acks.patch"):
        files[f"package/mtk/drivers/warp/patches/{name}"] = (patches / name).read_text()
    for name in ("003-sfp-poll-and-vlan-state.patch", "004-bridge-join-rollback.patch",
                 "005-mdio-and-vlan-errors.patch", "006-rollback-vlan-and-fix-switch-isolation.patch",
                 "007-rtl8372n-serdes-link-and-mdio.patch",
                 "008-rtl8372n-check-setup-and-nested-mdio.patch",
                 "009-rtl8372n-switch-egress-mode-and-restore-conduit.patch",
                 "010-rtl8372n-avoid-reporting-invalid-mib-samples.patch",
                 "011-rtl8372n-offload-bridge-learning-and-flooding.patch",
                 "012-rtl8372n-learn-foreign-bridge-hosts-on-cpu-port.patch"):
        files[f"{DSA}/patches/{name}"] = (patches / name).read_text()
    for name in ("999-zzz-5400-7992-factory.patch", "999-zzz-5401-dsa-special-tag.patch",
                 "999-zzz-5402-hnat-device-refs.patch", "999-zzz-5403-hnat-table-lifetime.patch",
                 "999-zzz-5404-hnat-dsa-and-wdma-paths.patch",
                 "999-zzz-5405-hnat-464xlat-slot-and-tag.patch",
                 "999-zzz-5406-serialize-fe-wlan-recovery.patch",
                 "999-zzz-5407-hnat-invalidate-stale-bridge-and-wdma-flows.patch",
                 "999-zzz-5408-bridge-check-port-on-queued-reinjection.patch",
                 "999-zzz-5409-hnat-check-pppoe-and-transport-offsets.patch",
                 "999-zzz-5410-hnat-fix-vlan-ownership-and-wdma-slot-reuse.patch",
                 "999-zzz-5411-hnat-balance-radio-and-device-references.patch",
                 "999-zzz-5412-hnat-validate-pdma-return-destinations.patch",
                 "999-zzz-5413-hnat-preserve-native-vlan-and-nat66-paths.patch",
                 "999-zzz-5414-hnat-skip-flooded-bridge-unicast.patch",
                 "999-zzz-5415-hnat-batch-fdb-invalidations.patch",
                 "999-zzz-5417-rtl8-4-steer-traffic-by-port-and-flow.patch"):
        files[f"{SOC}/patches-6.12/{name}"] = (patches / name).read_text()

    # extra-init takes a field mask. The source uses pad numbers for three LEDs.
    for pad in (6, 10, 18):
        old = f"<0x65D8 0x{pad:X} "
        if files[dts].count(old) != 1:
            raise SystemExit(f"Unexpected RTL8372N LED{pad} polarity setting")
        files[dts] = files[dts].replace(old, f"<0x65D8 0x{1 << pad:X} ")

    # The profile spans 0x15c000 bytes. The EEPROM NVMEM cell covers only 0x1e00.
    files[dts] = (files[dts]
                  .replace('partition@180000 {', 'factory: partition@180000 {')
                  .replace('label = "factory";', 'label = "Factory";')
                  .replace('mt7992@0,0 {', 'mt7992@0,0 {\n'
                           '\t\t\tcompatible = "mediatek,mt7992";\n'
                           '\t\t\tmediatek,mtd-eeprom = <&factory 0>;'))
    args.output.mkdir()
    for path, data in files.items():
        target = args.output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data)
    print(f"Staged {len(files)} files for {BASE} in {args.output}")


if __name__ == "__main__":
    main()
