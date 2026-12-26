#!/usr/bin/env python3
"""Exercise the offline VLAN isolation checker with synthetic all_entry dumps."""

import subprocess
import sys
import tempfile
from pathlib import Path

checker = Path(__file__).resolve().parents[1] / "scripts/check-vlan-isolation.py"
stats = """GDMA1=PPE0
GDMA3=PPE2
hooks=1
fdb_notifier=1
PPE0: entry num=8192, BIND state num=2
PPE2: entry num=8192, BIND state num=2
"""
markers = """1 100 probe-a 11 11 0 0
2 200 probe-b 13 0 13 0
3 100 probe-c 11 11 0 0
3 200 probe-d 13 0 13 0
4 200 probe-e 13 0 13 0
5 100 probe-f 11 11 0 0
6 300 probe-g 17 0 0 0
"""
counts = [(10, 20), (21, 20), (21, 33), (32, 46), (32, 59), (43, 59), (43, 59)]


def samples(windows=counts, reverse=False, ipv6=False):
    ingress, ports = ("GDMA3", "lan1 lan2") if reverse else ("GDMA1", "lan3 lan5")
    if ipv6:
        flow = "6 2001:db8::1 5000 2001:db8::2 5001"
        key = ("IPV6_5T_ROUTE|prot=6|SIP=20010db8:00000000:00000000:00000001(sp=5000)"
               "->DIP=20010db8:00000000:00000000:00000002(dp=5001)")
        info = 0x22944f00 if reverse else 0x22904100
    else:
        flow = "17 192.0.2.1 5000 192.0.2.2 5001"
        key = ("IPV4_HNAPT|prot=17|SIP=192.0.2.1(sp=5000)->DIP=192.0.2.2(dp=5001)"
               "=>NSIP=192.0.2.1(sp=5000)->NDIP=192.0.2.2(dp=5001)")
        info = 0x60144f00 if reverse else 0x60104100
    files = {"flow": f"{ingress} {flow} {ports}\n", "markers": markers}
    for window, pair in enumerate(windows):
        rows = []
        for i, packets in enumerate(pair):
            if reverse:
                ppe, tag, action, vlan = 2, 0x400 << i, 0x8200, 0
            else:
                ppe, tag, action, vlan = 0, 0x81, 0x9e00, 3076 + 2 * i
            rows.append(
                f"bytes={packets * 100}|packets={packets}|addr=0xabcdef|ppe={ppe}|index={60+i}|"
                f"state=BIND|type={key}|"
                "smac=02:00:00:00:00:01->dmac=02:00:00:00:00:02|"
                f"sp_tag=0x{tag:04x}|info1={info + window:#x}|info2={action:#x}|vlan1={vlan}|vlan2=0|dscp=0\n")
        # The dump order and low timestamp byte can change between snapshots.
        files[f"{window}.entries"] = "".join(reversed(rows) if window % 2 else rows)
        files[f"{window}.stats"] = stats
    return files


def check(files, status, verdict):
    with tempfile.TemporaryDirectory() as tmp:
        for name, data in files.items():
            (Path(tmp) / name).write_text(data)
        result = subprocess.run([sys.executable, checker, tmp], text=True, capture_output=True)
        output = result.stdout + result.stderr
        assert result.returncode == status and output.startswith(verdict), result
        for private in ("192.0.2.", "2001:db8", "20010db8", "02:00:", "probe-", "0xabcdef"):
            assert private not in output, result


good = samples()
check(good, 0, "CANDIDATE")
check(samples(reverse=True), 0, "CANDIDATE")
check(samples(ipv6=True), 0, "CANDIDATE")
check(samples([(10, 20)] * 7), 2, "INCONCLUSIVE")
shared = [(a + b - 20,) for a, b in counts]
check(samples(shared), 1, "FAIL")
check(samples([(*row, 20) for row in shared]), 1, "FAIL")
check({**good, "markers": markers.replace("11 11 0 0", "11 11 1 0", 1)}, 1, "FAIL")
check({**good, "markers": markers.replace("17 0 0 0", "17 0 0 1")}, 1, "FAIL")
check({**good, "markers": markers.replace("probe-f", "probe-a")}, 2, "INCONCLUSIVE")
check({**good, "markers": markers.split("6 300")[0]}, 2, "INCONCLUSIVE")

start = good["0.entries"]
check({**good, "0.entries": start + start}, 2, "INCONCLUSIVE")
check({k: v.replace("index=60", "index=8192") for k, v in good.items()}, 2, "INCONCLUSIVE")
for old, new in [
    ("index=60", "index=62"), ("ppe=0", "ppe=2"), ("0x60104100", "0x60104f00"),
    ("sp=5000", "sp=5002"), ("info2=0x9e00", "info2=0x1e00"),
    ("packets=10|", ""), ("packets=10", "packets=99"), ("bytes=1000", "bytes=9999"),
    ("bytes=1000", "bytes=2099"),
]:
    check({**good, "0.entries": start.replace(old, new, 1)}, 2, "INCONCLUSIVE")

pdma = good.copy()
for window in range(7):
    pdma[f"{window}.stats"] = stats.replace("=PPE0", "=PDMA").replace("=PPE2", "=PDMA")
    pdma[f"{window}.entries"] = ""
check(pdma, 2, "PDMA")

print("PASS: VLAN isolation candidates, shared slots, marker leaks, PDMA and incomplete evidence")
