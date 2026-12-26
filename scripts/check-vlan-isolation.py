#!/usr/bin/env python3
"""Check one direction of same-tuple VLAN isolation using host-side captures.

DIR/flow: GDMA1 17 192.0.2.1 5000 192.0.2.2 5001 lan3 lan5
DIR/markers: window vid unique_marker tx rx100 rx200 other
Take 0.stats and 0.entries after warmup, then 1..6 after each window:
100, 200, both, 200, 100, rejected 300. Record both markers in window 3.
Counts refer to the specified tuple. Include the SFP observer in other.
"""

import ipaddress
import re
import sys
from pathlib import Path


WINDOWS = ((100,), (200,), (100, 200), (200,), (100,), (300,))


class Inconclusive(Exception):
    pass


class Failure(Exception):
    pass


def number(value):
    if not re.fullmatch(r"0|[1-9][0-9]{0,19}", value) or int(value) >= 1 << 64:
        raise Inconclusive("invalid unsigned counter or identifier")
    return int(value)


def markers(path):
    loads = {(window, vid): 0 for window, vids in enumerate(WINDOWS, 1) for vid in vids}
    seen = set()
    incomplete = False
    for row in path.read_text(encoding="ascii").splitlines():
        window, vid, marker, tx, a, b, other = row.split()
        key = number(window), number(vid)
        tx, a, b, other = map(number, (tx, a, b, other))
        if key not in loads or loads[key] or marker in seen or not tx:
            raise Inconclusive("unexpected or duplicate marker record")
        if other or (vid != "100" and a) or (vid != "200" and b):
            raise Failure("marker leakage in window " + window)
        if vid != "300" and a + b != tx:
            incomplete = True
        seen.add(marker)
        loads[key] = tx
    if incomplete or not all(loads.values()):
        raise Inconclusive("missing or incomplete marker observations")
    return loads


def address(ip):
    # The vendor dump prints IPv6 as four zero-padded 32-bit words.
    if ip.version == 4:
        return str(ip)
    return ":".join(ip.packed[i:i+4].hex() for i in range(0, 16, 4))


class Flow:
    def __init__(self, path):
        gdma, proto, src, sp, dst, dp, a, b = path.read_text(encoding="ascii").split()
        src, dst = ipaddress.ip_address(src), ipaddress.ip_address(dst)
        if (src.version != dst.version or proto not in ("6", "17") or
                any(ip.is_multicast or ip.is_unspecified or (ip.version == 4 and ip.is_reserved)
                    for ip in (src, dst)) or
                not all(0 < number(p) <= 65535 for p in (sp, dp))):
            raise Inconclusive("invalid test tuple")
        self.gdma, self.proto = gdma, proto
        self.original = f"{address(src)}(sp={sp})->DIP={address(dst)}(dp={dp})"
        self.tuple = self.original
        self.family = "IPV6_5T_ROUTE"
        if src.version == 4:
            self.family = "IPV4_HNAPT"
            self.tuple += "=>NSIP=" + self.original.replace("->DIP=", "->NDIP=")

        # Directed egress actions from hnat-25.12.awk. The fixture and
        # receiver observations supply the customer VID, never the tag alone.
        if gdma == "GDMA1" and a in ("lan3", "lan4") and b == "lan5":
            self.ppe, source, self.dest = "0", 1, 15
            self.actions = {("0x0081", "3076" if a == "lan3" else "3077"): 100,
                            ("0x0081", "3078"): 200}
        elif gdma == "GDMA3" and (a, b) == ("lan1", "lan2"):
            self.ppe, source, self.dest = "2", 15, 1
            self.actions = {("0x0400", "0"): 100, ("0x0800", "0"): 200}
        else:
            raise Inconclusive("invalid ingress or receiver pair")

        # NETSYS_V3 bind_info_blk: dynamic BIND, protocol, type, vpm,
        # one tag and source GMAC. Bridging preserves TTL, without PPPoE.
        self.info = (2 << 28 | (proto == "17") << 30 | (5 if src.version == 6 else 0) << 23 |
                     (gdma == "GDMA3") << 18 | 1 << 14 | source << 8)

    def binding(self, fields):
        info, action = fields["info1"], fields["info2"]
        if not all(re.fullmatch("0x[0-9a-f]{1,8}", v) for v in (info, action)):
            raise Inconclusive("invalid binding words")
        info, action = int(info, 16), int(action, 16)
        # Timestamp, keepalive, sampling and cacheable flags are not selectors.
        ignored = 0xff | 1 << 13 | 1 << 19 | 1 << 20
        vid = self.actions.get((fields["sp_tag"], fields["vlan1"]))
        macs = fields["smac"].split("->dmac=")
        if (fields["ppe"] != self.ppe or fields["type"] != self.family or
                fields["SIP"] != self.tuple or info & ~ignored != self.info or
                (action >> 9) & 15 != self.dest or action & (1 << 13 | 1 << 19) or
                not action & (1 << 15) or fields["dscp"] != str(action >> 24) or
                not vid or fields["vlan2"] != "0" or len(macs) != 2 or
                any(not re.fullmatch("[0-9a-f][02468ace](:[0-9a-f]{2}){5}", mac)
                    or mac == "00:00:00:00:00:00" for mac in macs)):
            raise Inconclusive("unexpected bridge key, action or accounting mode")
        packets, octets = number(fields.pop("packets")), number(fields.pop("bytes"))
        # Preserve the complete action and key when comparing snapshots.
        fields.pop("addr")
        fields.pop("ka_dsa_port", None)
        fields["info1"] = info >> 8
        return vid, fields, packets, octets


