#!/usr/bin/env python3
"""Exercise both DSA topology gates, scoped invalidation and HNAT accounting."""

import os
import re
import subprocess
import tempfile
from pathlib import Path

hnat = (Path(__file__).resolve().parents[1] /
        "target/linux/mediatek/files-6.12/drivers/net/ethernet/mediatek/mtk_hnat")


def function(file, name):
    src = (hnat / file).read_text()
    start = re.search(r"^(?:static )?(?:inline )?[\w *]+\b" + name + r"\(", src, re.M).start()
    return src[start:src.index("\n}", start) + 2] + "\n"


code = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <arpa/inet.h>
#include <linux/if_ether.h>
#include <linux/ip.h>
#include <linux/ipv6.h>
#include <linux/tcp.h>
#include <linux/udp.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
#define CONFIG_NET_DSA 1
#define CONFIG_MEDIATEK_NETSYS_V3 1
#define CONFIG_NET_DSA_TAG_MXL862_8021Q 1
#define IS_ENABLED(c) (c)
#define __iomem
#define guard(x) ignore_guard
#define ignore_guard(...) ((void)0)
#define scoped_guard(...) if (true)
static bool packet_path;
#define ASSERT_RTNL() assert(!packet_path)
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,y) ((x)=(y))
#define netdev_info(...) ((void)0)
#define netdev_uses_dsa(d) ((d)->dsa_ptr != NULL)
#define netdev_priv(d) ((d)->mac)
#define netdev_master_upper_dev_get_rcu(d) ((d)->master)
#define netif_is_bridge_master(d) ((d)->bridge)
#define netdev_has_any_upper_dev(d) ((d)->uppers[0].dev != NULL)
#define br_vlan_enabled(d) ((d)->vlan)
#define netif_carrier_ok(d) ((d)->carrier)
#define br_port_get_stp_state(d) (ASSERT_RTNL(),(d)->stp)
#define BR_STATE_FORWARDING 3
#define br_port_flag_is_set(d,bits) ((d)->br_flags & (bits))
#define dsa_user_dev_check(d) ((d)->user)
#define dsa_port_from_netdev(d) ((d)->dp)
#define dsa_tag_8021q_standalone_vid(p) (3072+(p)->index)
#define IS_ERR(p) (!(p))
#define BIT(n) (1U<<(n))
#define IS_GMAC1_MODE 0
#define net_eq(a,b) ((a)==(b))
#define dev_net(d) (&netns[(d)->ns])
#define init_net netns[0]
static int netns[2];
#define netdev_for_each_upper_dev_rcu(d,u,i) for (i=(d)->uppers; (u=i->dev); ++i)
#define cr_set_field(p,m,v) (*(u32 *)(p)=(v))
#define readl(p) (*(u32 *)(p))
#define GDM_ALL_FRC_MASK 0xffff
#define GDMA1_FWD_CFG 0
#define GDMA2_FWD_CFG 4
#define GDMA3_FWD_CFG 8
#define CFG_PPE_NUM 3
#define MTK_MAX_DEVS 3
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
enum { BITS_GDM_ALL_FRC_P_CPU_PDMA=0, BITS_GDM_ALL_FRC_P_PPE=0x3333,
       BITS_GDM_ALL_FRC_P_PPE1=0x4444, BITS_GDM_ALL_FRC_P_PPE2=0xcccc,
       BITS_GDM_ALL_FRC_P_TDMA=0xaaaa, BITS_GDM_ALL_FRC_P_DISCARD=0x7777 };
enum { MTK_GMAC1_ID, MTK_GMAC2_ID, MTK_GMAC3_ID };
enum { NR_GMAC1_PORT=1, NR_GMAC2_PORT, NR_GMAC3_PORT=15 };
enum { BR_ISOLATED=1, BR_PORT_LOCKED=2, BR_LEARNING=4, IFF_UP=1 };
enum dsa_tag_protocol { DSA_TAG_PROTO_MXL862_8021Q=10,
       DSA_TAG_PROTO_MTK, DSA_TAG_PROTO_8021Q };
struct mtk_mac { bool dsa_ppe_bypass; int ppe_idx,id; };
struct list_head { struct net_device *dev; };
struct ops { enum dsa_tag_protocol proto; };
struct dsa_port {
    struct dsa_switch { int index; } *ds;
    bool bridge;
    struct ops *tag_ops;
    struct dsa_port *cpu_dp;
    struct net_device *conduit;
    int index;
};
struct net_device {
    struct { u32 of_node; } dev;
    struct net_bridge_port *brport;
    bool detached;
    struct dsa_port *dsa_ptr,*dp;
    struct mtk_mac *mac;
    bool user,bridge,vlan,rtl,carrier;
    int flags,br_flags,stp,ns,type;
    char name[16];
    struct { bool ndo_flow_offload_check; } *netdev_ops;
    struct net_device *master;
    struct list_head uppers[8];
};
struct mtk_eth { struct net_device *netdev[3]; struct mtk_mac *mac[3]; };
enum { INVALID, UNBIND, BIND, SLOTS=11 };
struct mtk_hnat {
    struct mtk_eth *eth;
    bool dual_dsa, fdb_notifier, mxl_blocked, dsa_filter_pending;
    struct hnat_data { int version; } *data;
    void *fe_base;
    struct foe_entry *foe_table_cpu[CFG_PPE_NUM];
    unsigned foe_etry_num;
    struct net_device *g_ppdev,*g_wandev;
    char wan[16];
};
struct notifier_block { int unused; };
struct switchdev_attr {
    int id;
    struct net_device *orig_dev;
    struct { struct { unsigned long mask,val; } brport_flags; bool vlan_filtering; } u;
};
struct switchdev_notifier_port_attr_info { struct switchdev_attr *attr; };
enum { NOTIFY_DONE, SWITCHDEV_PORT_ATTR_SET, SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING,
       SWITCHDEV_ATTR_ID_PORT_BRIDGE_FLAGS, SWITCHDEV_ATTR_ID_PORT_STP_STATE };
static struct mtk_eth eth;
static u32 regs[3];
static struct mtk_hnat hnat={.dual_dsa=true,.eth=&eth,.fe_base=regs,.foe_etry_num=SLOTS,.wan="eth1"}, *hnat_priv=&hnat;
struct seq_file { char buf[256]; };
#define __hnat_stats_read(m,private,i) ((void)0)
static int hook_toggle=1;
struct hnat_accounting { unsigned long long bytes,packets; int iif; };
static struct net_device *observed;
#define dev_get_by_index_rcu(ns,iif) ((iif)==7 ? observed : NULL)
#define seq_printf(m,...) snprintf((m)->buf+strlen((m)->buf), sizeof((m)->buf)-strlen((m)->buf), __VA_ARGS__)
static int l4s_toggle, flushing, generation, flushed;
#define mtk_rtl8_4_conduit(dev) ((dev)->rtl)
static void hnat_flush_begin(void) { if (!flushing++) flushed++; }
static void hnat_flush_end(void) { if (!--flushing) generation++; }
static void foe_clear_all_bind_entries(void) {
    assert(0 && "DSA notifications must not reset all PPE tables");
}
#define MTK_HNAT_V3 3
#define unlikely(x) (x)
#define of_get_property(n,k,l) (&(n))
#define be32_to_cpup(p) ntohl(*(p))
#define hnat_batch_has_mac(batch,key) (assert(0),false)
static u32 get_unaligned_be32(const u8 *p) {
    u32 word;
    memcpy(&word,p,sizeof(word));
    return ntohl(word);
}
static u16 get_unaligned_be16(const u8 *p) {
    u16 word;
    memcpy(&word,p,sizeof(word));
    return ntohs(word);
}
struct flow_offload_hw_path {
    u8 eth_src[ETH_ALEN],eth_dest[ETH_ALEN];
    u16 pppoe_sid, vlan_id[2], vlan_proto[2];
    unsigned num_vlans;
};
#define netif_running(d) ((d)->flags & IFF_UP)
#define netif_device_present(d) (!(d)->detached)
#define is_valid_ether_addr(a) ((a)[0] && !((a)[0]&1))
enum { BR_FDB_DYNAMIC_LEARNED, BR_FDB_ADDED_BY_EXT_LEARN, BR_FDB_LOCKED, BR_FDB_LOCAL };
struct net_bridge_port { struct net_bridge *br; int state; };
struct net_bridge_fdb_entry { struct net_bridge_port *dst; unsigned long flags; bool expired; };
struct net_bridge { struct net_bridge_fdb_entry entries[2]; u16 vid; };
#define br_port_get_check_rcu(dev) ((dev)->brport)
#define test_bit(bit,flags) (*(flags)&BIT(bit))
#define has_expired(br,fdb) ((fdb)->expired)
static struct net_bridge_fdb_entry *br_fdb_find_rcu(struct net_bridge *br,const u8 *addr,u16 vid) {
    return vid==br->vid && addr[5]>=1 && addr[5]<=2 ? &br->entries[addr[5]-1] : NULL;
}
enum ip_conntrack_info { IP_CT_ESTABLISHED, IP_CT_ESTABLISHED_REPLY=3 };
struct nf_conntrack_tuple {
    struct { struct { u32 ip; } u3; struct { u16 all; } u; int l3num,protonum; } src,dst;
};
struct nf_conn { bool confirmed,dying,tmpl; struct nf_conntrack_tuple tuples[2]; };
#define nf_ct_get(s,info) (*(info)=(s)->ctinfo,(s)->ct)
#define nf_ct_is_confirmed(c) ((c)->confirmed)
#define nf_ct_is_dying(c) ((c)->dying)
#define nf_ct_is_template(c) ((c)->tmpl)
#define nf_ct_tuple(c,dir) (&(c)->tuples[dir])
#define CTINFO2DIR(i) ((i)>=IP_CT_ESTABLISHED_REPLY)
struct sk_buff {
    struct nf_conn *ct;
    enum ip_conntrack_info ctinfo;
    struct ethhdr eth;
    struct net_device *dev;
    int sport,mac_len,tops,cdrt,ppe,skb_iif;
    u16 protocol,local_vid,vlan_tci,vlan_proto;
    bool vlan,wan,decap,decrypt,secpath,helper;
    struct iphdr ip;
    struct ipv6hdr ip6;
    int l4_offset;
    union { struct tcphdr tcp; struct udphdr udp; } l4;
};
static void *skb_header_pointer(const struct sk_buff *s, int offset, int len, void *buf)
{
    if (offset != s->l4_offset || len > sizeof(s->l4)) return NULL;
    return memcpy(buf,&s->l4,len);
}
#define skb_hnat_sport(s) ((s)->sport)
#define skb_hnat_ppe(s) ((s)->ppe)
#define FROM_GE_WAN(s) ((s)->wan)
#define skb_hnat_is_decap(s) ((s)->decap)
#define skb_hnat_is_decrypt(s) ((s)->decrypt)
/* bridge_vlan_access.py exercises the complete VLAN predicate. */
#define skb_sec_path(s) ((s)->secpath)
#define mtk_hnat_accel_type(s) (!(s)->helper)
#define skb_vlan_tag_get(s) ((s)->vlan_tci)
#define br_vlan_egress_rcu(s,d) ((s)->local_vid && \
    (!(s)->vlan || ((s)->vlan_proto==htons(ETH_P_8021Q) && (s)->vlan_tci==(s)->local_vid)) && \
    br_fdb_learned_on_rcu(d,(s)->eth.h_dest,(s)->local_vid))
