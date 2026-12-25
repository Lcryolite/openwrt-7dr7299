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
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <arpa/inet.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define CONFIG_NET_DSA 1
#define CONFIG_MEDIATEK_NETSYS_V3 1
#define CONFIG_NET_DSA_TAG_MXL862_8021Q 1
#define IS_ENABLED(c) (c)
#define __iomem
#define guard(x) ignore_guard
#define ignore_guard(...) ((void)0)
#define scoped_guard(...) if (true)
#define ASSERT_RTNL() ((void)0)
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
#define br_port_get_stp_state(d) ((d)->stp)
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
enum { BR_ISOLATED=1, BR_PORT_LOCKED=2, IFF_UP=1 };
enum dsa_tag_protocol { DSA_TAG_PROTO_MXL862_8021Q=10,
       DSA_TAG_PROTO_MTK, DSA_TAG_PROTO_8021Q };
struct mtk_mac { bool dsa_ppe_bypass; int ppe_idx,id; };
struct list_head { struct net_device *dev; };
struct ops { enum dsa_tag_protocol proto; };
struct dsa_port {
    struct ops *tag_ops;
    struct dsa_port *cpu_dp;
    struct net_device *conduit;
    int index;
};
struct net_device {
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
    bool dual_dsa;
    void *fe_base;
    struct foe_entry *foe_table_cpu[CFG_PPE_NUM];
    unsigned foe_etry_num;
    struct net_device *g_ppdev,*g_wandev;
    char wan[16];
};
struct notifier_block { int unused; };
struct switchdev_attr { int id; };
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
#define ETH_P_8021Q 0x8100
#define VLAN_VID_MASK 4095
#define HNAT_STAG_TPID_MASK 768
#define HNAT_STAG_TPID_8021Q 256
#define vid_is_dsa_8021q(v) (((v)&3072)==3072)
#define eth_type_vlan(t) ((t)==htons(ETH_P_8021Q))
#define IS_IPV4_GRP(e) ((e)->type==4)
#define IS_IPV6_GRP(e) ((e)->type==6)
#define IS_L2_BRIDGE(e) ((e)->type==2)
struct packet { struct { int dp; } iblk2; u16 vlan1,vlan2,sp_tag; };
struct foe_entry {
    int type;
    struct { int vlan_layer,sp,state,time_stamp; } bfib1;
    union { struct packet ipv4_hnapt,ipv6_5t_route,l2_bridge; };
};
enum { HNAT_FAIL=-1, HNAT_SUCCESS, HNAT_ALREADY_SET };
struct vlan_data { u16 vlan1,vlan2; };
static u8 xlat_pending[CFG_PPE_NUM][SLOTS];
static int cache_clears[CFG_PPE_NUM];
static void hnat_cache_clr(unsigned ppe) { assert(flushing); cache_clears[ppe]++; }
#define dma_wmb() ((void)0)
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
for macro in ("IS_DSA_TAG_PROTO_8021Q", "IS_DSA_TAG_PROTO_MTK", "HNAT_GMAC_FP", "entry_hnat_is_bound"):
    code += next(line for line in header.splitlines() if line.startswith("#define " + macro + "(")) + "\n"
for file, names in [
    ("hnat.c", ["set_gmac_ppe_fwd"]),
    ("hnat_stag.c", ["hnat_dsa_get_port"]),
    ("hnat_debugfs.c", ["__entry_delete", "hnat_print_count", "hnat_gdma_target", "hnat_stats_read"]),
    ("hnat.h", ["hnat_entry_output", "hnat_entry_vlan_fields"]),
    ("hnat_nf_hook.c", ["hnat_get_mac", "hnat_matches_egress", "foe_clear_gmac_bind_entries",
                        "foe_clear_ethdev_bind_entries",
                        "gmac_ppe_fwd_enable", "hnat_dsa_bridge_ok", "hnat_refresh_conduit",
                        "hnat_refresh_dsa", "hnat_board_dsa_user",
                        "hnat_dsa_event", "nf_hnat_netdevice_event"]),
    ("hnat_api.c", ["hnat_entry_set_vlan"]),
]:
    for name in names:
        code += function(file, name)
code += r"""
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
    return (struct foe_entry){.type=type,.bfib1={.vlan_layer=!!tag,.sp=src,.state=BIND},
        .ipv4_hnapt={.iblk2.dp=dest,.sp_tag=tag,.vlan1=vlan}};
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
    assert(strstr(stats.buf,"hooks=1\nGDMA1=PDMA\nGDMA2=PPE1\nGDMA3=PPE2\n"));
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
    br->vlan=false;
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
        struct foe_entry e={.type=type,.bfib1.vlan_layer=1,
             .ipv4_hnapt={.iblk2.dp=15,.vlan1=3078,.sp_tag=ETH_P_8021Q}};
        assert(hnat_entry_set_vlan(&e,&req)==HNAT_FAIL);
        assert(e.ipv4_hnapt.vlan1==3078 && e.bfib1.vlan_layer==1);
        e.ipv4_hnapt.iblk2.dp=NR_GMAC2_PORT;
        assert(hnat_entry_set_vlan(&e,&req)==HNAT_SUCCESS && e.ipv4_hnapt.vlan1==100);
    }
    ops.proto=0; dev[2].rtl=true;
    set_gmac_ppe_fwd(NR_GMAC3_PORT,1);
    assert(!regs[2] && !hnat_get_mac(&dev[2]));
    printf("PASS: dual DSA, %d scoped flushes, netns, link loss, FE restore and protected FOE tags\n",flushed);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "hnat_mxl"
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-O2", "-x", "c", "-", "-o", exe],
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
        for invalid in ("0", "61", "2.5"):
            p = subprocess.run([*cmd, "-v", f"interval={invalid}", "-f", decoder, start],
                               capture_output=True, text=True)
            assert p.returncode == 2 and not p.stdout
print("PASS: HNAT decoder, seven DSA inputs and outputs, PPPoE, WDMA, counter deltas and slot reuse")
