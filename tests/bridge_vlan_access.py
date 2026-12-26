#!/usr/bin/env python3
"""Exercise local unicast VLAN validation directly from the bridge patches."""

import subprocess
import tempfile
from pathlib import Path

patches = Path(__file__).resolve().parents[1] / "target/linux/mediatek/patches-6.12"


def section(number, file):
    path, = patches.glob(f"999-zzz-{number}-bridge-*.patch")
    hunk = path.read_text().split(f"+++ b/net/bridge/{file}.c\n")[1].split("\n--- ")[0]
    return "\n".join(line[1:] for line in hunk.splitlines() if line.startswith(("+", " ")))


def function(number, file, name):
    src = section(number, file)
    return src[src.index(f"bool {name}("):src.index(f"EXPORT_SYMBOL_GPL({name})")]


# Only the local FDB hit may supply the VID saved across egress tag handling.
tx = section(5439, "br_device")
rx = section(5439, "br_input")
assert tx.count("->local_vid") == rx.count("->local_vid") == 1
assert ("} else if ((dst = br_fdb_find_rcu(br, dest, vid)) != NULL) { "
        "BR_INPUT_SKB_CB(skb)->local_vid = vid; "
        "br_forward(READ_ONCE(dst->dst), skb, false, true); } else {") in " ".join(tx.split())
assert (rx.index("goto drop;") < rx.index("BR_INPUT_SKB_CB(skb)->local_vid = 0;")
        < rx.index("BR_INPUT_SKB_CB(skb)->unicast_flood = false;") < rx.index("br = p->br;"))