#define skb_hnat_tops(s) ((s)->tops)
#define skb_hnat_cdrt(s) ((s)->cdrt)
#define eth_hdr(s) (&(s)->eth)
#define ip_hdr(s) (&(s)->ip)
#define ipv6_hdr(s) (&(s)->ip6)
#define skb_network_offset(s) 0
#define skb_mac_header_len(s) ((s)->mac_len)
#define skb_vlan_tag_present(s) ((s)->vlan)
#define VLAN_VID_MASK 4095
#define HNAT_STAG_TPID_MASK 768
#define HNAT_STAG_TPID_8021Q 256
#define HNAT_STAG_TPID_8021AD 512
#define vid_is_dsa_8021q(v) (((v)&3072)==3072)
#define eth_type_vlan(t) ((t)==htons(ETH_P_8021Q) || (t)==htons(ETH_P_8021AD))
/* The PPE table stores descriptors on word boundaries. */
#define __packed __attribute__((packed, aligned(4)))
#define PPE_ENTRY_SIZE 128
enum { HNAT_FAIL=-1, HNAT_SUCCESS, HNAT_ALREADY_SET };
struct vlan_data { u16 vlan1,vlan2; };
static u8 xlat_pending[CFG_PPE_NUM][SLOTS];
static int cache_clears[CFG_PPE_NUM];
static void hnat_cache_clr(unsigned ppe) { assert(flushing); cache_clears[ppe]++; }
#define dma_wmb() ((void)0)
#define wmb() ((void)0)
#define foe_timestamp(h,m) ((void)(h),42)
enum { NETDEV_REGISTER, NETDEV_UNREGISTER, NETDEV_UP, NETDEV_DOWN, NETDEV_CHANGE,
       NETDEV_CHANGEUPPER, NETDEV_GOING_DOWN, MTK_FE_RESET_NAT_DONE };
struct netdev_notifier_changeupper_info { struct net_device *dev,*upper_dev; bool linking; };
#define netdev_notifier_info_to_dev(ptr) (((struct netdev_notifier_changeupper_info *)(ptr))->dev)
static struct net_device *g_rx_ppdev;
#define netif_is_bond_slave(d) false
#define netif_is_bond_master(d) false
#define IS_LAN_GRP(d) false
#define IS_WAN(d) false
#define IS_WHNAT(d) false
#define IS_PPD(d) false
#define IS_RX_PPD(d) false
#define ARPHRD_PPP 512
#define dev_hold(d) ((void)0)
#define dev_put(d) ((void)0)
#define pr_info(...) ((void)0)
#define mcast_hook_toggle 0
#define hnat_mcast_ifdown_handle(i) ((void)0)
#define get_wifi_hook_if_index_from_dev(d) 0
#define find_extif_from_devname(n) NULL
#define extif_put_dev(d) ((void)0)
#define extif_set_dev(d) ((void)0)
#define hnat_handle_ext_eth_link_change(d) ((void)0)
#define mtk_ppe_dev_unregister_hook(d) ((void)0)
#define hnat_warm_init() ((void)0)
"""
header = (hnat / "hnat.h").read_text().replace("\\\n", "")
# Use the actual added bridge predicate even before the kernel has been built.
bridge = hnat.parents[5] / "patches-6.12/999-zzz-5435-bridge-validate-learned-ports-for-flow-offload.patch"
fdb = bridge.read_text().split("+++ b/net/bridge/br_fdb.c\n", 1)[1]
start = fdb.index("+bool br_fdb_learned_on_rcu(")
code += "".join(line[1:] for line in fdb[start:fdb.index("+EXPORT_SYMBOL_GPL", start)].splitlines(True))
# Compile the NETSYS_V3 descriptor unions. IPv4 and IPv6 have different
# offsets for the egress action, and UNBIND and BIND share info_blk1.
code += header[header.index("/* Descriptor Structure */"):header.index("struct mib_entry {")]
for source, decl in [(header, "enum FoeIpAct"), (header, "enum entry_cmp_flags"),
                     ((hnat / "hnat.c").read_text(), "struct hnat_mac_filter")]:
    start = source.index(decl + " {")
    code += source[start:source.index("\n};", start) + 3] + "\n"
code += header[header.index("#define IS_L2_BRIDGE("):header.index("#define IS_GMAC1_MODE ")]
code += '_Static_assert(sizeof(struct foe_entry) == PPE_ENTRY_SIZE, "NETSYS_V3 FOE size");\n'
for macro in ("IS_DSA_TAG_PROTO_8021Q", "IS_DSA_TAG_PROTO_MTK", "HNAT_GMAC_FP", "entry_hnat_is_bound"):
    code += next(line for line in header.splitlines() if line.startswith("#define " + macro + "(")) + "\n"
for file, names in [
    ("hnat.c", ["set_gmac_ppe_fwd", "hnat_match_mac", "hnat_entry_mac_match"]),
    ("hnat_stag.c", ["hnat_dsa_get_port"]),
    ("hnat_debugfs.c", ["hnat_get_ppe_hash", "__entry_delete", "hnat_print_count", "hnat_gdma_target", "hnat_stats_read"]),
    ("hnat.h", ["hnat_entry_output", "hnat_entry_vlan_fields"]),
    ("hnat_stag.c", ["hnat_dsa_fill_stag"]),
    ("hnat_nf_hook.c", ["hnat_get_mac", "hnat_ingress_matches", "hnat_flow_entry_match",
                        "ppe_fill_L2_info", "hnat_foe_entry_commit", "hnat_fill_entry_vlans",
                        "hnat_dsa_bridge_port", "hnat_dsa_bridge_path", "hnat_dsa_bridge_l4",
                        "hnat_prepare_dsa_bridge", "hnat_mxl_download", "hnat_matches_egress",
                        "foe_clear_gmac_bind_entries",
                        "foe_clear_ethdev_bind_entries",
                        "gmac_ppe_fwd_enable", "hnat_dsa_bridge_ok", "hnat_refresh_conduit",
                        "hnat_refresh_dsa", "hnat_board_dsa_user",
                        "hnat_dsa_event", "nf_hnat_netdevice_event"]),
    ("hnat_api.c", ["hnat_entry_set_vlan"]),
]:
    for name in names:
        code += function(file, name)
code += r"""
/* Exercise the high-priority callback on a direct DSA user, before any
 * lower-priority offload notifier can fail. VLAN rearm is tested separately.
 */
enum { SWITCHDEV_PORT_OBJ_ADD=10, SWITCHDEV_PORT_OBJ_DEL, SWITCHDEV_OBJ_ID_PORT_VLAN,
       SWITCHDEV_ATTR_ID_BRIDGE_VLAN_PROTOCOL, SWITCHDEV_ATTR_ID_PORT_VLAN_STATE };
