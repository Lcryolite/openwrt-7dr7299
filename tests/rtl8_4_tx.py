#!/usr/bin/env python3
"""Run with the prepared Linux source directory as the sole argument."""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

kernel = Path(sys.argv[1])
dsa = kernel / "net/dsa"
mtk = kernel / "drivers/net/ethernet/mediatek"
netdev = kernel / "include/linux/netdevice.h"


def function(path, name):
    src = path.read_text()
    first = re.search(rf"^[\w *]+\b{name}\(", src, re.M).start()
    return src[first:src.index("\n}", first) + 2]


def defines(path, prefix):
    src = path.read_text().replace("\\\n", "")
    return "\n".join(line for line in src.splitlines() if line.startswith("#define " + prefix))


source = r"""
#include <assert.h>
#include <errno.h>
#include <linux/if_ether.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint64_t u64;
typedef uint16_t u16;
typedef uint8_t u8;
#define htons(x) (__BYTE_ORDER__ == __ORDER_BIG_ENDIAN__ ? (x) : __builtin_bswap16(x))
#define ntohs(x) htons(x)
#define BIT(i) (1U << (i))
#define fls64(x) ((x) ? 64 - __builtin_clzll(x) : 0)
#define GENMASK(h,l) ((BIT((h)+1) - 1) & ~(BIT(l) - 1))
#define FIELD_PREP(m,v) (((v) << __builtin_ctz(m)) & (m))
#define FIELD_GET(m,v) (((v) & (m)) >> __builtin_ctz(m))
#define CONFIG_NET_DSA 1
#define IS_ENABLED(x) (x)
#define unlikely(x) (x)
#define READ_ONCE(x) (x)
#define DSA_TAG_PROTO_RTL8_4 1
#define DSA_TAG_PROTO_MTK 2
#define DSA_TAG_PROTO_MXL862_8021Q 3
#define VLAN_VID_MASK 0xfff
""" + re.sub(r"^#include .*", "", (kernel / "include/linux/netdev_features.h").read_text(), flags=re.M)
source += r"""
struct dsa_device_ops { unsigned int proto, needed_headroom, needed_tailroom, xmit; };
struct dsa_switch { bool needs_standalone_vlan_filtering; unsigned int index; };
struct dsa_port {
    unsigned int index;
    struct dsa_device_ops *tag_ops;
    struct dsa_port *cpu_dp;
    struct dsa_switch *ds;
    struct net_device *conduit;
};
struct dsa_user_priv { unsigned int xmit; };
struct net_device {
    bool stopped, no_carrier, detached;
    struct { unsigned int *of_node; } dev;
    struct dsa_port *dsa_ptr;
    struct dsa_user_priv priv;
    netdev_features_t features, hw_features, vlan_features, wanted_features;
    unsigned int needed_headroom, needed_tailroom, lltx;
};
struct sk_buff { u8 *data; u16 protocol; unsigned int queue; struct net_device *dev; bool marked; };
static struct net_device *ports[16];
#define dev_warn_ratelimited(...) ((void)0)
#define dsa_conduit_find_user(dev,sw,port) ports[port]
#define dsa_default_offload_fwd_mark(s) ((s)->marked = true)
#define pskb_may_pull(s,n) true
#define skb_pull_rcsum(s,n) ((s)->data += (n))
#define dsa_user_to_port(d) ((d)->dsa_ptr)
#define dsa_port_from_netdev(d) dsa_user_to_port(d)
#define dsa_port_to_conduit(p) ((p)->cpu_dp->conduit)
#define netdev_priv(d) (&(d)->priv)
#define netdev_uses_dsa(d) ((d)->dsa_ptr != NULL)
#define netif_running(d) (!(d)->stopped)
#define netif_device_present(d) (!(d)->detached)
#define netif_carrier_ok(d) (!(d)->no_carrier)
#define skb_push(s,n) ((s)->data -= (n))
#define skb_set_queue_mapping(s,q) ((s)->queue = (q))
#define eth_skb_pad(s) ((void)0)
#define IS_DSA_TAG_PROTO_8021Q(dp) ((dp)->cpu_dp->tag_ops->proto == DSA_TAG_PROTO_MXL862_8021Q)
#define IS_DSA_TAG_PROTO_MTK(dp) ((dp)->cpu_dp->tag_ops->proto == DSA_TAG_PROTO_MTK)
#define IS_ERR(p) (!(p))
#define of_get_property(node,key,len) (node)
#define be32_to_cpup(p) (*(p))
#define IS_WAN(d) false
#define MTK_HNAT_V3 3
struct foe_entry { struct { int vpm, vlan_layer; } bfib1; u16 vlan1, vlan2, sp_tag; };
static struct data { int version; } soc = {MTK_HNAT_V3};
static struct priv { struct data *data; } hnat = {&soc}, *hnat_priv = &hnat;
static int hnat_entry_vlan_fields(struct foe_entry *e, u16 **a, u16 **b, u16 **t)
{
    *a = &e->vlan1; *b = &e->vlan2; *t = &e->sp_tag;
    return 0;
}
"""
source += "\n".join([
    defines(mtk / "mtk_eth_soc.h", "PSE_GDM_PORT("),
    defines(mtk / "mtk_eth_soc.h", "MTK_HW_FEATURES"),
    defines(mtk / "mtk_hnat/hnat.h", "HNAT_STAG_TPID_"),
    defines(dsa / "tag_rtl8_4.c", ""),
    defines(dsa / "tag_mtk.c", ""),
    defines(dsa / "tag_8021q.c", "DSA_8021Q_"),
    function(dsa / "tag_8021q.c", "dsa_tag_8021q_standalone_vid"),
    function(dsa / "tag_8021q.c", "vid_is_dsa_8021q"),
    function(netdev, "can_checksum_protocol"),
    function(netdev, "netdev_get_wanted_features"),
    function(dsa / "user.c", "dsa_user_setup_tagger"),
    function(dsa / "tag.h", "dsa_alloc_etype_header"),
    function(dsa / "tag.h", "dsa_etype_header_pos_tx"),
    function(dsa / "tag.h", "dsa_etype_header_pos_rx"),
    function(dsa / "tag.h", "dsa_strip_etype_header"),
    function(dsa / "tag_rtl8_4.c", "rtl8_4_write_tag"),
    function(dsa / "tag_rtl8_4.c", "rtl8_4_tag_xmit"),
    function(dsa / "tag_rtl8_4.c", "rtl8_4_read_tag"),
    function(dsa / "tag_rtl8_4.c", "rtl8_4_tag_rcv"),
    function(dsa / "tag_mtk.c", "mtk_tag_xmit"),
    function(mtk / "mtk_eth_soc.h", "mtk_rtl8_4_conduit"),
    function(mtk / "mtk_hnat/hnat_stag.c", "hnat_dsa_get_port"),
    function(mtk / "mtk_hnat/hnat_stag.c", "hnat_dsa_fill_stag"),
])
soc = (mtk / "mtk_eth_soc.c").read_text()
rx = soc.index("ppe_bypass = mtk_rtl8_4_conduit")
source += r"""
enum { PSE_GDM1_PORT=1, PSE_GDM2_PORT=2, PSE_GDM3_PORT=15 };
static bool bypass(struct net_device *netdev, int mac, int sport, bool blocked)
{
    struct mac { bool dsa_ppe_bypass; } state={blocked};
    struct eth { struct mac *mac[3]; } hw={{&state,&state,&state}}, *eth=&hw;
    bool ppe_bypass;
""" + soc[rx:soc.index(";", rx)+1] + r"""
    return ppe_bypass;
}
"""
source += r"""
int main(void)
{
    const netdev_features_t unsafe = NETIF_F_CSUM_MASK | NETIF_F_GSO_MASK;
    struct dsa_device_ops ops = {};
    struct dsa_switch ds = {};
    struct dsa_port cpu = {.tag_ops = &ops}, dp = {.ds = &ds, .cpu_dp = &cpu};
    struct net_device mac = {.dsa_ptr = &cpu, .vlan_features = MTK_HW_FEATURES & ~NETIF_F_HW_VLAN_CTAG_TX};
    struct net_device user = {.dsa_ptr = &dp, .dev.of_node = &dp.index, .vlan_features = mac.vlan_features};
    const u16 types[] = {ETH_P_IP, ETH_P_IPV6, ETH_P_8021Q, ETH_P_8021AD};
    cpu.conduit = &mac;
    mac.hw_features = mac.vlan_features;
    ops.proto = DSA_TAG_PROTO_MTK;
    assert(bypass(&mac,0,1,true) && !bypass(&mac,0,1,false));
    for (int sport=0;sport<16;sport++)
        if (sport!=1 && sport!=2 && sport!=15)
            assert(!bypass(&mac,0,sport,true));
    ops.proto = DSA_TAG_PROTO_MXL862_8021Q;
    assert(bypass(&mac,2,15,true) && !bypass(&mac,2,15,false));
    ops.proto = DSA_TAG_PROTO_RTL8_4;
    assert(bypass(&mac,2,15,false));

    for (dp.index = 8; dp.index >= 2; dp.index--) {
        bool rtl = dp.index >= 4;
        struct net_device *conduit = &user;
        ports[dp.index] = &user;
        assert(hnat_dsa_get_port(&conduit) == dp.index && conduit == &mac);
        ops.proto = rtl ? DSA_TAG_PROTO_RTL8_4 : DSA_TAG_PROTO_MTK;
        dsa_user_setup_tagger(&user);
        assert(mtk_rtl8_4_conduit(&mac) == rtl);
        for (int i = 0; i < 4; i++) {
            bool vlan = i >= 2;
            u8 frame[96] = {}, *original = frame + 16;
            struct sk_buff skb = {.data = original, .protocol = htons(types[i])};
            struct foe_entry entry = {.bfib1.vlan_layer = vlan, .sp_tag = types[i]};
            memcpy(original + 12, &skb.protocol, 2);
            int ret = hnat_dsa_fill_stag(&user, &entry, types[i], 0);
            if (rtl) {
                rtl8_4_tag_xmit(&skb, &user);
                const u8 expected[8] = {0x88, 0x99, 4, 0, 0, 0x20, BIT(dp.index) >> 8, BIT(dp.index)};
                assert(!memcmp(skb.data + 12, expected, sizeof(expected)));
                assert(!memcmp(skb.data + 20, &skb.protocol, 2));
                assert(ret == -EINVAL);
                /* Switch-to-CPU uses a port number instead of a bitmap. */
                skb.data[15] = i & 1 ? RTL8_4_REASON_TRAP : RTL8_4_REASON_FORWARD;
                skb.data[18] = 0;
                skb.data[19] = dp.index;
                skb.data += ETH_HLEN;
                assert(rtl8_4_tag_rcv(&skb, &mac) == &skb);
                assert(skb.dev == &user && skb.data == original + ETH_HLEN);
                assert(skb.marked == !(i & 1));
            } else {
                mtk_tag_xmit(&skb, &user);
                assert(ret == dp.index && entry.bfib1.vpm == 1);
                assert(entry.sp_tag == ((skb.data[12] << 8) | skb.data[13]));
            }
            assert(skb.queue == dp.index);
            if (!vlan) {
                /* Re-enabling TX checksum on eth2 must not expose tagged frames to HW. */
                bool partial = can_checksum_protocol(user.features, skb.protocol);
                mac.wanted_features = 0;
                assert(!can_checksum_protocol(netdev_get_wanted_features(&mac), skb.protocol));
                mac.wanted_features = mac.hw_features;
                assert((partial && can_checksum_protocol(netdev_get_wanted_features(&mac),
                                                         skb.protocol)) == !rtl);
            }
        }
        assert(!(user.hw_features & unsafe));
        assert(user.vlan_features == (rtl ? mac.vlan_features & ~unsafe : mac.vlan_features));
        assert(user.features == (user.vlan_features | NETIF_F_HW_TC));
    }
    ops.proto = DSA_TAG_PROTO_MXL862_8021Q;
    dsa_user_setup_tagger(&user);
    assert(!mtk_rtl8_4_conduit(&mac));
    for (dp.index = 2; dp.index <= 8; dp.index++) {
        ops.proto = dp.index < 4 ? DSA_TAG_PROTO_MTK : DSA_TAG_PROTO_MXL862_8021Q;
        struct foe_entry down = {};
        user.stopped = true;
        assert(hnat_dsa_fill_stag(&user, &down, ETH_P_IP, 0) == -ENETDOWN);
        user.stopped = false;
        user.no_carrier = true;
        assert(hnat_dsa_fill_stag(&user, &down, ETH_P_IP, 0) == -ENETDOWN);
        user.no_carrier = false;
        user.detached = true;
        assert(hnat_dsa_fill_stag(&user, &down, ETH_P_IP, 0) == -ENETDOWN);
        user.detached = false;
        assert(!down.bfib1.vlan_layer);
        if (dp.index < 4)
            continue;
        for (int sw = 0; sw < 2; sw++) {
            ds.index = sw;
            for (int i = 0; i < 4; i++) {
                bool vlan = i >= 2;
                struct foe_entry entry = {.bfib1.vlan_layer = vlan, .vlan1 = vlan ? 100 : 0,
                                          .sp_tag = types[i]};
                int ret = hnat_dsa_fill_stag(&user, &entry, types[i], 0);
                if (types[i] == ETH_P_8021AD) {
                    assert(ret == -EINVAL);
                    continue;
                }
                assert(ret == dp.index && !entry.bfib1.vpm && entry.sp_tag == ETH_P_8021Q);
                assert(entry.vlan1 == (3072 | (sw << 6) | dp.index));
                assert(entry.bfib1.vlan_layer == 1 + vlan && entry.vlan2 == (vlan ? 100 : 0));
                if (vlan)
                    assert(hnat_dsa_fill_stag(&user, &entry, types[i], 0) == -EINVAL);
            }
        }
        struct foe_entry reserved = {.bfib1.vlan_layer = 1, .sp_tag = ETH_P_8021Q, .vlan1 = 3077};
        assert(hnat_dsa_fill_stag(&user, &reserved, ETH_P_IP, 0) == -EINVAL);
    }
    puts("PASS: RTL8_4, MTK and MXL862_8021Q tags, TPID, VLAN capacity and switch IDs");
}
"""
with tempfile.TemporaryDirectory() as tmp:
    test = Path(tmp) / "rtl8_4_tx"
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-O2", "-x", "c", "-", "-o", test],
                   input=source, text=True, check=True)
    subprocess.run([test], check=True)
