#!/usr/bin/env python3
"""Exercise hnat-detect with native ucode or a staged AArch64 ROOTFS under QEMU."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

src = Path(__file__).resolve().parents[1] / "package/mtk/applications/hnat-detect/files/usr/share/ucode/hnat"
ucode = ["ucode"]
if os.environ.get("ROOTFS"):
    root = Path(os.environ["ROOTFS"]).resolve()
    ucode = ["qemu-aarch64-static", root / "lib/ld-musl-aarch64.so.1",
             "--library-path", f"{root}/usr/lib:{root}/lib", root / "usr/bin/ucode",
             "-L", root / "usr/lib/ucode/*.so"]
    subprocess.run([*ucode, "-L", src.parent, "-c", "-o", os.devnull, src / "detect.uc"], check=True)


def netdev(name, **files):
    dev = net / name
    dev.mkdir(exist_ok=True)
    for path, value in files.items():
        f = dev / path.replace("__", "/")
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_text(value)
    return dev


def check(tag, lan, expected, other=None):
    if tag is not None:
        netdev("eth2", dsa__tagging=tag + "\n")
    zones = {"lan": lan}
    if other is not None:
        zones["guest"] = other
    cmd = [*ucode, "-L", tmp, "-D", f"zones={json.dumps(zones)}", tmp / "selection.uc"]
    result = json.loads(subprocess.check_output(cmd, text=True))
    assert result["wan"] == "eth1" and not result["ext"], result
    assert sorted(result["eps"]) == sorted(expected[0]), result
    assert result["ppd"] == expected[1], result
    if other is not None:
        assert result["names"] == expected[2], result
    else:
        assert set(result["names"]) == set(expected[2]), result


with tempfile.TemporaryDirectory() as directory:
    tmp = Path(directory)
    net = tmp / "net"
    net.mkdir()
    for i in range(3):
        netdev(f"eth{i}", of_node__compatible="mediatek,eth-mac\0")
    netdev("eth0", dsa__tagging="mtk\n")
    netdev("pppoe-wan", lower_eth1="")
    ports = [f"lan{i}" for i in range(1, 7)] + ["sfp"]
    bridge = netdev("br-lan")
    (bridge / "bridge").mkdir()
    (bridge / "brif").mkdir()
    for i, name in enumerate(ports):
        dev = netdev(name, phys_switch_id=str(int(i >= 2)), phys_port_name=f"p{i + 2}", flags="0x1")
        (dev / ("lower_eth0" if i < 2 else "lower_eth2")).touch()
        (bridge / "brif" / name).touch()
    netdev("br-lan.42", **{"lower_br-lan": ""})

    # Load the actual endpoint and selection code against an isolated sysfs tree.
    utils = tmp / "hnat/utils"
    utils.mkdir(parents=True)
    common = (src / "utils/common.uc").read_text()
    (utils / "common.uc").write_text(common[common.index("export function merge"):])
    sysnet = (src / "utils/sysnet.uc").read_text()
    (utils / "sysnet.uc").write_text(sysnet.replace("/sys/class/net", str(net)))
    detect = (src / "detect.uc").read_text()
    selection = detect[detect.index("function resolve_zone_endpoints"):detect.index("log.info(`chosen:")]
    (tmp / "selection.uc").write_text("""
import * as sysnet from 'hnat.utils.sysnet';
let roots = sysnet.get_gmac_roots();
let fw4 = { get_zone_devices: zone => zone };
let log = { debug: s => null, warn: s => null };
let lan_zone_name = 'lan', src_zones = keys(zones), nat_zone = ['pppoe-wan'];
""" + selection + """
print(sprintf('%J', {
    eps: lan_eps, ppd: ppd_name, wan: wan_name, names: [lan_name, lan2_name],
    ext: sysnet.resolve_ext_devices('sfp', roots)
}));
""")
    all_ports = (ports, "eth0", ["lan", "sfp"])
    native = (ports[:2], "eth0", ports[:2])
    none = ([], None, [None, "/"])
    for tag in (None, "rtl8_4", "mxl862", "mxl862_8021q_extra", ""):
        check(tag, ["br-lan"], native)
    tag = "mxl862_8021q"
    check(tag, ["br-lan"], all_ports)
    check(tag, ["sfp", "br-lan.42"], all_ports)
    check(tag, ["sfp", "lan3"], (["sfp", "lan3"], "eth2", ["sfp", "lan3"]))
    check(tag, ["eth2"], none)
    check("rtl8_4", ["sfp", "lan3"], none)

    # Two source bridges forward to one WAN. Keep PPD on the primary bridge.
    rtl = netdev("br-rtl")
    (rtl / "bridge").mkdir()
    (rtl / "brif").mkdir()
    for name in ports[2:]:
        (bridge / "brif" / name).rename(rtl / "brif" / name)
    split = (ports[:2], "eth0", ["lan", "sfp"])
    check(tag, ["br-lan"], split, ["br-rtl"])
    check(tag, ["br-lan"], split, ["br-lan", "br-rtl"])
    check(tag, ["br-lan"], (ports[:2], "eth0", ["lan", "/"]), ports[2:6])
    netdev("aux", phys_switch_id="1", phys_port_name="p9", lower_eth2="")
    check(tag, ["sfp"], (["sfp"], "eth2", ["sfp", "lan"]), ["aux", *ports[:6]])
    check(tag, ["br-lan"], native, ["lan3", "sfp"])
    check("rtl8_4", ["br-lan"], native, ["br-rtl"])
    check("rtl8_4", ["br-rtl"], none, ["br-lan"])
    netdev("lan9", phys_switch_id="9", phys_port_name="p9", lower_eth2="")
    check(tag, ["lan1", "lan3"], (["lan1", "lan3"], "eth0", ["lan1", "lan3"]))
    check(tag, ["br-lan"], native, ["br-rtl"])

    # Inject a failed write or readback after the first LAN attribute changes.
    apply = tmp / "apply.uc"
    apply.write_text("""