struct switchdev_notifier_port_obj_info { struct switchdev_attr *obj; };
#define switchdev_notifier_info_to_dev(ptr) (info->attr->orig_dev)
#define hnat_mxl_device(dev) ((dev) && (dev)->dp->cpu_dp->conduit==eth.netdev[2])
#define hnat_mxl_quiesce() ((void)0)
#define schedule_work(work) ((void)0)
"""
code += function("hnat_nf_hook.c", "hnat_vlan_event")
code += r"""
#undef schedule_work
#undef hnat_mxl_quiesce
#undef hnat_mxl_device
#undef switchdev_notifier_info_to_dev
static void expect_event(bool blocked, int id) {
    struct mtk_mac *mac=eth.mac[2];
    int changes=flushed+(blocked!=mac->dsa_ppe_bypass);
    struct switchdev_attr attr={id};
    struct switchdev_notifier_port_attr_info event={&attr};
    if (id)
        hnat_dsa_event(NULL,SWITCHDEV_PORT_ATTR_SET,&event);
    else
        hnat_refresh_dsa();
    assert(mac->dsa_ppe_bypass==blocked && regs[2]==(blocked ? 0 : BITS_GDM_ALL_FRC_P_PPE2));
    hnat_refresh_dsa();
    assert(mac->dsa_ppe_bypass==blocked && !flushing && flushed==changes && generation==changes);
    /* Reapply the same GDMA routing used after an FE reset. */
    set_gmac_ppe_fwd(NR_GMAC1_PORT,1);
    set_gmac_ppe_fwd(NR_GMAC2_PORT,1);
    set_gmac_ppe_fwd(NR_GMAC3_PORT,1);
    assert(regs[0]==BITS_GDM_ALL_FRC_P_PPE && regs[1]==BITS_GDM_ALL_FRC_P_PPE1);
    assert(regs[2]==(blocked ? BITS_GDM_ALL_FRC_P_CPU_PDMA : BITS_GDM_ALL_FRC_P_PPE2));
    assert(hnat_get_mac(eth.netdev[2])==(blocked ? NULL : mac));
}
static void expect_path(bool blocked) { expect_event(blocked,0); }
static void notify(struct net_device *dev, unsigned event) {
    struct netdev_notifier_changeupper_info info={.dev=dev};
    nf_hnat_netdevice_event(NULL,event,&info);
}
static void check_namespace(struct net_device *dev) {
    /* Migration replays REGISTER after the namespace has changed. */
    dev->ns=1;
    notify(dev,NETDEV_REGISTER);
    assert(!hnat_dsa_bridge_ok(eth.netdev[2]));
    assert(eth.mac[2]->dsa_ppe_bypass && !regs[2]);
    dev->ns=0;
    notify(dev,NETDEV_REGISTER);
    assert(!eth.mac[2]->dsa_ppe_bypass && regs[2]==BITS_GDM_ALL_FRC_P_PPE2);
}
static struct foe_entry flow(int type, int src, int dest, u16 tag, u16 vlan) {
    struct foe_entry e={.bfib1={.vlan_layer=!!tag,.sp=src,.state=BIND}};
    e.bfib1.pkt_type=type==4 ? IPV4_HNAPT : type==6 ? IPV6_5T_ROUTE : L2_BRIDGE;
    if (type==6) {
        e.ipv6_5t_route.iblk2.dp=dest;
        e.ipv6_5t_route.sp_tag=tag;
        e.ipv6_5t_route.vlan1=vlan;
    } else {
        if (type==2) e.l2_bridge.iblk2.dp=dest;
        else e.ipv4_hnapt.iblk2.dp=dest;
        e.ipv4_hnapt.sp_tag=tag;
        e.ipv4_hnapt.vlan1=vlan;
    }
    return e;
}
static void check_ingress(struct net_device *user, int src) {
    struct hnat_accounting acct={501,5,7};
    struct foe_entry entry=flow(4,src,2,0,0);
    struct seq_file m={0};
    char want[96];
    observed=user;
    snprintf(want,sizeof(want),"bytes=501|packets=5|ka_dsa_port=%d|",user->dp->index);
    hnat_print_count(&m,&acct,&entry);
    assert(!strcmp(m.buf,want));
    for (int i=0;i<3;i++) {
        m.buf[0]=0;
        entry.bfib1.sp=i==0 ? (src==15 ? 1 : 15) : src;
        entry.bfib1.state=i==1 ? UNBIND : BIND;
        acct.iif=i==2 ? 8 : 7;
        hnat_print_count(&m,&acct,&entry);
        assert(!strcmp(m.buf,"bytes=501|packets=5|"));
    }
    observed=NULL;
}
static void check_link_loss(struct net_device *user) {
    static struct foe_entry slots[CFG_PPE_NUM][SLOTS];
    struct ops mtk={DSA_TAG_PROTO_MTK};
    struct dsa_port cpu={.tag_ops=&mtk,.conduit=eth.netdev[0]}, port={.cpu_dp=&cpu,.index=2};
    struct net_device lan={.user=true,.dp=&port,.flags=IFF_UP,.master=user->master};
    u16 target=dsa_tag_8021q_standalone_vid(user->dp);
    u16 sibling=target==3080 ? 3076 : target+1;
    int before=generation;
    eth.netdev[0]->dsa_ptr=&cpu;
    eth.netdev[0]->uppers[0].dev=&lan;
    lan.uppers[0].dev=user->master;
    memset(cache_clears,0,sizeof(cache_clears));
    for (int p=0;p<CFG_PPE_NUM;p++) {
        int type=2+2*p;
        struct foe_entry *e=hnat.foe_table_cpu[p]=slots[p];
        e[0]=flow(type,15,2,0,0);
        e[1]=flow(type,15,9,0,0);
        e[2]=flow(type,2,15,ETH_P_8021Q,target | (5<<13));
        e[3]=flow(type,2,15,ETH_P_8021Q,sibling);
        e[4]=flow(type,2,9,0,0);
        e[5]=flow(type,2,1,BIT(2),0);
        e[6]=flow(type,2,1,BIT(3),0);
        e[7]=flow(type,15,2,0,0); e[7].bfib1.state=UNBIND;
        e[8]=flow(type,2,2,0,0); e[8].bfib1.state=UNBIND;
        e[9]=flow(type,1,2,0,0);
        e[10]=flow(type,1,9,0,0);
        xlat_pending[p][0]=16; xlat_pending[p][7]=16; xlat_pending[p][8]=3;
        xlat_pending[p][9]=2;
    }
    user->carrier=true;
    user->stp=BR_STATE_FORWARDING;
    notify(user,NETDEV_CHANGE);
    assert(generation==before);
    /* Either MTK link loss retires shared ingress, only its own egress,
     * and no traffic on GDMA3. */
    port.index=user->dp->index % 2 ? 3 : 2;
    int lost=port.index==2 ? 5 : 6;
    int kept=port.index==2 ? 6 : 5;
    check_ingress(&lan,1);
    check_ingress(user,15);
    notify(&lan,NETDEV_CHANGE);
    for (int p=0;p<CFG_PPE_NUM;p++) {
        for (int i=0;i<7;i++)
            assert(slots[p][i].bfib1.state==(i==lost ? INVALID : BIND));
        assert(slots[p][9].bfib1.state==INVALID && slots[p][10].bfib1.state==INVALID);
        assert(!xlat_pending[p][9]);
        assert(xlat_pending[p][0]==16 && xlat_pending[p][7]==16);
        assert(xlat_pending[p][8]==3 && cache_clears[p]==1);
    }
    user->carrier=false;
    notify(user,NETDEV_CHANGE);
    assert(!flushing && generation==before+2 && !eth.mac[2]->dsa_ppe_bypass);
    for (int p=0;p<CFG_PPE_NUM;p++) {
        struct foe_entry *e=slots[p];
        assert(e[0].bfib1.state==INVALID && e[1].bfib1.state==INVALID);
        assert(e[2].bfib1.state==INVALID && e[3].bfib1.state==BIND);
        assert(e[4].bfib1.state==BIND && e[lost].bfib1.state==INVALID && e[kept].bfib1.state==BIND);
        assert(e[7].bfib1.state==UNBIND && e[8].bfib1.state==UNBIND);
        assert(!xlat_pending[p][0] && !xlat_pending[p][7]);
        assert(xlat_pending[p][8]==3 && cache_clears[p]==2);
    }
    eth.netdev[0]->dsa_ptr=NULL;
    eth.netdev[0]->uppers[0].dev=NULL;
}
/* These are the software bucket and revalidation rules, not a model of
 * the silicon comparator. Keep both ingress and tuple fixed across VIDs.
 */
