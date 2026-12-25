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
    warp = "010-warp-wed-instance-config.patch"
    files[f"package/mtk/drivers/warp/patches/{warp}"] = (patches / warp).read_text()
    for name in ("003-sfp-poll-and-vlan-state.patch", "004-bridge-join-rollback.patch",
                 "005-mdio-and-vlan-errors.patch"):
        files[f"{DSA}/patches/{name}"] = (patches / name).read_text()
    for name in ("999-zzz-5400-7992-factory.patch", "999-zzz-5401-dsa-special-tag.patch",
                 "999-zzz-5402-hnat-device-refs.patch"):
        files[f"{SOC}/patches-6.12/{name}"] = (patches / name).read_text()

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
