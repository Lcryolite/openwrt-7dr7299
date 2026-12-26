#!/usr/bin/env python3
"""Estimate RTL8372N service VID conflicts and C2S demand on TL-7DR7299 v1."""

import argparse
import json
import sys
from pathlib import Path


PORTS = ("lan3", "lan4", "lan5", "lan6", "sfp")
# rtl8372n_set_tag_8021q() reserves both rows even for idle ports.
TX = range(3076, 3081)
RX = range(3082, 3087)
SERVICE = set(TX) | set(RX)
CAPACITY = 128


def memberships(rows):
    if not isinstance(rows, list):
        raise ValueError("expected an array from bridge -j vlan show")
    members = {port: set() for port in PORTS}
    used, high_tagged = set(), set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not isinstance(row.get("vlans"), list):
            raise ValueError(f"row {i} needs a vlans array")
        name = row.get("ifname")
        if not isinstance(name, str) or not name:
            raise ValueError(f"row {i} needs an interface name")
        for entry in row["vlans"]:
            if not isinstance(entry, dict):
                raise ValueError(f"row {i} needs VLAN objects")
            first = entry.get("vlan")
            last = entry.get("vlanEnd", first)
            if type(first) is not int or type(last) is not int or not 1 <= first <= last <= 4094:
                raise ValueError(f"row {i} needs integers 1 <= vlan <= vlanEnd <= 4094")
            vids = range(first, last + 1)
            used.update(vids)
            flags = entry.get("flags", [])
            if not isinstance(flags, list) or not all(isinstance(flag, str) for flag in flags):
                raise ValueError(f"row {i} needs a list of VLAN flags")
            if name in members:
                members[name].update(vids)
                if "Egress Untagged" not in flags and last >= 3072:
                    high_tagged.add(name)
    return members, used, high_tagged


def plan(members, used, high_tagged):
    demand = sum(map(len, members.values()))
    conflicts = sorted(SERVICE & set().union(*members.values()))
    print("Assuming one filtered 802.1Q bridge with MXL. Verify hardware offload separately.")
    print(f"Service VIDs: TX {TX[0]}-{TX[-1]}, switched RX {RX[0]}-{RX[-1]}")
    print(f"C2S: {demand}/{CAPACITY}", " ".join(f"{p}={len(v)}" for p, v in members.items()))
    print("Conflicts:", ", ".join(map(str, conflicts)) or "none")
    if high_tagged:
        print("Tagged WAN downloads stay in software for VID 3072-4094 on",
              ", ".join(sorted(high_tagged)))
    if not demand:
        print("No RTL user port VLAN memberships found.")
    if demand > CAPACITY:
        print(f"Over capacity by {demand - CAPACITY} port/VID pairs. Renumbering cannot reduce demand.")
    if conflicts:
        # Keep default VID 1 free. A shared VLAN needs just one replacement.
        free = (vid for vid in range(2, 4095) if vid not in used and vid not in SERVICE)
        for vid in conflicts:
            ports = ", ".join(p for p in PORTS if vid in members[p])
            replacement = next(free, "no free VID in 2-4094")
            note = " (no tagged WAN offload)" if isinstance(replacement, int) and replacement >= 3072 else ""
            print(f"Candidate: {vid} -> {replacement} ({ports}){note}")
        print("Candidates use only this snapshot. Check all VLAN peers before changing IDs.")
    return 0 if 0 < demand <= CAPACITY and not conflicts else 1


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Exit 0 within VID and C2S limits, 1 for conflicts, excess or zero demand, "
               "2 for invalid input. Replacement candidates exclude default VID 1.")
    parser.add_argument("snapshot", nargs="?", default="-",
                        help="full bridge -j vlan show JSON file (default: stdin)")
    path = parser.parse_args().snapshot
    try:
        data = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
        members, used, high_tagged = memberships(json.loads(data))
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        parser.error("cannot read complete bridge VLAN JSON")
    except ValueError as error:
        parser.error(str(error))
    return plan(members, used, high_tagged)


if __name__ == "__main__":
    sys.exit(main())