code = r"""
#include <arpa/inet.h>
#include <assert.h>
#include <linux/if_bridge.h>
#include <linux/if_ether.h>
#include <stdbool.h>
#include <string.h>
typedef uint16_t u16;
struct sk_buff { struct ethhdr eth; struct net_device *brdev; u16 local_vid, vlan_proto, vlan_tci; };
struct net_device { unsigned char dev_addr[ETH_ALEN]; bool filtering; struct net_bridge_port *port; };
struct net_bridge_vlan { u16 vid, flags, state; };
struct net_bridge_vlan_group { u16 pvid, state; struct net_bridge_vlan vlan; };
struct net_bridge { struct net_device *dev; u16 vlan_proto; struct net_bridge_vlan_group *vg; };
struct net_bridge_port { struct net_bridge *br; struct net_bridge_vlan_group *vg; u16 state; bool mst; };
struct net_bridge_fdb_entry { struct net_bridge_port *dst; unsigned flags; bool expired; };
enum { BR_FDB_DYNAMIC_LEARNED, BR_FDB_ADDED_BY_EXT_LEARN, BR_FDB_LOCKED, BR_FDB_LOCAL };
#define READ_ONCE(x) (x)
#define BR_INPUT_SKB_CB(skb) (skb)
#define eth_hdr(skb) (&(skb)->eth)
#define ether_addr_equal(a,b) (!memcmp(a,b,ETH_ALEN))
#define skb_vlan_tag_present(skb) (!!(skb)->vlan_proto)
#define skb_vlan_tag_get(skb) ((skb)->vlan_tci)
#define br_port_get_check_rcu(dev) ((dev)->port)
#define br_vlan_enabled(dev) ((dev)->filtering)
#define br_mst_is_enabled(p) ((p)->mst)
#define nbp_vlan_group_rcu(p) ((p)->vg)
#define br_vlan_group_rcu(br) ((br)->vg)
#define br_get_pvid(vg) ((vg)->pvid)
#define br_vlan_get_pvid_state(vg) ((vg)->state)
#define br_vlan_get_state(v) ((v)->state)
#define br_vlan_is_brentry(v) ((v)->flags & BRIDGE_VLAN_INFO_BRENTRY)
#define test_bit(bit,flags) (*(flags) & (1u << (bit)))
#define has_expired(br,fdb) ((fdb)->expired)
static inline struct net_bridge_vlan *br_vlan_find(struct net_bridge_vlan_group *vg, u16 vid)
{
    return vg->vlan.vid == vid ? &vg->vlan : NULL;
}
static struct net_bridge_fdb_entry fdb;
static u16 learned_vid = 37;
static const unsigned char dest[ETH_ALEN] = {2,0,0,0,0,2};
static struct net_bridge_fdb_entry *br_fdb_find_rcu(struct net_bridge *br,
                                                    const unsigned char *addr, u16 vid)
{
    return vid == learned_vid && ether_addr_equal(addr, dest) ? &fdb : NULL;
}
"""
code += function(5435, "br_fdb", "br_fdb_learned_on_rcu")
code += function(5439, "br_forward", "br_skb_has_local_vlan")
code += function(5439, "br_forward", "br_vlan_egress_rcu")
code += r"""
#define allowed() br_vlan_egress_rcu(&skb, &out)
#define REJECT(field, value) do { \
    __auto_type saved = (field); \
    (field) = (value); \
    assert(!allowed()); \
    (field) = saved; \
} while (0)
int main(void)
{
    struct net_device master = {.dev_addr = {2,0,0,0,0,1}, .filtering = true};
    struct net_bridge_vlan_group self = {.vlan = {37, BRIDGE_VLAN_INFO_BRENTRY, BR_STATE_FORWARDING}};
    struct net_bridge_vlan_group egress = {37, BR_STATE_FORWARDING,
                                           {37, BRIDGE_VLAN_INFO_UNTAGGED, BR_STATE_FORWARDING}};
    struct net_bridge br = {&master, htons(ETH_P_8021Q), &self};
    struct net_bridge_port port = {&br, &egress, BR_STATE_FORWARDING};
    struct net_device out = {.port = &port};
    struct sk_buff skb = {.brdev = &master};
    assert(!br_skb_has_local_vlan(&skb));
    skb.local_vid = 37;
    assert(br_skb_has_local_vlan(&skb));
    memcpy(skb.eth.h_source, master.dev_addr, ETH_ALEN);
    memcpy(skb.eth.h_dest, dest, ETH_ALEN);
    fdb.dst = &port;
    fdb.flags = 1u << BR_FDB_DYNAMIC_LEARNED;
#ifdef CONFIG_BRIDGE_VLAN_FILTERING
    struct net_bridge_port other = port;
    struct net_device replacement = master;
    assert(allowed());
    REJECT(egress.pvid, 38);
    for (int tagged = 0; tagged <= 1; tagged++) {
        skb.vlan_proto = tagged ? htons(ETH_P_8021Q) : 0;
        skb.vlan_tci = tagged ? 37 : 0;
        egress.vlan.flags = tagged ? 0 : BRIDGE_VLAN_INFO_UNTAGGED;
        assert(allowed());
        /* A queued packet must still match the same bridge and egress mode. */
        REJECT(br.dev, &replacement);
        REJECT(skb.brdev, NULL);
        REJECT(egress.vlan.flags, egress.vlan.flags ^ BRIDGE_VLAN_INFO_UNTAGGED);
        REJECT(skb.local_vid, 38);
        REJECT(skb.local_vid, 0);
        REJECT(skb.eth.h_source[5], 9);
        REJECT(out.port, NULL);
        REJECT(master.filtering, false);
        REJECT(br.vlan_proto, htons(ETH_P_8021AD));
        REJECT(port.mst, true);
        REJECT(port.state, BR_STATE_BLOCKING);
        REJECT(port.vg, NULL);
        REJECT(egress.state, BR_STATE_LEARNING);
        REJECT(egress.vlan.vid, 38);
        REJECT(egress.vlan.state, BR_STATE_BLOCKING);
        REJECT(br.vg, NULL);
        REJECT(self.vlan.vid, 38);
        REJECT(self.vlan.flags, BRIDGE_VLAN_INFO_MASTER);
        REJECT(self.vlan.state, BR_STATE_BLOCKING);
        REJECT(skb.eth.h_dest[5], 9);
        REJECT(learned_vid, 38);
        REJECT(fdb.dst, &other);
        REJECT(fdb.flags, 0);
        REJECT(fdb.expired, true);
        assert(allowed());
    }
    /* A trunk may have an unrelated, blocked PVID or no PVID at all. */
    egress.pvid = 38;
    egress.state = BR_STATE_BLOCKING;
    assert(allowed());
    egress.pvid = 0;
    assert(allowed());
    REJECT(skb.vlan_proto, 0);
    REJECT(skb.vlan_proto, htons(ETH_P_8021AD));
    REJECT(skb.vlan_tci, 38);
    REJECT(skb.vlan_tci, 37 | 0x1000);
    REJECT(skb.vlan_tci, 37 | 0x2000);
    skb.vlan_proto = skb.vlan_tci = 0;
    egress.state = BR_STATE_FORWARDING;
    egress.vlan.flags = BRIDGE_VLAN_INFO_UNTAGGED;
    skb.local_vid = egress.vlan.vid = self.vlan.vid = learned_vid = 0;
    assert(!br_skb_has_local_vlan(&skb));
#endif
    assert(!allowed());
}
"""

with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "bridge_vlan_access"
    for flags in (["-DCONFIG_BRIDGE_VLAN_FILTERING"], []):
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-O2", *flags,
                        "-x", "c", "-", "-o", exe], input=code, text=True, check=True)
        subprocess.run([exe], check=True)
print("PASS: bridge local VID, queued access/trunk egress, STP and learned unicast")