static void check_vid_keys(struct foe_entry key) {
    unsigned saved=hnat.foe_etry_num;
    struct foe_entry other=key;
    u16 *first,*second,*tag;
    assert(!hnat_entry_vlan_fields(&key,&first,&second,&tag));
    *first=100;
    assert(!hnat_entry_vlan_fields(&other,&first,&second,&tag));
    *first=200;
    for (unsigned capacity=1024; capacity<=32768; capacity*=2) {
        hnat.foe_etry_num=capacity;
        assert(hnat_get_ppe_hash(&key)==hnat_get_ppe_hash(&other));
    }
    hnat.foe_etry_num=saved;
    assert(hnat_flow_entry_match(&key,&other));
    other.udib1.udp=!key.udib1.udp;
    assert(!hnat_flow_entry_match(&key,&other));
    other.udib1.udp=key.udib1.udp;
    if (IS_IPV4_HNAPT(&other)) other.ipv4_hnapt.dport++;
    else other.ipv6_5t_route.dport++;
    assert(!hnat_flow_entry_match(&key,&other));
}
static void check_bridge_pair(struct net_device *in, struct net_device *out, int src, int dst) {
    struct sk_buff skb={.sport=src,.mac_len=ETH_HLEN,.protocol=htons(ETH_P_IP),
        .eth={.h_source={2,17,34,51,68,1},.h_dest={6,85,102,119,136,2},.h_proto=htons(ETH_P_IP)}};
    struct dsa_switch ds={0};
    struct hnat_data data={MTK_HNAT_V3};
    struct net_device *br=in->master, other={.bridge=true};
    struct net_device *ends[]={in,out};
    struct net_bridge bridge={0};
    struct net_bridge_port ports[2]={0};
    struct flow_offload_hw_path path={0};
    struct hnat_mac_filter smac={.single=0x021122334401}, dmac={.single=0x065566778802};
    memcpy(path.eth_src,skb.eth.h_source,ETH_ALEN);
    memcpy(path.eth_dest,skb.eth.h_dest,ETH_ALEN);
    hnat.data=&data;
    hnat.fdb_notifier=true;
    packet_path=true;
    for (int i=0;i<2;i++) {
        struct net_device *d=ends[i];
        d->dev.of_node=htonl(d->dp->index);
        d->dp->ds=&ds;
        d->dp->bridge=d->carrier=true;
        d->br_flags=BR_LEARNING;
        d->stp=BR_STATE_FORWARDING;
        d->brport=&ports[i];
        ports[i]=(struct net_bridge_port){&bridge,BR_STATE_FORWARDING};
        bridge.entries[i]=(struct net_bridge_fdb_entry){&ports[i],BIT(BR_FDB_DYNAMIC_LEARNED)};
    }
    for (int type=4;type<=6;type+=2) for (int udp=0;udp<2;udp++) {
        struct foe_entry e=flow(type,src,dst,0,0);
        e.bfib1.udp=udp;
        e.bfib1.state=UNBIND;
        struct hnat_ipv4_hnapt *p=&e.ipv4_hnapt;
        if (type==4) {
            p->sip=p->new_sip=1; p->dip=p->new_dip=2;
            p->sport=p->new_sport=126; p->dport=p->new_dport=245;
        } else {
            e.ipv6_5t_route.ipv6_sip3=1; e.ipv6_5t_route.ipv6_dip3=2;
            e.ipv6_5t_route.sport=126; e.ipv6_5t_route.dport=245;
        }
        struct foe_entry key=e;
        check_vid_keys(key);
        e=ppe_fill_L2_info(e,&path);
        assert(hnat_ingress_matches(&skb,&key));
        key.udib1.sp=dst;
        assert(!hnat_ingress_matches(&skb,&key));
        key.udib1.sp=src;
        skb.protocol=skb.eth.h_proto=htons(type==4 ? ETH_P_IP : ETH_P_IPV6);
        e.bfib1.ttl=1;
        assert(hnat_dsa_bridge_path(&skb,in,out) && hnat_prepare_dsa_bridge(&key,&e));
        assert(!e.bfib1.ttl);
        if (type==4) {
            p->new_dip++;
            assert(!hnat_prepare_dsa_bridge(&key,&e));
            p->new_dip--;
            p->new_sport++;
            assert(!hnat_prepare_dsa_bridge(&key,&e));
            p->new_sport--;
        }
        key.udib1.udp=!udp;
        assert(!hnat_prepare_dsa_bridge(&key,&e));
        key.udib1.udp=udp;
        e.bfib1.pkt_type=IPV6_3T_ROUTE;
        assert(!hnat_prepare_dsa_bridge(&key,&e));
        e.bfib1.pkt_type=key.udib1.pkt_type;
        e.bfib1.psn=1;
        assert(!hnat_prepare_dsa_bridge(&key,&e));
        e.bfib1.psn=0;
        assert(hnat_dsa_fill_stag(out,&e,ntohs(skb.protocol),0)==out->dp->index);
        assert(e.bfib1.vlan_layer==1 && e.bfib1.vpm==(dst==1));
        u16 *vlan1,*vlan2,*tag;
        assert(!hnat_entry_vlan_fields(&e,&vlan1,&vlan2,&tag));
        assert(*tag==(dst==1 ? BIT(out->dp->index) : ETH_P_8021Q));
        assert(!*vlan2 && *vlan1==(dst==1 ? 0 : 3072+out->dp->index));
        assert(!hnat_prepare_dsa_bridge(&key,&e) && hnat_matches_egress(&e,dst,out->dp));
        assert(hnat_flow_entry_match(&key,&e));
        assert(!hnat_foe_entry_commit(&key,&e,BIND));
        assert(key.bfib1.state==BIND && hnat_matches_egress(&key,dst,out->dp));
        assert(hnat_entry_mac_match(&key,&smac,ENTRY_CMP_SRC));
        assert(!hnat_entry_mac_match(&key,&smac,ENTRY_CMP_DST));
        assert(hnat_entry_mac_match(&key,&dmac,ENTRY_CMP_DST));
        assert(!hnat_entry_mac_match(&key,&dmac,ENTRY_CMP_SRC));
        assert(key.bfib1.sp==src && !key.bfib1.ttl && key.bfib1.udp==udp);
        assert(((key.info_blk1>>14)&7)==1 && !!(key.info_blk1&BIT(18))==(dst==1));
        u32 action=type==4 ? key.ipv4_hnapt.info_blk2 : key.ipv6_5t_route.info_blk2;
        assert(((action>>9)&15)==dst);
    }
#define REJECT(field,val) do { __typeof__(field) save=(field); (field)=(val); \
    assert(!hnat_dsa_bridge_path(&skb,in,out)); (field)=save; } while (0)
    REJECT(hnat.fdb_notifier,false);
    REJECT(br->vlan,true);
    REJECT(out->master,&other);
    REJECT(skb.sport,dst);
    REJECT(skb.eth.h_dest[0],1);
    REJECT(skb.vlan,true);
    REJECT(skb.eth.h_proto,htons(ETH_P_PPP_SES));
    REJECT(skb.mac_len,ETH_HLEN+4);
    REJECT(skb.tops,1);
    REJECT(skb.cdrt,1);
    for (int i=0;i<2;i++) {
        struct net_device *d=ends[i];
        REJECT(d->dp->bridge,false);
        REJECT(d->dp->cpu_dp->tag_ops->proto,DSA_TAG_PROTO_8021Q);
        REJECT(d->dp->cpu_dp->conduit->mac->dsa_ppe_bypass,true);
        REJECT(d->detached,true);
        REJECT(d->brport,NULL);
        REJECT(bridge.entries[i].dst,&ports[1-i]);
        REJECT(bridge.entries[i].expired,true);
        REJECT(bridge.entries[i].flags,0);
        for (int flag=BR_FDB_ADDED_BY_EXT_LEARN;flag<=BR_FDB_LOCAL;flag++)
            REJECT(bridge.entries[i].flags,BIT(BR_FDB_DYNAMIC_LEARNED)|BIT(flag));
        REJECT(d->carrier,false);
        REJECT(d->flags,0);
        REJECT(d->br_flags,0);
        REJECT(d->br_flags,BR_LEARNING|BR_ISOLATED);
        REJECT(d->br_flags,BR_LEARNING|BR_PORT_LOCKED);
        for (int state=0;state<=4;state++)
            if (state!=BR_STATE_FORWARDING) REJECT(ports[i].state,state);
    }