def snapshot(path, flow, capacity):
    slots, seen = {}, set()
    with path.open(encoding="ascii") as entries:
        for line in entries:
            # Unknown entry types use a space before state in all_entry.
            parts = line.rstrip("\n").replace(" state=", "|state=").split("|")
            fields = dict(part.split("=", 1) for part in parts)
            slot = fields["ppe"], number(fields["index"])
            if len(fields) != len(parts) or slot in seen or slot[0] not in ("0", "1", "2"):
                raise Inconclusive("invalid or duplicate slot or field")
            seen.add(slot)
            if (fields["state"] == "BIND" and fields.get("prot") == flow.proto and
                    fields.get("SIP", "").partition("=>")[0] == flow.original):
                if slot[1] >= capacity or slot[1] == 0x7fff:
                    raise Inconclusive("invalid slot")
                slots[slot] = flow.binding(fields)
    return slots


def target(path, flow):
    size = f"PPE{flow.ppe}: entry num"
    stats = {}
    for line in path.read_text(encoding="ascii").splitlines():
        key, _, value = line.partition("=")
        if key in (flow.gdma, "hooks", "fdb_notifier", size):
            if key in stats:
                raise Inconclusive("duplicate forwarding status")
            stats[key] = value
    dest = stats[flow.gdma]
    if dest != "PDMA" and (dest != "PPE" + flow.ppe or stats["hooks"] != "1" or stats["fdb_notifier"] != "1"):
        raise Inconclusive("unexpected forwarding target or inactive hooks")
    # The driver can halve the table on allocation failure.
    capacity = number(stats[size].partition(",")[0])
    if capacity not in (1024, 2048, 4096, 8192, 16384, 32768):
        raise Inconclusive("invalid PPE table size")
    return dest, capacity


def check(root):
    flow = Flow(root / "flow")
    loads = markers(root / "markers")
    samples = range(len(WINDOWS) + 1)
    targets = {target(root / f"{i}.stats", flow) for i in samples}
    if len(targets) != 1:
        raise Inconclusive("forwarding target or table size changed")
    dest, capacity = targets.pop()
    rows = [snapshot(root / f"{i}.entries", flow, capacity) for i in samples]
    if dest == "PDMA":
        if any(rows):
            raise Inconclusive("PDMA with matching BIND")
        print("PDMA", flow.gdma, "at every sample, no matching BIND", file=sys.stderr)
        return 2
    if any(row.keys() != rows[0].keys() for row in rows):
        raise Inconclusive("unstable slots")
    vids = [entry[0] for entry in rows[0].values()]
    if len(vids) != len(set(vids)):
        raise Inconclusive("ambiguous egress slots")
    complete = len(vids) == 2
    for window, (before, after) in enumerate(zip(rows, rows[1:]), 1):
        for slot, (vid, identity, packets, octets) in before.items():
            _, current, p, b = after[slot]
            count, volume = p - packets, b - octets
            if current != identity or count < 0 or volume < count or (not count and volume):
                raise Inconclusive("binding changed or invalid counters in window " + str(window))
            expected = loads.get((window, vid), 0)
            if not expected and count:
                raise Failure("unexpected slot activity or reuse in window " + str(window))
            if count != expected:
                complete = False
    if not complete:
        raise Inconclusive("need two independent slot deltas matching the sent counts")
    print("CANDIDATE", flow.gdma, "PPE" + flow.ppe, "two isolated hits, VID key unproven")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print("Usage: python3 scripts/check-vlan-isolation.py DIR\n\n" + __doc__)
        sys.exit(0 if len(sys.argv) == 2 else 2)
    try:
        sys.exit(check(Path(sys.argv[1])))
    except Failure as error:
        print("FAIL", error)
        sys.exit(1)
    except Inconclusive as error:
        print("INCONCLUSIVE", error, file=sys.stderr)
    except (OSError, ValueError, KeyError):
        # Paths and raw evidence can contain private identifiers.
        print("INCONCLUSIVE missing or malformed evidence", file=sys.stderr)
    sys.exit(2)
