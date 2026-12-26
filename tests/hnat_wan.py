#!/usr/bin/env python3
"""Exercise the WAN views with synthetic MT7988 all_entry snapshots."""

import os
import subprocess
import tempfile
from pathlib import Path

decoder = Path(__file__).resolve().parents[1] / "scripts/hnat-25.12.awk"
commands = [["awk"]]
if os.environ.get("ROOTFS"):
    root = Path(os.environ["ROOTFS"]).resolve()
    commands.append(["qemu-aarch64-static", "-L", root, root / "bin/busybox", "awk"])


def flow(port=4, slot=123, ipv6=False, proto=6):
    ppe, src = (0, 1) if port < 4 else (2, 15)
    name = "sfp" if port == 8 else f"lan{port-1}"
    tag, vid = (1 << (port + 8), 0) if port < 4 else (0x0081, 3072 + port)
    flags = 0x20500000 | (5 << 23 if ipv6 else 0) | (1 << 30 if proto == 17 else 0)
    family = "IPV6_5T_ROUTE" if ipv6 else "IPV4_HNAPT"
    if ipv6:
        a, b = (f"20010db8:00000000:00000000:{i:08x}" for i in (1, 2))
        upload = f"{a}(sp={slot})->DIP={b}(dp=443)"
        reply = f"{b}(sp=443)->DIP={a}(dp={slot})"
    else:
        upload = (f"192.0.2.1(sp={slot})->DIP=192.0.2.2(dp=443)"
                  f"=>NSIP=198.51.100.1(sp={slot+1000})->NDIP=198.51.100.2(dp=8443)")
        reply = (f"198.51.100.2(sp=8443)->DIP=198.51.100.1(dp={slot+1000})"
                 f"=>NSIP=192.0.2.2(sp=443)->NDIP=192.0.2.1(dp={slot})")

    # Different L2 neighbors and the same slot number on distinct PPEs.
    def row(table, tuple_, mac, sp_tag, info, dst, vlan):
        return (f"addr=0x0|ppe={table}|index={slot}|state=BIND|type={family}|prot={proto}|SIP={tuple_}|"
                f"smac=02:00:00:00:00:0{mac}->dmac=02:00:00:00:00:0{mac+1}|sp_tag=0x{sp_tag:04x}|"
                f"info1={flags | info:#x}|info2={dst << 9:#x}|vlan1={vlan}|vlan2=0|dscp=0")

    up = f"bytes=501|packets=5|ka_dsa_port={port}|" + row(ppe, upload, 1, 0x86dd if ipv6 else 0x0800,
                                                         src << 8, 2, 0)
    down = "bytes=703|packets=7|" + row(1, reply, 3, tag, 0x44200 if port < 4 else 0x4200, src, vid)
    return up, down, f"{name} {family} {proto} consistent {ppe} {slot} 1 {slot} 10 1000 20 2000"


def advance(row):
    return (row.replace("bytes=501|", "bytes=1501|").replace("packets=5|", "packets=15|")
            .replace("bytes=703|", "bytes=2703|").replace("packets=7|", "packets=27|")
            .replace("00|info2=", "17|info2="))