#undef REJECT
    assert(hnat_dsa_bridge_path(&skb,in,out));
    packet_path=false;
    in->brport=out->brport=NULL;
    in->dp->ds=out->dp->ds=NULL;
    hnat.data=NULL;
}
static void check_download(struct net_device *out) {
    struct net_device *wan=eth.netdev[1], *conduit=eth.netdev[2];
    struct dsa_switch ds={0};
    struct net_bridge br={.vid=37};
    struct net_bridge_port port={&br,BR_STATE_FORWARDING};
    struct sk_buff skb={.sport=NR_GMAC2_PORT,.ppe=1,.skb_iif=7,.wan=true,.dev=out,
        .mac_len=ETH_HLEN,.local_vid=37,.eth.h_dest={2,0,0,0,0,2}};
    br.entries[1]=(struct net_bridge_fdb_entry){&port,BIT(BR_FDB_DYNAMIC_LEARNED)};
    out->brport=&port;
    out->br_flags=BR_LEARNING;
    out->dp->ds=&ds;
    observed=hnat.g_wandev=wan;
    wan->flags=IFF_UP;
    wan->carrier=packet_path=true;
    assert(!hnat_get_mac(conduit) && regs[1]==BITS_GDM_ALL_FRC_P_PPE1 && !regs[2]);
    for (int type=4;type<=6;type+=2) for (int udp=0;udp<2;udp++) {
        struct foe_entry key=flow(type,NR_GMAC2_PORT,NR_GMAC3_PORT,0,0);
        key.udib1.state=UNBIND;
        key.udib1.udp=udp;
        struct nf_conn ct={.confirmed=true};
        if (type==4) {
            key.ipv4_hnapt.sip=0xc0000201;
            key.ipv4_hnapt.dip=0xc6336402;
            key.ipv4_hnapt.sport=443;
            key.ipv4_hnapt.dport=51000;
            ct.tuples[0].src.l3num=AF_INET;
            ct.tuples[0].dst.protonum=udp ? IPPROTO_UDP : IPPROTO_TCP;
            ct.tuples[0].src.u3.ip=htonl(key.ipv4_hnapt.sip);
            ct.tuples[0].dst.u3.ip=htonl(key.ipv4_hnapt.dip);
            ct.tuples[0].src.u.all=htons(key.ipv4_hnapt.sport);
            ct.tuples[0].dst.u.all=htons(key.ipv4_hnapt.dport);
            skb.ct=&ct;
            skb.ctinfo=IP_CT_ESTABLISHED;
        } else {
            skb.ct=NULL;
        }
        struct foe_entry e=key;
        e.bfib1.ttl=1;
        skb.protocol=skb.eth.h_proto=htons(type==4 ? ETH_P_IP : ETH_P_IPV6);
        int len=udp ? sizeof(struct udphdr) : sizeof(struct tcphdr);
        skb.l4_offset=type==4 ? sizeof(skb.ip) : sizeof(skb.ip6);
        skb.ip.protocol=skb.ip6.nexthdr=udp ? IPPROTO_UDP : IPPROTO_TCP;
        skb.ip.ihl=5;
        skb.ip.tot_len=htons(sizeof(skb.ip)+len);
        skb.ip6.payload_len=htons(len);
        if (udp) skb.l4.udp.len=htons(len);
        else skb.l4.tcp.doff=5;
#define ALLOWED() hnat_mxl_download(&skb,out,conduit,&key,&e)
#define REJECT(field,val) do { __auto_type save=((void)0,(field)); (field)=(val); \
    assert(!ALLOWED()); (field)=save; } while (0)
        assert(ALLOWED());
        if (type==4) {
            REJECT(skb.ct,NULL);
            REJECT(ct.confirmed,false);
            REJECT(ct.dying,true);
            REJECT(ct.tmpl,true);
            REJECT(ct.tuples[0].src.l3num,AF_INET6);
            REJECT(ct.tuples[0].dst.protonum,udp ? IPPROTO_TCP : IPPROTO_UDP);
            REJECT(ct.tuples[0].src.u3.ip,htonl(1));
            REJECT(ct.tuples[0].dst.u3.ip,htonl(2));
            REJECT(ct.tuples[0].src.u.all,htons(444));
            REJECT(ct.tuples[0].dst.u.all,htons(51001));
            REJECT(e.ipv4_hnapt.dport,51001);
            REJECT(key.ipv4_hnapt.sip,1);
            /* SNAT replies use the reply tuple, inbound DNAT the original. */
            REJECT(skb.ctinfo,IP_CT_ESTABLISHED_REPLY);
            ct.tuples[1]=ct.tuples[0];
            ct.tuples[0].dst.u.all=htons(51001);
            skb.ctinfo=IP_CT_ESTABLISHED_REPLY;
            assert(ALLOWED());
        }
        REJECT(hnat.dual_dsa,false);
        REJECT(hnat.fdb_notifier,false);
        REJECT(hnat.mxl_blocked,true);
        REJECT(skb.l4_offset,0);
        if (type==4) REJECT(skb.ip.protocol,IPPROTO_ICMP);
        else REJECT(skb.ip6.nexthdr,IPPROTO_IPIP);
        if (udp) REJECT(skb.l4.udp.len,htons(4));
        REJECT(l4s_toggle,1);
        REJECT(conduit,eth.netdev[0]);
        REJECT(conduit->mac->dsa_ppe_bypass,false);
        for (int i=0;i<3;i++)
            REJECT(eth.mac[i]->ppe_idx,i==1 ? 0 : 1);
        REJECT(skb.ppe,2);
        REJECT(skb.sport,NR_GMAC1_PORT);
        REJECT(key.udib1.sp,NR_GMAC3_PORT);
        REJECT(hnat.g_wandev,conduit);
        REJECT(skb.wan,false);
        REJECT(skb.secpath,true);
        REJECT(skb.helper,true);
        REJECT(skb.skb_iif,8);
        REJECT(observed,out);
        REJECT(wan->uppers[0].dev,out);
        REJECT(wan->carrier,false);
        REJECT(skb.dev,wan);
        REJECT(skb.vlan,true);
        REJECT(skb.mac_len,ETH_HLEN+4);
        REJECT(skb.eth.h_proto,htons(ETH_P_8021Q));
        REJECT(skb.eth.h_dest[0],1);
        REJECT(skb.tops,1);
        REJECT(skb.cdrt,1);
        REJECT(skb.decap,true);
        REJECT(skb.decrypt,true);
        REJECT(e.bfib1.ttl,0);
        REJECT(e.bfib1.psn,1);
        REJECT(e.bfib1.rmt,1);
        REJECT(e.bfib1.vlan_layer,1);
        REJECT(key.udib1.udp,!udp);
        REJECT(key.udib1.pkt_type,IPV6_3T_ROUTE);
        REJECT(out->dp->bridge,false);
        REJECT(out->dp->cpu_dp->tag_ops->proto,DSA_TAG_PROTO_8021Q);
        REJECT(out->br_flags,BR_LEARNING|BR_ISOLATED);
        REJECT(out->brport,NULL);
        REJECT(skb.local_vid,38);
        REJECT(br.entries[1].expired,true);
        REJECT(br.entries[1].dst,NULL);
        assert(ALLOWED());
        assert(hnat_dsa_fill_stag(out,&e,ntohs(skb.protocol),0)==out->dp->index);
        assert(!ALLOWED() && e.bfib1.vlan_layer==1 && !e.bfib1.vpm && e.bfib1.ttl);
        u16 *vlan1,*vlan2,*tag;
        assert(!hnat_entry_vlan_fields(&e,&vlan1,&vlan2,&tag));
        assert(*tag==ETH_P_8021Q && *vlan1==3072+out->dp->index && !*vlan2);
        assert(hnat_matches_egress(&e,NR_GMAC3_PORT,out->dp));

        struct flow_offload_hw_path path={.num_vlans=1,.vlan_id={37},
                                           .vlan_proto={htons(ETH_P_8021Q)}};
        skb.vlan=true;
        skb.vlan_tci=37;
        skb.vlan_proto=htons(ETH_P_8021Q);
        assert(!hnat_fill_entry_vlans(&e,&path));
        assert(ALLOWED());
        REJECT(*tag,ETH_P_8021AD);
        REJECT(*vlan1,38);
        REJECT(*vlan2,1);
        REJECT(skb.vlan,false);
        REJECT(skb.vlan_proto,htons(ETH_P_8021AD));
        REJECT(skb.local_vid,38);
        REJECT(e.bfib1.vlan_layer,2);
        for (int i=0;i<5;i++) {
            const u16 invalid[]={0,3076,4095,37|4096,37|8192};
            skb.vlan_tci=*vlan1=invalid[i];
            assert(!ALLOWED());
        }
        skb.vlan_tci=*vlan1=37;
        assert(ALLOWED() && hnat_dsa_fill_stag(out,&e,ntohs(skb.protocol),0)==out->dp->index);
        assert(!ALLOWED() && e.bfib1.vlan_layer==2 && !e.bfib1.vpm && e.bfib1.ttl);
        assert(*tag==ETH_P_8021Q && *vlan1==3072+out->dp->index && *vlan2==37);
        assert(hnat_matches_egress(&e,NR_GMAC3_PORT,out->dp));
        skb.vlan=false;
#undef REJECT
#undef ALLOWED
    }
    packet_path=wan->carrier=false;
    wan->flags=0;
    observed=NULL;
    out->brport=NULL;
    out->dp->ds=NULL;
}
static void check_wan_port(struct net_device *user, int gmac)
{
    struct dsa_switch ds={0};
    struct net_device *conduit=user;
    struct hnat_data data={MTK_HNAT_V3};
    hnat.data=&data;
    int id=gmac==NR_GMAC1_PORT ? MTK_GMAC1_ID : MTK_GMAC3_ID;
    user->dp->ds=&ds;
    assert(hnat_dsa_get_port(&conduit)==user->dp->index && conduit==eth.netdev[id]);
    assert(hnat_get_mac(conduit)==eth.mac[id] && eth.mac[id]->ppe_idx==id);
    for (int type=4; type<=6; type+=2) for (int udp=0; udp<2; udp++) {
        struct foe_entry up=flow(type,gmac,NR_GMAC2_PORT,0,0);
        struct foe_entry down=flow(type,NR_GMAC2_PORT,gmac,0,0);
        struct sk_buff skb={.sport=gmac};
        up.bfib1.udp=down.bfib1.udp=udp;
        up.bfib1.ttl=down.bfib1.ttl=1;
        up.bfib1.state=down.bfib1.state=UNBIND;
        struct foe_entry a=up, b=down;
        assert(hnat_ingress_matches(&skb,&a) && !hnat_ingress_matches(&skb,&b));
        skb.sport=NR_GMAC2_PORT;
        assert(hnat_ingress_matches(&skb,&b) && !hnat_ingress_matches(&skb,&a));
        assert(hnat_dsa_fill_stag(user,&down,type==4 ? ETH_P_IP : ETH_P_IPV6,0)==user->dp->index);
        assert(hnat_flow_entry_match(&a,&up) && hnat_flow_entry_match(&b,&down));
        assert(!hnat_foe_entry_commit(&a,&up,BIND));
        assert(!hnat_foe_entry_commit(&b,&down,BIND));
        assert(a.bfib1.ttl && !a.bfib1.vlan_layer && hnat_entry_output(&a)==NR_GMAC2_PORT);
        assert(b.bfib1.ttl && b.bfib1.vlan_layer==1 && hnat_matches_egress(&b,gmac,user->dp));
        assert(b.bfib1.vpm==(gmac==NR_GMAC1_PORT));
    }
    user->dp->ds=NULL;
    hnat.data=NULL;
}
static void check_switches(struct net_device *rtl, struct net_device *br, struct net_device *other) {
    struct ops ops={DSA_TAG_PROTO_MTK};
    struct dsa_port cpu={.tag_ops=&ops,.conduit=eth.netdev[0]}, ports[2]={0};
    struct net_device users[2]={0};
    eth.netdev[0]->dsa_ptr=&cpu;
    for (int i=0;i<2;i++) {
        ports[i].cpu_dp=&cpu;
        ports[i].index=i+2;
        users[i].dp=&ports[i];
        users[i].user=users[i].carrier=true;
        users[i].flags=IFF_UP;
        users[i].stp=BR_STATE_FORWARDING;
        users[i].master=users[i].uppers[0].dev=br;
        eth.netdev[0]->uppers[i].dev=&users[i];
    }
    notify(users,NETDEV_UP);
    assert(regs[0]==BITS_GDM_ALL_FRC_P_PPE && regs[2]==BITS_GDM_ALL_FRC_P_PPE2);
    for (int m=0;m<2;m++) for (int r=0;r<5;r++) {
        check_bridge_pair(users+m,rtl+r,1,15);
        check_bridge_pair(rtl+r,users+m,15,1);
    }
    /* One independent bridge per conduit may still route via the WAN. */
    for (int m=0;m<2;m++)
        users[m].master=users[m].uppers[0].dev=other;
    notify(users,NETDEV_CHANGE);
    assert(hnat_dsa_bridge_ok(eth.netdev[0]) && hnat_dsa_bridge_ok(eth.netdev[2]));
    assert(regs[0]==BITS_GDM_ALL_FRC_P_PPE && regs[1]==BITS_GDM_ALL_FRC_P_PPE1 &&
           regs[2]==BITS_GDM_ALL_FRC_P_PPE2);
    for (int m=0;m<2;m++) check_wan_port(&users[m],NR_GMAC1_PORT);
    for (int r=0;r<5;r++) check_wan_port(&rtl[r],NR_GMAC3_PORT);
    for (int m=0;m<2;m++)
        users[m].master=users[m].uppers[0].dev=br;
    notify(users,NETDEV_CHANGE);
    puts("PASS: dual bridge routing eligibility and 56 WAN actions across seven ports");
    puts("PASS: VIDs 100 and 200 share the software IP bucket and tuple check");
    struct sk_buff pkt={.l4.tcp.doff=5};
    assert(hnat_dsa_bridge_l4(&pkt,IPPROTO_TCP,0,20));
    assert(!hnat_dsa_bridge_l4(&pkt,IPPROTO_TCP,1,20));
    assert(!hnat_dsa_bridge_l4(&pkt,IPPROTO_TCP,0,19));
    pkt.l4.tcp.doff=4;
    assert(!hnat_dsa_bridge_l4(&pkt,IPPROTO_TCP,0,20));
    pkt.l4.udp.len=htons(8);
    assert(hnat_dsa_bridge_l4(&pkt,IPPROTO_UDP,0,8));
    assert(!hnat_dsa_bridge_l4(&pkt,IPPROTO_UDP,0,9));
    pkt.l4.udp.len=htons(4);
    assert(!hnat_dsa_bridge_l4(&pkt,IPPROTO_UDP,0,4));
    assert(!hnat_dsa_bridge_l4(&pkt,IPPROTO_ICMP,0,8));
    struct switchdev_attr disable={.id=SWITCHDEV_ATTR_ID_PORT_BRIDGE_FLAGS,
        .orig_dev=users,.u.brport_flags.mask=BR_LEARNING};
    struct switchdev_notifier_port_attr_info event={&disable};
    struct foe_entry *bindings=hnat.foe_table_cpu[0];
    bindings[0]=flow(4,1,15,ETH_P_8021Q,3076);
    bindings[1]=flow(6,15,1,BIT(2),0);
    bindings[2]=flow(6,15,1,BIT(3),0);
    bindings[3]=flow(4,15,2,0,0);
    users->br_flags=0;
    hnat_vlan_event(NULL,SWITCHDEV_PORT_ATTR_SET,&event);
    assert(bindings[0].bfib1.state==INVALID && bindings[1].bfib1.state==INVALID);
    assert(bindings[2].bfib1.state==BIND && bindings[3].bfib1.state==BIND);
    int after_disable=flushed;
    hnat_dsa_event(NULL,SWITCHDEV_PORT_ATTR_SET,&event);
    assert(flushed==after_disable);
    users->br_flags=BR_LEARNING;

    /* A failed MXL switch operation can stop the chain here. The first
     * notifier must already have retired the old port in both directions.
     */
    disable.orig_dev=rtl;
    bindings[0]=flow(4,1,15,ETH_P_8021Q,3076);
    bindings[1]=flow(6,15,1,BIT(2),0);
    bindings[2]=flow(4,1,15,ETH_P_8021Q,3077);
    bindings[3]=flow(4,1,2,0,0);
    hnat_vlan_event(NULL,SWITCHDEV_PORT_ATTR_SET,&event);
    assert(bindings[0].bfib1.state==INVALID && bindings[1].bfib1.state==INVALID);
    assert(bindings[2].bfib1.state==BIND && bindings[3].bfib1.state==BIND);
    puts("PASS: 20 directed cross-switch paths, IPv4/IPv6 TCP/UDP, FDB, STP and DSA tags");
    for (int p=0;p<CFG_PPE_NUM;p++) {
        struct foe_entry *e=hnat.foe_table_cpu[p];
        e[0]=flow(4,1,2,0,0);
        e[1]=flow(6,2,1,BIT(2),0);
        e[2]=flow(4,15,2,0,0);
        e[3]=flow(6,2,15,ETH_P_8021Q,3076);
        e[4]=flow(4,2,9,0,0);
        e[5]=flow(4,1,15,ETH_P_8021Q,3078);
        e[6]=flow(6,15,1,BIT(3),0);
        xlat_pending[p][0]=2;
        xlat_pending[p][2]=16;
        cache_clears[p]=0;
    }
    users[1].master=users[1].uppers[0].dev=other;
    notify(&users[1],NETDEV_CHANGE);
    assert(eth.mac[0]->dsa_ppe_bypass && !regs[0]);
    assert(!eth.mac[2]->dsa_ppe_bypass && regs[2]==BITS_GDM_ALL_FRC_P_PPE2);
    struct seq_file stats={0};
    assert(!hnat_stats_read(&stats,NULL));
    assert(strstr(stats.buf,"hooks=1\nGDMA1=PDMA\nGDMA2=PPE1\nGDMA3=PPE2\nfdb_notifier=1\n"));
    assert(!strcmp(hnat_gdma_target(0x1003333),"PPE0"));
    assert(!strcmp(hnat_gdma_target(0xaaaa),"TDMA"));
    assert(!strcmp(hnat_gdma_target(0x7777),"DROP"));
    assert(!strcmp(hnat_gdma_target(0x3334),"OTHER"));
    for (int p=0;p<CFG_PPE_NUM;p++) {
        struct foe_entry *e=hnat.foe_table_cpu[p];
        assert(e[0].bfib1.state==INVALID && e[1].bfib1.state==INVALID);
        assert(e[5].bfib1.state==INVALID && e[6].bfib1.state==INVALID);
        assert(e[2].bfib1.state==BIND && e[3].bfib1.state==BIND && e[4].bfib1.state==BIND);
        assert(!xlat_pending[p][0] && xlat_pending[p][2]==16 && cache_clears[p]==1);
    }
    users[1].master=users[1].uppers[0].dev=br;
    users[1].br_flags=BR_ISOLATED;
    notify(&users[1],NETDEV_CHANGE);
    assert(!regs[0]);
    users[1].br_flags=0;
    users[1].stp=0;
    notify(&users[1],NETDEV_CHANGE);
    assert(!regs[0]);
    users[1].stp=BR_STATE_FORWARDING;
    notify(&users[1],NETDEV_CHANGE);
    assert(regs[0]==BITS_GDM_ALL_FRC_P_PPE);
    for (int p=0;p<CFG_PPE_NUM;p++)
        hnat.foe_table_cpu[p][0]=flow(4,1,2,0,0);
    rtl->br_flags=BR_PORT_LOCKED;
    notify(rtl,NETDEV_CHANGE);
    assert(!regs[2] && regs[0]==BITS_GDM_ALL_FRC_P_PPE);
    for (int p=0;p<CFG_PPE_NUM;p++) {
        struct foe_entry *e=hnat.foe_table_cpu[p];
        assert(e[0].bfib1.state==BIND && e[4].bfib1.state==BIND);
        assert(e[2].bfib1.state==INVALID && e[3].bfib1.state==INVALID);
        assert(!xlat_pending[p][2] && cache_clears[p]==2);
    }
    rtl->br_flags=0;
    br->vlan=true;
    notify(br,NETDEV_CHANGE);
    assert(!regs[0] && !regs[2] && regs[1]==BITS_GDM_ALL_FRC_P_PPE1);
    for (int i=0;i<5;i++)
        check_download(&rtl[i]);
    puts("PASS: WAN/PPE1 downloads to five MXL ports, IPv4/IPv6 TCP/UDP, access and tagged TX");
    br->vlan=false;
    hnat.dsa_filter_pending=true;
    notify(br,NETDEV_CHANGE);
    assert(!regs[0] && !regs[2]);
    hnat.dsa_filter_pending=false;
    notify(br,NETDEV_CHANGE);
    assert(regs[0]==BITS_GDM_ALL_FRC_P_PPE && regs[2]==BITS_GDM_ALL_FRC_P_PPE2);
    for (int p=0;p<CFG_PPE_NUM;p++) {
        struct foe_entry *e=hnat.foe_table_cpu[p];
        e[0]=flow(4,1,2,0,0);
        e[1]=flow(4,2,1,BIT(2),0);
        e[2]=flow(4,2,1,BIT(3),0);
        e[3]=flow(6,2,15,ETH_P_8021Q,3076);
    }
    notify(users,NETDEV_GOING_DOWN);
    users[0].flags=0;
    notify(users,NETDEV_DOWN);
    assert(regs[0]==BITS_GDM_ALL_FRC_P_PPE);
    for (int p=0;p<CFG_PPE_NUM;p++) {
        struct foe_entry *e=hnat.foe_table_cpu[p];
        assert(e[0].bfib1.state==INVALID && e[1].bfib1.state==INVALID);
        assert(e[2].bfib1.state==BIND && e[3].bfib1.state==BIND);
    }
    struct netdev_notifier_changeupper_info info={.dev=&users[1],.upper_dev=br};
    users[1].master=users[1].uppers[0].dev=NULL;
    nf_hnat_netdevice_event(NULL,NETDEV_CHANGEUPPER,&info);
    assert(!regs[0] && regs[2]==BITS_GDM_ALL_FRC_P_PPE2);
    for (int p=0;p<CFG_PPE_NUM;p++) {
        struct foe_entry *e=hnat.foe_table_cpu[p];
        assert(e[2].bfib1.state==INVALID && e[3].bfib1.state==BIND);
    }
    info.linking=true;
    users[1].master=users[1].uppers[0].dev=br;
    nf_hnat_netdevice_event(NULL,NETDEV_CHANGEUPPER,&info);
    assert(regs[0]==BITS_GDM_ALL_FRC_P_PPE && !flushing);
    hnat.dual_dsa=false;
    br->vlan=true;
    notify(br,NETDEV_CHANGE);
    assert(regs[0]==BITS_GDM_ALL_FRC_P_PPE && regs[2]==BITS_GDM_ALL_FRC_P_PPE2);
    br->vlan=false;
    hnat.dual_dsa=true;
    eth.netdev[0]->dsa_ptr=NULL;
    eth.netdev[0]->uppers[0].dev=eth.netdev[0]->uppers[1].dev=NULL;
}
int main(void) {
    struct ops ops={DSA_TAG_PROTO_MXL862_8021Q};
    struct dsa_port cpu={.tag_ops=&ops}, ports[5]={0};
    struct net_device dev[3]={0}, users[5]={0}, br={.bridge=true}, other={.bridge=true}, vlan={0};
    struct mtk_mac mac[3]={0};
    static struct foe_entry entries[CFG_PPE_NUM][SLOTS];
    for (int p=0;p<CFG_PPE_NUM;p++)
        hnat.foe_table_cpu[p]=entries[p];
    for (int i=0; i<3; i++) {
        eth.netdev[i]=&dev[i]; eth.mac[i]=dev[i].mac=&mac[i]; mac[i].ppe_idx=mac[i].id=i;
    }
    dev[2].dsa_ptr=&cpu;
    cpu.conduit=&dev[2];
    for (int p=0; p<5; p++) {
        ports[p].index=p+4; ports[p].cpu_dp=&cpu;
        users[p].dp=&ports[p];
        dev[2].uppers[p].dev=&users[p];
        users[p].user=true;
        users[p].master=users[p].uppers[0].dev=&br;
    }
    expect_path(true);
    for (int p=0;p<5;p++) {
        users[p].flags=IFF_UP;
        expect_path(false);
        users[p].master=users[p].uppers[0].dev=NULL;
        expect_path(true);
        users[p].master=users[p].uppers[0].dev=&br;
        expect_path(false);
    }
    br.vlan=true; expect_event(true,SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING);
    br.vlan=false; expect_event(false,SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING);
    br.uppers[0].dev=&vlan; expect_path(true);
    br.uppers[0].dev=NULL; expect_path(false);
    users[4].master=users[4].uppers[0].dev=&other; expect_path(true);
    users[4].master=users[4].uppers[0].dev=&br; expect_path(false);
    users[0].uppers[1].dev=&vlan; expect_path(true);
    users[0].uppers[1].dev=NULL; expect_path(false);
    users[4].br_flags=BR_ISOLATED; expect_event(true,SWITCHDEV_ATTR_ID_PORT_BRIDGE_FLAGS);
    users[4].br_flags=0; expect_event(false,SWITCHDEV_ATTR_ID_PORT_BRIDGE_FLAGS);
    users[3].br_flags=BR_PORT_LOCKED; expect_path(true);
    users[3].br_flags=0; expect_path(false);
    users[2].carrier=true;
    for (int i=0; i<=4; i++) {
        users[2].stp=i;
        expect_event(i!=BR_STATE_FORWARDING,SWITCHDEV_ATTR_ID_PORT_STP_STATE);
    }
    users[2].carrier=false; expect_path(false);
    users[2].detached=true; expect_path(true);
    users[2].detached=false; expect_path(false);
    dev[2].uppers[5].dev=&vlan; expect_path(true);
    dev[2].uppers[5].dev=NULL; expect_path(false);
    check_namespace(&dev[2]);
    check_namespace(&users[1]);
    users[4].flags=0;
    check_namespace(&users[4]);
    users[4].flags=IFF_UP;
    for (int p=0;p<5;p++)
        check_link_loss(&users[p]);
    check_switches(&users[0],&br,&other);
    for (int type=2;type<=6;type+=2) {
        struct vlan_data req={100,0};
        struct foe_entry e=flow(type,1,15,ETH_P_8021Q,3078);
        u16 *vlan1,*vlan2,*tag;
        assert(!hnat_entry_vlan_fields(&e,&vlan1,&vlan2,&tag));
        assert(hnat_entry_set_vlan(&e,&req)==HNAT_FAIL);
        assert(*vlan1==3078 && e.bfib1.vlan_layer==1);
        e=flow(type,1,NR_GMAC2_PORT,ETH_P_8021Q,3078);
        assert(hnat_entry_set_vlan(&e,&req)==HNAT_SUCCESS && *vlan1==100);
    }
    ops.proto=0; dev[2].rtl=true;
    set_gmac_ppe_fwd(NR_GMAC3_PORT,1);
    assert(!regs[2] && !hnat_get_mac(&dev[2]));
    printf("PASS: dual DSA, %d scoped flushes, netns, link loss, FE restore and protected FOE tags\n",flushed);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "hnat_mxl"
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-O2", "-fsanitize=undefined",
                    "-fno-sanitize-recover=all", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    subprocess.run([exe], check=True)

# The debugfs dump applies ntohs() to the TPID or MTK port mask.
decoder = Path(__file__).resolve().parents[1] / "scripts/hnat-25.12.awk"
samples = []
expected = []
for p in range(1, 8):
    vid = 3073 + p if p >= 3 else 0
    tag = 0x0081 if vid else (1 << (p + 9))
    dest = 15 if vid else 1
    name = "sfp" if p == 7 else f"lan{p}"
    samples.append(f"bytes=501|packets=5|addr=0x0|ppe=1|index={p}|state=BIND|type=IPV6_5T_ROUTE|"
                   f"SIP=omitted|smac=omitted|sp_tag=0x{tag:04x}|info1=0x52004200|"
                   f"info2=0x{dest << 9:x}|vlan1={vid}|vlan2=0")
    expected.append(f"1 {p} IPV6_5T_ROUTE WAN {name} 1 0 5 501")
samples.extend([
    "addr=0x0|ppe=2|index=8|state=BIND|type=IPV4_HNAPT|info1=0x10020f00|info2=0x400",
    "addr=0x0|ppe=2|index=9|state=BIND|type=IPV4_HNAPT|info1=0x10000f00|info2=0x1200",
    samples[-1].replace("state=BIND", "state=UNBIND"),
])
expected.extend(["2 8 IPV4_HNAPT GDMA3 WAN 0 1 - -", "2 9 IPV4_HNAPT GDMA3 WDMA1 0 0 - -"])
for p in range(2, 9):
    ppe, src = (0, 1) if p < 4 else (2, 15)
    name = "sfp" if p == 8 else f"lan{p-1}"
    samples.append(f"bytes=501|packets=5|ka_dsa_port={p}|addr=0x0|ppe={ppe}|index={p+10}|"
                   f"state=BIND|type=IPV4_HNAPT|SIP=omitted|info1=0x20000{src:x}00|info2=0x400")
    expected.append(f"{ppe} {p+10} IPV4_HNAPT GDMA{ppe+1}/{name} WAN 0 0 5 501")
samples.append(samples[-1].replace("ka_dsa_port=8", "ka_dsa_port=2").replace("index=18", "index=19"))
expected.append("2 19 IPV4_HNAPT GDMA3 WAN 0 0 5 501")
commands = [["awk"]]
if os.environ.get("ROOTFS"):
    root = Path(os.environ["ROOTFS"]).resolve()
    commands.append(["qemu-aarch64-static", "-L", root, root / "bin/busybox", "awk"])
for cmd in commands:
    rows = subprocess.check_output([*cmd, "-f", decoder], input="\n".join(samples) + "\n", text=True)
    assert rows.splitlines()[1:] == expected, rows
    with tempfile.TemporaryDirectory() as tmp:
        start, end = Path(tmp) / "start", Path(tmp) / "end"
        base = [s.replace("SIP=omitted", "SIP=omitted(sp=1)->DIP=omitted(dp=2)") for s in samples]
        start.write_text("\n".join(base) + "\n")
        changed = [s.replace("501|packets=5", "2501|packets=15").replace("4200|", "4217|")
                   for s in base]
        changed[0] = changed[0].replace("dp=2", "dp=3")
        changed[1] = changed[1].replace("packets=15", "packets=1")
        changed[2] = changed[2].replace("vlan1=3076", "vlan1=3080")
        changed[3] = changed[3].replace("state=BIND", "state=UNBIND")
        changed[4] = base[4]
        changed[5] = changed[5].replace("index=6", "index=60")
        # Reattribution on the same shared GMAC must not combine samples.
        changed[-2] = changed[-2].replace("ka_dsa_port=8", "ka_dsa_port=4")
        end.write_text("\n".join(reversed(changed)) + "\n")
        rows = subprocess.check_output([*cmd, "-f", decoder, start, end], text=True)
        deltas = [row.replace("5 501", "10 2000") for row in reversed(expected)
                  if " WAN 0 0 " in row and "GDMA3/sfp" not in row]
        assert rows.splitlines()[1:] == deltas + ["1 7 IPV6_5T_ROUTE WAN sfp 1 0 10 2000"], rows
        totals = [*cmd, "-v", "ports=1", "-f", decoder]
        assert subprocess.run([*totals, start], capture_output=True).returncode == 2
        # Two WAN flows on LAN3 plus an active WDMA flow that must not be counted.
        extra = [base[12].replace("index=14", "index=20"),
                 base[12].replace("index=14", "index=21").replace("info2=0x400", "info2=0x1200")]
        start.write_text("\n".join(base + extra) + "\n")
        end.write_text("\n".join(s.replace("501|packets=5", "2501|packets=15")
                                 for s in reversed(base + extra)) + "\n")
        rows = subprocess.check_output([*totals, start, end], text=True).splitlines()
        assert rows[1:] == [f"{name} " + ("20 4000" if name == "lan3" else "10 2000") + " 10 2000"
                            for name in ("lan1", "lan2", "lan3", "lan4", "lan5", "lan6", "sfp")] + [
                                "GDMA1 0 0 0 0", "GDMA3 10 2000 0 0"], rows
        wan = rows
        cross = [*cmd, "-v", "cross=1", "-f", decoder]
        assert subprocess.run([*cross, start], capture_output=True).returncode == 2
        assert subprocess.run([*cmd, "-v", "ports=1", "-v", "cross=1", "-f", decoder,
                               start, end], capture_output=True).returncode == 2
        # The IPv4 BIND dump includes the rewritten tuple even for bridging.
        v4 = "192.0.2.1(sp=1)->DIP=192.0.2.2(dp=2)=>NSIP=192.0.2.1(sp=1)->NDIP=192.0.2.2(dp=2)"
        v6 = "20010db8:00000000:00000000:00000001(sp=1)->DIP=20010db8:00000000:00000000:00000002(dp=2)"
        bridges = []
        for i, sample in enumerate(samples[:7]):
            ppe, action = (2, 0x20144f00) if i < 2 else (0, 0x20104100)
            for version, protocol, tuple_, flags in (("IPV4_HNAPT", 6, v4, 0),
                                                      ("IPV6_5T_ROUTE", 17, v6, 0x42800000)):
                bridges.append(sample.replace("ppe=1", f"ppe={ppe}")
                               .replace(f"index={i+1}|", f"index={100+len(bridges)}|")
                               .replace("IPV6_5T_ROUTE|SIP=omitted", f"{version}|prot={protocol}|SIP={tuple_}")
                               .replace("0x52004200", f"0x{action | flags:x}"))
        # Reject routed, translated, multicast, PPPoE and ambiguous egress actions.
        invalid_cross = [
            bridges[0].replace("ppe=2", "ppe=1"), bridges[4].replace("ppe=0", "ppe=2"),
            bridges[0].replace("0x0400", "0x0c00"), bridges[0].replace("0x0400", "0x0401"),
            bridges[0].replace("0x20144f00", "0x20104f00"), bridges[0].replace("NDIP=192.0.2.2", "NDIP=192.0.2.3"),
            bridges[4].replace("3076", "3082"), bridges[4].replace("3076", "3076x"),
            bridges[4].replace("0x0081", "0x8100"), bridges[4].replace("0x1e00", "0x3e00"),
            bridges[4].replace("0x20104100", "0x20104f00"), bridges[5].replace("IPV6_5T_ROUTE", "IPV6_HNAPT"),
        ] + [bridges[4].replace("0x20104100", hex(0x20104100 ^ flag))
             for flag in (1 << 22, 1 << 18, 1 << 17, 1 << 14, 1 << 12)]
        mixed = base + extra + bridges + [s.replace("index=10", f"index={i+30}")
                                          for i, s in enumerate(invalid_cross)]
        start.write_text("\n".join(mixed) + "\n")
        end.write_text("\n".join(s.replace("501|packets=5", "2501|packets=15")
                                 .replace("addr=0x0|ppe=2|index=100|", "ka_dsa_port=8|addr=0x0|ppe=2|index=100|")
                                 for s in reversed(mixed)) + "\n")
        assert subprocess.check_output([*totals, start, end], text=True).splitlines() == wan
        rows = subprocess.check_output([*cross, start, end], text=True).splitlines()
        assert rows == ["ingress egress port delta_packets delta_bytes",
                        "GDMA3 GDMA1 lan1 20 4000", "GDMA3 GDMA1 lan2 20 4000",
                        *[f"GDMA1 GDMA3 {name} 20 4000" for name in ("lan3", "lan4", "lan5", "lan6", "sfp")]], rows
        pairs = [*cmd, "-v", "pairs=1", "-f", decoder]
        assert subprocess.run([*pairs, start], capture_output=True).returncode == 2

        def paired(*entries, change=None):
            start.write_text("\n".join(entries) + "\n")
            after = start.read_text().replace("501|packets=5", "2501|packets=15")
            end.write_text(after.replace(*change) if change else after)
            return subprocess.check_output([*pairs, start, end], text=True).splitlines()[1:]

        left, right = "02:00:00:00:00:01", "02:00:00:00:00:02"
        for i, family in enumerate(("IPV4_HNAPT 6", "IPV6_5T_ROUTE 17")):
            forward = (bridges[12+i].replace("smac=omitted", f"smac={left}->dmac={right}")
                       .replace("addr=0x0", "ka_dsa_port=2|addr=0x0"))
            reverse = (bridges[i].replace("smac=omitted", f"smac={right}->dmac={left}")
                       .replace("addr=0x0", "ka_dsa_port=8|addr=0x0")
                       .replace("1(sp=1)", "2(sp=2)").replace("2(dp=2)", "1(dp=1)"))
            match = f"lan1 sfp {family} consistent 10 2000 10 2000"
            unknown = [match.replace("consistent", "inconclusive")]
            assert paired(forward, reverse) == [match]
            assert paired(forward.replace("ka_dsa_port=2|", ""), reverse) == unknown
            assert paired(forward.replace("ka_dsa_port=2", "ka_dsa_port=3"), reverse) == unknown
            assert paired(forward, reverse, change=("ka_dsa_port=8", "ka_dsa_port=7")) == unknown
            assert not paired(forward, reverse.replace("ppe=2", "ppe=1"))
            assert not paired(forward, reverse.replace("dp=1", "dp=3"))
            assert not paired(forward, reverse.replace(left, right))
            assert not paired(forward, reverse, change=("index=11", "index=21"))
            assert not paired(forward, reverse, forward.replace("index=11", "index=21"))

        downloads = [*cmd, "-v", "downloads=1"]
        assert subprocess.run([*downloads, "-f", decoder, start], capture_output=True).returncode == 2
        for mode in ("ports", "cross", "pairs"):
            assert subprocess.run([*downloads, "-v", f"{mode}=1", "-f", decoder, start, end],
                                  capture_output=True).returncode == 2

        # Routed IPv4 may rewrite the destination. Each MXL port has one directed tag.
        routed, wanted = [], []
        nat = v4.replace("NDIP=192.0.2.2", "NDIP=192.0.2.3")
        for vid, name in enumerate(("lan3", "lan4", "lan5", "lan6", "sfp"), 3076):
            for family, tuple_, info in (("IPV4_HNAPT", nat, 0x20504200), ("IPV6_5T_ROUTE", v6, 0x22d04200)):
                for protocol, udp in ((6, 0), (17, 1 << 30)):
                    slot = 200 + len(routed)
                    routed.append(f"bytes=501|packets=5|addr=0x0|ppe=1|index={slot}|state=BIND|type={family}|"
                                  f"prot={protocol}|SIP={tuple_}|smac={left}->dmac={right}|sp_tag=0x0081|"
                                  f"info1={info | udp:#x}|info2=0x1e00|vlan1={vid}|vlan2=0|dscp=0")
                    wanted.append(f"1 {slot} {family} {protocol} GDMA2 GDMA3 {name} 10 2000 -")
        # Give each bad action its own slot so duplicate rejection cannot mask a false positive.
        faults = [
            ("ppe=1", "ppe=2"), ("prot=6", "prot=1"), ("IPV4_HNAPT", "IPV4_HNAT"),
            ("0x0081", "0x8100"), ("3076", "3081"), ("3076", "3076x"), ("vlan2=0", "vlan2=1"),
            ("0x20504200", "0x20508200"), ("state=BIND", "state=UNBIND"),
            ("0x1e00", "0x200"), ("0x1e00", "0x3e00"), ("0x1e00", "0x81e00"),
            (f"SIP={nat}|", ""), (f"smac={left}->dmac={right}|", ""), (right, "01:00:00:00:00:02"),
            ("dscp=0", "dscp=1"), ("ppe=1", "ppe=1|ppe=1"), ("ppe=1", "ka_dsa_port=4|ppe=1"),
        ] + [("0x20504200", hex(0x20504200 ^ (1 << bit)))
             for bit in (8, 12, 14, 15, 17, 18, 21, 22, 23, 28, 30, 31)]
        invalid = [routed[0].replace("index=200", f"index={i}").replace(old, new)
                   for i, (old, new) in enumerate(faults, 300)]
        duplicate = routed[0].replace("index=200", "index=400")
        reused = routed[0].replace("index=200", "index=401")
        entries = mixed + routed + invalid + [duplicate]
        start.write_text("\n".join(entries + [duplicate, reused]) + "\n")
        entries.append(reused.replace("dp=2", "dp=3"))
        end.write_text("\n".join(s.replace("501|packets=5", "2501|packets=15").replace("4200|", "4217|")
                                 for s in reversed(entries)) + "\n")
        rows = subprocess.check_output([*downloads, "-f", decoder, start, end], text=True).splitlines()
        assert rows[0] == "ppe slot type prot ingress egress port delta_packets delta_bytes customer_vid", rows
        assert sorted(rows[1:]) == wanted, rows
        for invalid in ("0", "61", "2.5"):
            p = subprocess.run([*cmd, "-v", f"interval={invalid}", "-f", decoder, start],
                               capture_output=True, text=True)
            assert p.returncode == 2 and not p.stdout
print("PASS: HNAT decoder, seven DSA inputs and outputs, WAN and cross-switch deltas, routed MXL downloads, reversed flow pairs, PPPoE, WDMA and slot reuse")
