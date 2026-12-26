#!/usr/bin/env python3
"""Check offline MXL planning against synthetic bridge -j vlan show output."""

import json
import subprocess
import sys
from pathlib import Path

planner = Path(__file__).resolve().parents[1] / "scripts/mxl-vid-plan.py"


def check(rows, status, *expected):
    result = subprocess.run([sys.executable, planner], input=json.dumps(rows),
                            text=True, capture_output=True)
    assert result.returncode == status, result
    assert all(text in result.stdout for text in expected), result
    if status == 2:
        assert result.stderr and "Traceback" not in result.stderr and not result.stdout, result
    return result.stdout


def port(name, *vlans):
    return {"ifname": name, "vlans": vlans}


# The gap between service ranges and both adjacent VIDs remain usable.
access = {"vlan": 1, "flags": ["PVID", "Egress Untagged"]}
rows = [port(name, access) for name in ("lan4", "lan5", "lan6", "sfp")]
rows += [port("lan3", access, {"vlan": 3075}, {"vlan": 3081}, {"vlan": 3087}),
         port("lan2", {"vlan": 3076}), port("br-lan", {"vlan": 3082})]
check(rows, 0, "TX 3076-3080", "switched RX 3082-3086", "C2S: 8/128", "Conflicts: none")

check([port("sfp", {"vlan": 3072})], 0, "stay in software", "on sfp")
assert "stay in software" not in check([port("sfp", {**access, "vlan": 3072})], 0)
check([port("lan4", {"vlan": 100, "flags": "PVID"})], 2)

# Count unique port/VID pairs, but replace a shared VID only once.
rows = [port("lan3", {"vlan": 3082}, {"vlan": 3076}, {"vlan": 3076}),
        port("sfp", {"vlan": 3076}), port("br-lan", {"vlan": 2, "vlanEnd": 3075})]
report = check(rows, 1, "C2S: 3/128", "Conflicts: 3076, 3082",
               "Candidate: 3076 -> 3081", "Candidate: 3082 -> 3087")
assert report.count("Candidate:") == report.count("(no tagged WAN offload)") == 2, report

rows = [port(name, {"vlan": 1, "vlanEnd": 64}) for name in ("lan4", "lan5")]
check(rows, 0, "C2S: 128/128")
check(rows + [port("sfp", {"vlan": 4094})], 1, "C2S: 129/128")
check([port("br-lan", access)], 1, "C2S: 0/128")
check([port("lan3", {"vlan": 3086}), port("br-lan", {"vlan": 1, "vlanEnd": 4094})],
      1, "Conflicts: 3086", "no free VID")

for entry in ({}, {"vlan": 0}, {"vlan": 4095}, {"vlan": True}, {"vlan": "2"},
              {"vlan": 3, "vlanEnd": 2}, {"vlan": 1, "vlanEnd": 4095}):
    check([port("lan3", entry)], 2)
for rows in ({}, [{"ifname": "lan3"}], [{"vlans": [access]}]):
    check(rows, 2)

print("PASS: MXL service VID conflicts, replacement candidates, C2S capacity and invalid input")