let initial = test.initial, fail = test.fail;
let log = { error: s => null, info: s => null };
function attr(name, current) {
    return {
        read: () => current,
        write: value => {
            warn(name, '=', value, ' ');
            return fail != name + '=' + value;
        }
    };
}
let debugfs = {
    hook_toggle: attr('hook', initial), ppd: attr('ppd', 'eth0'), wan: attr('wan', 'eth1'),
    lan: attr('lan', 'lan1'), lan2: attr('lan2', 'lan2')
};
let ppd_name = 'eth0', wan_name = 'eth1', lan_name = 'lan', lan2_name = 'sfp';
let rx_ppd_cmd = index(fail, 'rxppd') == 0 ? [['mock']] : [];
let RX_PPD_NAME = 'rxppd', rx_ppd_bridge = 'br-lan';
let sysnet = { get_master: dev => fail == 'rxppd-owner' ? null : rx_ppd_bridge, is_up: dev => false };
function run_command(cmd) { warn('rxppd '); return fail != 'rxppd'; }
""" + detect[detect.index("let hook_state ="):])
    for initial, fail, writes in [
        ("enabled", "", "hook=0 lan=lan lan2=sfp hook=1"),
        ("enabled", "hook=0", "hook=0"),
        ("enabled", "hook=1", "hook=0 lan=lan lan2=sfp hook=1"),
        ("enabled", "lan=lan", "hook=0 lan=lan"),
        ("enabled", "lan2=sfp", "hook=0 lan=lan lan2=sfp"),
        ("enabled", "rxppd", "hook=0 lan=lan lan2=sfp rxppd"),
        ("enabled", "rxppd-owner", "hook=0 lan=lan lan2=sfp rxppd"),
        ("enabled", "rxppd-down", "hook=0 lan=lan lan2=sfp rxppd"),
        ("disabled", "", "lan=lan lan2=sfp"),
        ("disabled", "lan2=sfp", "lan=lan lan2=sfp"),
    ]:
        args = dict(initial=initial, fail=fail)
        proc = subprocess.run([*ucode, "-D", "test=" + json.dumps(args), apply],
                              text=True, stderr=subprocess.PIPE)
        assert proc.returncode == int(bool(fail)) and proc.stderr.strip() == writes, (fail, proc.stderr)

    # Preserve the PPP unit while netifd withdraws l3_device. Use isolated UCI
    # and sysfs data, and record the same debugfs operations as an ordinary apply.
    parser = (src / "utils/fw4_parser.uc").read_text()
    (utils / "fw4_parser.uc").write_text(parser.replace("uci.cursor()", f"uci.cursor('{tmp}')"))
    (tmp / "network").write_text("config interface 'wan'\nconfig interface 'custom'\n"
                                 "\toption pppname 'ppp42'\n")
    netdev("pppoe-wan", type="512\n", flags="0x1\n")
    netdev("ppp42", type="512\n", flags="0x1\n")
    netdev("pppoe-stopped", type="512\n", flags="0x0\n")
    netdev("pppoe-wrong", type="1\n", flags="0x1\n")
    retained = tmp / "retained.uc"
    retained.write_text("""
import * as sysnet from 'hnat.utils.sysnet';
import * as fw4 from 'hnat.utils.fw4_parser';
let ACTION = test.action, INTERFACE = test.name;
let nat_zone = { network: [{ device: test.zone || INTERFACE, invert: test.excluded }] };
let network = { interface: [{ interface: INTERFACE, proto: test.proto, l3_device: test.l3 }] };
let log = { error: s => null, info: s => null };
let ppd_name = 'eth0', wan_name = 'eth1', lan_name = 'lan', lan2_name = 'sfp';
let rx_ppd_cmd = [];
function attr(value) {
    return { read: () => value, write: v => { warn('hook=', v, ' '); return test.fail !== v; } };
}
let debugfs = { hook_toggle: attr(test.initial), ppd: attr(ppd_name),
                wan: attr(wan_name), lan: attr(lan_name), lan2: attr(lan2_name) };
""" + detect[detect.index("let hook_state ="):])
    for overrides, flush in [
        ({}, True), ({"name": "custom"}, True),
        ({"name": "stopped"}, False), ({"name": "wrong"}, False),
        ({"name": "gone"}, False), ({"initial": "disabled"}, False),
        ({"action": "ifup"}, False), ({"action": "ifupdate"}, False),
        ({"proto": "dhcp"}, False), ({"excluded": True}, False),
        ({"zone": "other"}, False), ({"name": "secondary", "l3": "ppp42"}, True),
        ({"l3": "pppoe-stopped"}, False), ({"l3": "pppoe-wrong"}, False),
        ({"fail": "0"}, True), ({"fail": "1"}, True),
    ]:
        args = dict(initial="enabled", proto="pppoe", action="ifdown", name="wan", excluded=False)
        args.update(overrides)
        proc = subprocess.run([*ucode, "-L", tmp, "-D", "test=" + json.dumps(args), retained],
                              text=True, stderr=subprocess.PIPE)
        expected = "hook=0 hook=1" if flush else ""
        if args.get("fail") == "0":
            expected = "hook=0"
        assert proc.returncode == int("fail" in args) and proc.stderr.strip() == expected, (args, proc.stderr)

print("HNAT detector passed 19 mixed-GMAC selections, 10 hook updates and 16 PPPoE teardown cases")
