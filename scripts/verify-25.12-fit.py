"""Check the boot payloads and compare the board descriptions in both FITs."""

import gzip
import hashlib
import lzma
from pathlib import Path
import struct
import subprocess
import sys
import zlib

import libfdt


def verify_wo(path, offset, dtb):
    tree = libfdt.FdtRo(dtb)
    symbols = tree.path_offset("/__symbols__")

    def region(name, compatible):
        node = tree.path_offset(tree.getprop(symbols, name).as_str())
        if tree.getprop(node, "compatible").as_str() != "mediatek," + compatible:
            sys.exit(f"Unexpected WARP memory node {name}")
        if name.startswith(("wo_emi", "wo_data")):
            tree.getprop(node, "no-map")
        return struct.unpack(">QQ", tree.getprop(node, "reg"))

    shared = region("wo_data", "wocpu_data")
    for idx in range(3):
        emi = region(f"wo_emi{idx}", f"wocpu{idx}_emi")
        ilm = region(f"wo_ilm{idx}", f"wocpu{idx}_ilm")
        areas = dict((emi, ilm, shared))
        name = f"lib/firmware/7988_WOCPU{idx}_RAM_CODE_release.bin"
        fw = subprocess.check_output(["unsquashfs", "-cat", "-o", str(offset), path, name])
        # The v3 trailer contains 40 bytes per region and a 36-byte footer.
        count = fw[-34] if len(fw) >= 36 else 0
        remaining = len(fw) - 36 - 40 * count
        if not 1 <= count <= 3 or remaining < 0:
            sys.exit(f"Invalid WO trailer in {name}")
        for i in range(count):
            address, length = struct.unpack_from("<II", fw, -36 - 40 * (count - i) + 16)
            if not 0 < length <= min(remaining, areas.pop(address, 0)):
                sys.exit(f"Invalid WO region {address:#x} in {name}")
            remaining -= length
        if emi[0] in areas or ilm[0] in areas:
            sys.exit(f"Missing MT7988 EMI or ILM payload in {name}")


def check_build_path(name, data):
    if build_path in data:
        sys.exit(f"Build directory embedded in {name}")


def verify(path, recovery):
    raw = Path(path).read_bytes()
    fit = libfdt.FdtRo(raw)
    config = fit.getprop(fit.path_offset("/configurations"), "default").as_str()
    node = fit.path_offset("/configurations/" + config)
    images = {"kernel": "kernel-1", "fdt": "fdt-1"}
    if recovery:
        images["ramdisk"] = "initrd-1"
    else:
        images["loadables"] = "rootfs-1"

    for role, name in images.items():
        if fit.getprop(node, role).as_str() != name:
            sys.exit(f"{path}: unexpected {role} image")
        prefix = "/images/" + name
        image = fit.path_offset(prefix)
        if recovery:
            data = fit.getprop(image, "data")
        else:
            start = fit.totalsize() + fit.getprop(image, "data-offset").as_uint32()
            size = fit.getprop(image, "data-size").as_uint32()
            data = raw[start:start + size]
            if len(data) != size:
                sys.exit(f"{path}: truncated {name}")
        if not data:
            sys.exit(f"{path}: empty {name}")
        checks = {"crc32": zlib.crc32(data).to_bytes(4, "big"), "sha1": hashlib.sha1(data).digest()}
        for index in (1, 2):
            check = fit.path_offset(f"{prefix}/hash-{index}")
            algo = fit.getprop(check, "algo").as_str()
            if checks.pop(algo, None) != fit.getprop(check, "value"):
                sys.exit(f"{path}: invalid {name} {algo} checksum")
        if role == "kernel":
            kernel = lzma.decompress(data) if recovery else gzip.decompress(data)
            check_build_path(name, kernel)
            if b" (builder@buildhost) " not in kernel:
                sys.exit(f"{path}: unexpected kernel build identity")
        elif role == "ramdisk":
            check_build_path(name, lzma.decompress(data))
        elif role == "fdt":
            dtb = data
        elif role == "loadables":
            verify_wo(path, start, dtb)
            # Check diagnostics compiled from __FILE__ in the driver and C++ runtime.
            for pattern in ("lib/modules/*/mt_wifi.ko", "usr/lib/libstdc++.so.*.*.*"):
                binary = subprocess.check_output(["unsquashfs", "-cat", "-o", str(start), path, pattern])
                if not binary:
                    sys.exit(f"Missing {pattern}")
                check_build_path(pattern, binary)
    return dtb


build_path = str(Path(sys.argv[3]).resolve()).encode() + b"/"
if verify(sys.argv[1], False) != verify(sys.argv[2], True):
    sys.exit("Sysupgrade and recovery device trees differ")