with tempfile.TemporaryDirectory() as tmp:
    before, after = Path(tmp) / "before", Path(tmp) / "after"
    for cmd in commands:
        def decode(rows, later=None, mode="wan"):
            before.write_text("".join(row + "\n" for row in rows))
            after.write_text("".join(advance(row) + "\n" for row in reversed(rows if later is None else later)))
            output = subprocess.check_output([*cmd, "-v", f"{mode}=1", "-f", decoder, before, after], text=True)
            header, *body = output.splitlines()
            if mode == "wan":
                assert header == ("down_port type prot up_sample up_ppe up_slot down_ppe down_slot "
                                  "up_packets up_bytes down_packets down_bytes")
            return sorted(body)

        entries, expected = [], []
        for p in range(2, 9):
            for v6 in (False, True):
                for protocol in (6, 17):
                    up, down, result = flow(p, 100 + len(expected), v6, protocol)
                    entries.extend((up, down))
                    expected.append(result)
        assert decode(entries) == sorted(expected)
        args = [*cmd, "-v", "wan=1"]
        assert subprocess.run([*args, "-f", decoder, before], capture_output=True).returncode == 2
        for mode in ("downloads", "ports", "pairs", "cross"):
            assert subprocess.run([*args, "-v", f"{mode}=1", "-f", decoder, before, after],
                                  capture_output=True).returncode == 2

        up, down, result = flow()
        unknown = [result.replace("consistent", "inconclusive")]
        for hint in ("", "ka_dsa_port=5|", "ka_dsa_port=2|"):
            changed = up.replace("ka_dsa_port=4|", hint)
            assert decode([changed, down]) == unknown
            assert decode([changed, down], [up, down]) == unknown
        for field in ("sp=8443", "dp=1123", "sp=443", "dp=123"):
            assert not decode([up, down.replace(field, field[:-1] + "9")])
        assert not decode([up, flow(2)[1]])  # Reversed tuples on the wrong conduit.
        assert not decode([up, flow(slot=124)[1]])
        assert not decode([up, flow(proto=17)[1]])
        assert not decode([up, down, up.replace("index=123", "index=124")])
        assert not decode([up, down], [up, down, down.replace("index=123", "index=124")])
        for old, new in (("ppe=2", "ppe=0"), ("0x0800", "0x0081"), ("vlan1=0", "vlan1=1"),
                         ("0x400", "0x1200"), ("0x400", "0x80400"), ("state=BIND", "state=UNBIND"),
                         ("0x20500f00", "0x20100f00"), ("0x20500f00", "0x20520f00")):
            assert not decode([up.replace(old, new), down]), old
        # Slot reuse, missing accounting, regression, idle counters, or unsafe precision.
        for old, new in (("sp=1123", "sp=1124"), ("00:01->", "00:09->"), ("0x400", "0x401"),
                         ("index=123", "index=124"), ("packets=5|", ""), ("packets=5", "packets=1"),
                         ("bytes=501", "bytes=500"), ("bytes=501", "bytes=9007199254740992")):
            assert not decode([up, down], [up.replace(old, new), down]), old
        assert not decode([up, down], [up, down.replace("packets=7", "packets=07")])

        for conflict in ("ppe=2|ppe=1", "ppe=1|ppe=2", "ppe=1|index=124"):
            invalid = down.replace("ppe=1", conflict)
            assert not decode([up, down], [up, down, invalid])
            assert not decode([down, invalid], [down], "downloads")
            assert not decode([down], [invalid, down], "downloads")
        assert not decode([up, down], [up, down, down.replace("state=BIND", "state=UNBIND")])
        invalid = [up.replace("ppe=2", "ppe=0"), flow(slot=124)[1].replace("ppe=1", "ppe=0"),
                   flow(slot=125)[1].replace("3076", "3076x")]
        assert all(row.endswith(" 0 0 0 0") for row in decode(invalid, mode="ports"))

        for rows, later in (([up, up], [up]), ([down], [down, down])):
            assert all(row.endswith(" 0 0 0 0") for row in decode(rows, later, "ports"))

        # A duplicate bridge slot in either sample invalidates only that slot.
        bridge = flow(ipv6=True)[1].replace("ppe=1", "ppe=0").replace("0x22d04200", "0x22904100")
        other = bridge.replace("index=123", "index=124").replace("3076", "3077")
        clean = [bridge, other]
        assert "GDMA1 GDMA3 lan3 20 2000" in decode(clean, mode="cross")
        for duplicate in (bridge, bridge.replace("state=BIND", "state=UNBIND"),
                          bridge.replace("ppe=0", "ppe=2|ppe=0")):
            for initial, final in ((clean + [duplicate], clean), (clean, clean + [duplicate]),
                                   (clean, [duplicate] + clean)):
                rows = decode(initial, final, "cross")
                assert "GDMA1 GDMA3 lan3 0 0" in rows and "GDMA1 GDMA3 lan4 20 2000" in rows, rows

        truncated = down.removesuffix("|dscp=0")
        assert not decode([up, truncated])
        assert not decode([truncated], mode="downloads")

        tagged = down.replace("0x20504200", "0x20508200")
        for vid in (1, 100, 3071):
            row = tagged.replace("vlan2=0", f"vlan2={vid}")
            assert decode([row], mode="downloads") == [f"1 123 IPV4_HNAPT 6 GDMA2 GDMA3 lan3 20 2000 {vid}"]
            assert not decode([up, row])
        for vid in ("0", "01", "3072", "3076", "4097", "8193", "100x"):
            assert not decode([tagged.replace("vlan2=0", f"vlan2={vid}")], mode="downloads")
        row = tagged.replace("vlan2=0", "vlan2=100")
        for old, new in (("3076", "3082"), ("0x0081", "0x8100"), ("0x20508200", "0x20504200"),
                         ("0x20508200", "0x2050c200")):
            assert not decode([row.replace(old, new)], mode="downloads")
        assert not decode([row], [row.replace("vlan2=100", "vlan2=200")], "downloads")

print("PASS: seven WAN paths, reversed IPv4 NAT and IPv6, ingress samples, stable slots and tagged downloads")
