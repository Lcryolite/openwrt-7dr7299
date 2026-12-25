"""Check the boot payloads and compare the board descriptions in both FITs."""

import hashlib
from pathlib import Path
import sys
import zlib

import libfdt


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
        if role == "fdt":
            dtb = data
    return dtb


if verify(sys.argv[1], False) != verify(sys.argv[2], True):
    sys.exit("Sysupgrade and recovery device trees differ")
