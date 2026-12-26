#!/usr/bin/env python3
"""Exercise the fstools USB filter and board defaults without mounting devices."""

import shlex
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
patch = root / "package/system/fstools/patches/110-block-add-opt-in-usb-ext4-automount.patch"
defaults = root / "target/linux/mediatek/filogic/base-files/etc/uci-defaults/09-7dr7299-fstab"

added = "\n".join(line[1:] for line in patch.read_text().splitlines() if line.startswith("+"))
start = added.index("static bool is_usb_ext4(")
target = added.index("static bool usb_ext4_target_available(", start)
functions = added[start:added.index("\n}", target) + 2]
test = """
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <fnmatch.h>
#include <glob.h>
#include <limits.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

enum { TYPE_MOUNT, TYPE_SWAP };
static struct mount { int type; const char *target; } mounts = { TYPE_MOUNT, "mnt/sda1/" };
#define vlist_for_each_element(tree, m, node) for ((m) = (tree); (m); (m) = NULL)
""" + functions.replace('"/sys/class/block/', '"sys/class/block/') + """
int main(void)
{
    assert(is_usb_ext4("sda", "ext4"));
    assert(!is_usb_ext4("sda", "ext3"));
    assert(!is_usb_ext4("sda", "vfat"));
    assert(!is_usb_ext4("sdb", "ext4")); /* Stale signature on a partitioned disk. */
    assert(is_usb_ext4("sdb1", "ext4"));
    assert(!is_usb_ext4("sdb1", "swap"));
    assert(!is_usb_ext4("sdc", "ext4")); /* SATA */
    assert(!is_usb_ext4("mmcblk0", "ext4"));
    assert(!is_usb_ext4("sdz", "ext4")); /* Removed device */

    assert(!mkdir("mnt", 0755));
    assert(!mkdir("mnt/sda1", 0755));
    assert(!mkdir("mnt/sdb1", 0755));
    assert(!usb_ext4_target_available("mnt/sda1")); /* Configured disk absent. */
    assert(usb_ext4_target_available("mnt/sdb1"));
    mounts.target = "mnt/sda1";
    assert(!usb_ext4_target_available("mnt/sda1"));
    assert(!mkdir("mnt/sda10", 0755));
    assert(usb_ext4_target_available("mnt/sda10"));
    assert(!symlink("sda1", "mnt/alias"));
    mounts.target = "mnt/alias";
    assert(!usb_ext4_target_available("mnt/sda1"));
    mounts.target = NULL;
    assert(usb_ext4_target_available("mnt/sda1"));
    assert(!usb_ext4_target_available("mnt/alias"));
    assert(!usb_ext4_target_available("/proc")); /* Already mounted. */
}
"""

script = defaults.read_text().replace(". /lib/functions.sh", 'board_name() { echo "$board"; }')
script = script.replace("/sbin/block", "./block").replace("/etc/config/fstab", "./fstab")

with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    devices = work / "sys/devices/platform"
    links = work / "sys/class/block"
    links.mkdir(parents=True)
    disk = devices / "xhci/usb2/2-1/2-1.3/2-1.3:1.0/host1/block/sdb"
    for path in (devices / "xhci/usb1/1-2/1-2:1.0/host0/block/sda", disk, disk / "sdb1",
                 devices / "ata1/host2/block/sdc", devices / "xhci/usb1/1-3/block/mmcblk0"):
        path.mkdir(parents=True)
        (links / path.name).symlink_to(path)
    (disk / "sdb1/partition").write_text("1\n")

    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-x", "c", "-", "-o", "filter"],
                   input=test, text=True, cwd=work, check=True)
    subprocess.run(["./filter"], cwd=work, check=True)

    def initialize(board="tplink,tl-7dr7299-v1"):
        subprocess.run(["sh", "-c", script], env={"board": board}, cwd=work, check=True)

    fstab = work / "fstab"
    initialize()
    assert not fstab.exists()  # No block-mount installed.
    block = work / "block"
    block.touch(mode=0o700)
    initialize("mediatek,mt7988a")
    assert not fstab.exists()
    initialize()
    rows = [shlex.split(line) for line in fstab.read_text().splitlines() if line.strip()]
    assert rows[0] == ["config", "global"]
    options = {name: value for key, name, value in rows[1:] if key == "option"}
    assert options["anon_usb_ext4"] == options["auto_mount"] == "1"
    assert options["anon_mount"] == options["anon_swap"] == "0"
    for saved in ("", "config global\n\toption anon_usb_ext4 '0'\nconfig mount 'data'\n"):
        fstab.write_text(saved)
        initialize()
        assert fstab.read_text() == saved

print("PASS: USB ext4 selection, partitioned disks, mount targets and board-specific fstab initialization")
