#!/usr/bin/env python3
"""Check RTL forwarding verdicts using synthetic port counters."""

import os
import subprocess
import tempfile
from itertools import permutations
from pathlib import Path

checker = Path(__file__).resolve().parents[1] / "scripts/rtl-vlan-check.awk"
ports = ("lan3", "lan4", "lan5", "lan6", "sfp")
commands = [["awk"]]
if os.environ.get("ROOTFS"):
    root = Path(os.environ["ROOTFS"]).resolve()
    commands.append(["qemu-aarch64-static", "-L", root, root / "bin/busybox", "awk"])

with tempfile.TemporaryDirectory() as tmp:
    before, after = Path(tmp) / "before", Path(tmp) / "after"
    baseline = dict.fromkeys((*ports, "eth2"), "100 200")
    before.write_text("".join(f"{p} {row}\n" for p, row in baseline.items()))

    # The first four DSA counters describe CPU traffic. Only the named
    # hardware MIBs measure frames switched locally.
    sampler = checker.with_name("rtl-vlan-sample.sh").read_text()
    sampler = sampler.replace("/sys/class/net/eth2/statistics", ".")
    fixture = """
ethtool() {
  [ "$1" = -S ] || return 1
  echo '     rx_packets: 11'
  echo '     tx_packets: 22'
  echo '     ifInUcastPkts: 100'
  if [ "$2" = sfp ]; then
    case "$sample" in
      missing) return 0 ;;
      duplicate) echo '     ifInUcastPkts: 100' ;;
      overflow) echo '     ifOutUcastPkts: 18446744073709551615'; return 0 ;;
      error) return 1 ;;
    esac
  fi
  echo '     ifOutUcastPkts: 200'
}
"""
    (Path(tmp) / "rx_packets").write_text("100\n")
    (Path(tmp) / "tx_packets").write_text("200\n")
    for cmd in commands:
        for sample in ("valid", "missing", "duplicate", "overflow", "error"):
            result = subprocess.run([*cmd[:-1], "sh", "-c", f"sample={sample}\n" + fixture + sampler],
                                    cwd=tmp, text=True, capture_output=True)
            if sample == "valid":
                assert result.returncode == 0 and result.stdout == before.read_text(), result
            else:
                assert result.returncode == 2 and not result.stdout and "sfp" in result.stderr, result

    def check(status, verdict, src="lan3", dst="lan4", noise=0, **changes):
        rows = {**baseline, src: "1100 200", dst: "100 1200", **changes}
        after.write_text("".join(f"{p} {rows[p]}\n" for p in reversed(rows) if rows[p]))
        for cmd in commands:
            result = subprocess.run([*cmd, "-v", f"src={src}", "-v", f"dst={dst}",
                                     "-v", "packets=1000", "-v", f"noise={noise}",
                                     "-f", checker, before, after], text=True, capture_output=True)
            output = result.stderr if status == 2 else result.stdout
            assert result.returncode == status and output.strip().endswith(verdict), (rows, result)

    for src, dst in permutations(ports, 2):
        check(0, "PASS local forwarding counters", src, dst)

    check(1, "FAIL delivery or isolation", noise=2, sfp="100 201")
    check(1, "FAIL delivery or isolation", noise=2, lan3="1100 201")
    check(1, "FAIL delivery or isolation", noise=2, lan4="100 1201")
    check(2, "INCONCLUSIVE unexpected test load", noise=2, lan3="1101 200")
    check(2, "INCONCLUSIVE unexpected test load", noise=2, lan4="101 1200")
    check(0, "WARN eth2 traffic within allowance cannot rule out CPU leakage\n"
             "PASS local forwarding counters", noise=2, eth2="101 201")
    check(1, "FAIL CPU link traffic", noise=1, eth2="101 201")
    check(1, "FAIL CPU link traffic", eth2="1100 1200")
    check(1, "FAIL delivery or isolation", lan4="100 1199")
    check(1, "FAIL delivery or isolation", sfp="100 201")
    check(2, "INCONCLUSIVE unexpected test load", lan5="101 200")
    check(2, "INCONCLUSIVE missing port eth2 in snapshot 2", eth2=None)
    check(2, "INCONCLUSIVE invalid or duplicate counter row 3 in snapshot 2", lan6="100")
    check(2, "INCONCLUSIVE invalid or duplicate counter row 3 in snapshot 2",
          lan6="100 18446744073709551615")
    check(2, "INCONCLUSIVE invalid or duplicate counter row 4 in snapshot 2",
          lan6="100 200\nlan6 100 200")
    check(2, "INCONCLUSIVE counter reset or wrap on lan6", lan6="99 200")
    check(2, "INCONCLUSIVE counter reset or wrap on eth2", eth2="100 199")

print("PASS: RTL VLAN counters for 20 directed paths, CPU traffic, isolation and invalid samples")
