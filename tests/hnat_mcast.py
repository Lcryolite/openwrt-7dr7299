#!/usr/bin/env python3
"""Replay mixed DSA multicast selection and the board's HNAT initialization."""

import re
import subprocess
import tempfile
from pathlib import Path

mtk = Path(__file__).resolve().parents[1] / "target/linux/mediatek"
hnat = mtk / "files-6.12/drivers/net/ethernet/mediatek/mtk_hnat"
core = (hnat / "hnat.c").read_text()
mcast = (hnat / "hnat_mcast.c").read_text()
dts = (mtk / "dts/mt7988a-tplink-tl-7dr7299-v1.dts").read_text()


def section(text, start, stop):
    begin = text.index(start)
    return text[begin:text.index(stop, begin)]


ports = re.findall(r'(?:&gsw_port|port@)(\d+)\s*{\s*(?:reg = <\d+>;\s*)?label = "(lan\d|sfp)"', dts)
assert len(ports) == 7
board = re.search(r'compatible = "([^"]+)"', dts)[1]
code = r"""
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <string.h>
#include <stdio.h>
typedef unsigned int u32;
#define unlikely(x) (x)
#define BIT(n) (1U << (n))
#define of_get_property(node,key,len) (node)
#define be32_to_cpup(p) (*(p))
#define netif_running(dev) true
#define IS_WHNAT(dev) false
#define IS_LAN_GRP(dev) false
#define IS_WAN(dev) false
#define hnat_mcast_set_gmac_bit(d,b) ((void)0)
#define dev_get_by_index(net,i) (&ports[i])
#define dev_put(d) ((void)0)
#define list_for_each_entry(m,h,field) for ((m) = *(h); (m); (m) = (m)->next)
struct net_device { const char *name; struct { const u32 *of_node; } dev; };
struct ppe_mcast_member { int ifindex; struct ppe_mcast_member *next; };
struct ppe_mcast_group { struct ppe_mcast_member *members; };
static struct net_device ports[] = {
"""
code += "".join(f'    {{"{name}", {{&(const u32){{{index}}}}}}},\n' for index, name in ports)
code += "};\n"
code += section((hnat / "hnat.h").read_text(), "#define IS_DSA_LAN(", "#define IS_DSA_1G_LAN(")
code += section((hnat / "hnat_mcast.h").read_text(), "enum ppe_mcast_port {", "enum hnat_mcast_mode")
for name in ("static int hnat_mcast_handle_dsa(", "static u32 hnat_mcast_get_pse_tx_bmp("):
    code += section(mcast, name, "\n}") + "\n}\n"
code += r"""
#define CFG_PPE_NUM 3
static const char *machine;
#define of_machine_is_compatible(s) (!strcmp(machine, s))
struct data { bool mcast; } soc = { true };
struct priv { struct data *data; bool dual_dsa, pmcast; } state, *hnat_priv = &state;
static int listeners, resets, PPE_EN[3], MCAST_TB_EN[3], drained;
#define cr_set_field(reg, mask, val) (mask[ppe_id] = (val))
#define hnat_mcast_enable(i) (state.pmcast = true, listeners++)
#define hnat_mcast_ser_handle() (resets++)
#define hnat_quiesce_hooks() (drained = 1)
#define flush_work(w) do { assert(drained == 1); drained = 2; } while (0)
#define unregister_netevent_notifier(n) ((void)0)
#define hnat_neigh_update_cleanup() ((void)0)

static void hw_init(int ppe_id) {
"""
for field in ("PPE_EN", "MCAST_TB_EN"):
    code += re.search(rf"cr_set_field\(hnat_priv->ppe_base\[ppe_id\] \+ PPE_GLO_CFG, {field},[^;]+;", core)[0]
code += "}\nstatic void probe(void) { int i; state.data = &soc;\n"
code += section(core, "hnat_priv->dual_dsa =", "\n")
code += "for (i = 0; i < CFG_PPE_NUM; i++) hw_init(i);\n"
code += section(core, "if (hnat_priv->data->mcast", "\n\tif (hnat_priv->data->version")
code += "}\nstatic void reset(void) { bool enabled = true;\n"
code += section(section(core, "int hnat_warm_init(", "static struct packet_type"), "if (enabled)", "for (ppe_id")
code += "assert(drained == 2); for (int i = 0; i < CFG_PPE_NUM; i++) hw_init(i); }\n"
code += f'int main(void) {{ machine = "{board}";\n'
code += r"""
    struct ppe_mcast_member external = {2, NULL}, native = {0, &external};
    struct ppe_mcast_group group = { &native };
    u32 tag = 0;
    assert(hnat_mcast_get_pse_tx_bmp(&group, &tag) == BIT(MCAST_TO_GDMA1));
    assert(tag == (BIT(2) | BIT(4)));
    external.ifindex = 6;
    tag = 0;
    assert(hnat_mcast_get_pse_tx_bmp(&group, &tag) == BIT(MCAST_TO_GDMA1));
    assert(tag == BIT(2)); /* SFP was omitted. */
    probe();
    for (int i = 0; i < 3; i++) {
        assert(PPE_EN[i] && !MCAST_TB_EN[i]);
        MCAST_TB_EN[i] = 1; PPE_EN[i] = 0;
    }
    reset();
    for (int i = 0; i < 3; i++) assert(PPE_EN[i] && !MCAST_TB_EN[i]);
    assert(!listeners && !resets);
    machine = "mediatek,mt7988a";
    probe();
    reset();
    assert(listeners == 3 && resets == 1);
    for (int i = 0; i < 3; i++) assert(PPE_EN[i] && MCAST_TB_EN[i]);
    puts("PASS: reproduced LAN1 + LAN3/SFP misselection, verified 3 PPEs at probe and FE reset");
}
"""
with tempfile.TemporaryDirectory() as tmp:
    binary = Path(tmp) / "hnat"
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-x", "c", "-", "-o", binary],
                   input=code, text=True, check=True)
    subprocess.run([binary], check=True)
