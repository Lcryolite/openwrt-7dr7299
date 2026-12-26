#!/usr/bin/env python3
"""Exercise native MXL862 and RTL8372N service tags in a prepared Linux tree."""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

linux = Path(sys.argv[1])
dsa = linux / "net/dsa"
mtk = linux / "drivers/net/ethernet/mediatek"
vlan = linux / "include/linux/if_vlan.h"
tagger = dsa / "tag_mxl862xx_8021q.c"
generic = dsa / "tag_8021q.c"


def function(path, name):
    src = path.read_text()
    start = re.search(rf"^[\w *]+\b{name}\([^;{{}}]*\)\n{{", src, re.M).start()
    return src[start:src.index("\n}", start) + 2]


def defines(path, prefix):
    src = path.read_text().replace("\\\n", "")
    return "\n".join(line for line in src.splitlines() if line.startswith("#define " + prefix))


code = r"""
#include <assert.h>
#include <errno.h>
#include <linux/if_ether.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint64_t u64;
typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;
#define htons(x) (__BYTE_ORDER__ == __ORDER_BIG_ENDIAN__ ? (x) : __builtin_bswap16(x))
#define ntohs(x) htons(x)
#define cpu_to_be16(x) htons(x)
static const u8 eth_reserved_addr_base[ETH_ALEN] __attribute__((aligned(2)))={1,0x80,0xc2,0,0,0};
#define fls64(x) ((x) ? 64 - __builtin_clzll(x) : 0)
#define BIT(i) (1U << (i))
#define GENMASK(h,l) ((BIT((h)+1) - 1) & ~(BIT(l) - 1))
#define likely(x) (x)
#define unlikely(x) (x)
#define WARN_ONCE(x,...) (x)
#define IS_ENABLED(x) (x)
#define CONFIG_NET_DSA 1
#define ETH_TLEN 2
#define VLAN_HLEN 4
#define VLAN_ETH_HLEN 18
#define VLAN_VID_MASK 0xfff
#define VLAN_PRIO_MASK 0xe000
#define VLAN_PRIO_SHIFT 13
enum { DSA_TAG_PROTO_RTL8_4, DSA_TAG_PROTO_MTK, DSA_TAG_PROTO_MXL862_8021Q };
struct vlan_hdr { u16 h_vlan_TCI, h_vlan_encapsulated_proto; };
struct vlan_ethhdr { u8 addrs[12]; u16 h_vlan_proto, h_vlan_TCI, h_vlan_encapsulated_proto; };
struct dsa_device_ops { int proto; };
struct device { const char *of_node; };
#define of_device_is_compatible(node,compat) (!strcmp(node,compat))
struct dsa_switch { int index; struct dsa_port *start, *end; struct device *dev; void *tagger_data; };
#define dsa_switch_for_each_user_port(p,s) for ((p)=(s)->start;(p)<(s)->end;(p)++)
#define WRITE_ONCE(k,v) ((k)=(v))
struct dsa_port { int index; struct dsa_switch *ds; struct dsa_device_ops *tag_ops; void *bridge; };
struct mtk_soc_data { int num_tx_queues; };
struct mtk_eth { struct mtk_soc_data *soc; struct net_device *netdev[3]; int dsa_queue_count; };
struct mtk_mac { int id, dsa_queue_base, dsa_port_rank[16]; struct mtk_eth *hw; };
struct net_device { struct dsa_port *dsa_ptr; struct mtk_mac mac; unsigned int num_tx_queues; bool detached; };
#define netif_device_present(d) (!(d)->detached)
struct sk_buff {
    u8 *data, *mac_header;
    struct net_device *dev;
    u16 protocol, vlan_tci, vlan_proto;
    unsigned int len, queue, priority, mark;
    bool vlan, offload_fwd_mark, freed;
    int fail_push;
};
static struct net_device ports[16], conduit;
#define dsa_user_to_port(d) ((d)->dsa_ptr)
#define dsa_conduit_find_user(dev,sw,p) ((dev)==&conduit && (sw)==(dev)->dsa_ptr->ds->index && \
        (p)>=0 && (p)<16 && ports[p].dsa_ptr && ports[p].dsa_ptr->ds==(dev)->dsa_ptr->ds ? &ports[p] : NULL)
#define dev_warn_ratelimited(...) ((void)0)
#define netdev_priv(d) (&(d)->mac)
#define netdev_uses_dsa(d) ((d)->dsa_ptr != NULL)
#define netdev_txq_to_tc(d,q) (q)
#define skb_get_queue_mapping(s) ((s)->queue)
#define skb_set_queue_mapping(s,q) ((s)->queue=(q))
#define pskb_may_pull(s,n) ((s)->len >= (n))
#define skb_cow_head(s,n) (--(s)->fail_push==0 ? -ENOMEM : 0)
#define skb_mac_header(s) ((s)->mac_header)
#define skb_mac_header_was_set(s) ((s)->mac_header != NULL)
#define eth_hdr(s) ((struct ethhdr *)skb_mac_header(s))
#define skb_ensure_writable(s,n) (pskb_may_pull(s,n) ? 0 : -ENOMEM)
#define skb_postpull_rcsum(s,p,n) ((void)0)
#define skb_network_offset(s) ETH_HLEN
#define skb_set_network_header(s,n) ((void)0)
#define skb_reset_mac_len(s) ((void)0)
#define eth_proto_is_802_3(proto) (ntohs(proto) >= ETH_P_802_3_MIN)
#define eth_type_vlan(p) ((p)==htons(ETH_P_8021Q) || (p)==htons(ETH_P_8021AD))
#define skb_vlan_tag_present(s) ((s)->vlan)
#define skb_vlan_tag_get(s) ((s)->vlan_tci)
#define __vlan_hwaccel_clear_tag(s) ((s)->vlan=false)
#define __vlan_hwaccel_put_tag(s,p,t) do { (s)->vlan=true; (s)->vlan_proto=(p); (s)->vlan_tci=(t); } while (0)
#define dev_kfree_skb_any(s) ((s)->freed=true)
#define skb_push_rcsum skb_push
#define skb_pull_rcsum __skb_pull
static u8 *skb_push(struct sk_buff *s, int n) { s->len+=n; return s->data-=n; }
static u8 *__skb_pull(struct sk_buff *s, int n) { assert(s->len>=n); s->len-=n; return s->data+=n; }
""" + re.sub(r"^#include .*", "", (linux / "include/linux/netdev_features.h").read_text(), flags=re.M)
code += "\n".join([
    defines(linux / "include/linux/dsa/mxl862_8021q.h", "RTL8372N_"),
    defines(generic, "DSA_8021Q_"),
    defines(mtk / "mtk_eth_soc.h", "MTK_HW_FEATURES"),
    defines(mtk / "mtk_eth_soc.h", "MTK_DSA_USER_PORT_MAX"),
    defines(mtk / "mtk_eth_soc.h", "MTK_QDMA_QUEUE_MASK"),
    defines(mtk / "mtk_eth_soc.h", "MTK_QDMA_NUM_QUEUES"),
    defines(mtk / "mtk_eth_soc.h", "MTK_MAX_DEVS"),
    function(linux / "include/linux/etherdevice.h", "is_link_local_ether_addr"),
    function(vlan, "vlan_eth_hdr"),
    function(vlan, "skb_vlan_eth_hdr"),
    function(vlan, "__vlan_insert_inner_tag"),
    function(vlan, "__vlan_insert_tag"),
    function(vlan, "vlan_insert_inner_tag"),
    function(vlan, "vlan_insert_tag"),
    function(vlan, "vlan_set_encap_proto"),
    function(vlan, "vlan_remove_tag"),
    function(vlan, "skb_vlan_tagged_multi"),
    function(vlan, "vlan_features_check"),
    function(linux / "net/core/skbuff.c", "__skb_vlan_pop"),
    function(generic, "dsa_tag_8021q_standalone_vid"),
    function(generic, "dsa_8021q_rx_switch_id"),
    function(generic, "dsa_8021q_rx_source_port"),
    function(generic, "dsa_tag_8021q_rx_vbid"),
    function(generic, "vid_is_dsa_8021q"),
    function(generic, "dsa_8021q_xmit"),
    function(generic, "dsa_8021q_rcv"),
    function(dsa / "tag.h", "dsa_default_offload_fwd_mark"),
    function(tagger, "mxl862_8021q_tag_xmit"),
    function(tagger, "mxl862_8021q_tag_rcv"),
    function(tagger, "mxl862_8021q_connect"),
    function(tagger, "mxl862_8021q_disconnect"),
    function(mtk / "mtk_eth_soc.h", "mtk_rtl8_4_conduit"),
    function(mtk / "mtk_eth_soc.c", "mtk_uses_dsa"),
    function(mtk / "mtk_eth_soc.c", "mtk_update_dsa_queue_map"),
    function(mtk / "mtk_eth_soc.c", "mtk_select_queue"),
])
code += r"""
static void roundtrip(int port, u16 protocol, u16 customer, bool metadata, bool stripped,
                      bool switched, bool expect_mark)
{
    u8 mem[96]={0}, *data=mem+16;
    /* A customer VID can look exactly like a service tag. */
    const u16 inner=switched ? 0xbc0a : 0xb123, outer=(5<<13) | (0xc00+port);
    struct sk_buff skb={.data=data, .mac_header=data, .len=60, .queue=5, .protocol=htons(protocol)};
    for (int i=0; i<60; i++) data[i]=i;
    eth_hdr(&skb)->h_proto=skb.protocol;
    if (customer) {
        if (metadata)
            __vlan_hwaccel_put_tag(&skb,htons(customer),inner);
        else {
            assert(!__vlan_insert_tag(&skb,htons(customer),inner));
            skb.protocol=htons(customer);
        }
    }
    assert(mxl862_8021q_tag_xmit(&skb, &ports[port])==&skb && !skb.freed && !skb.vlan);
    struct vlan_ethhdr *tag=skb_vlan_eth_hdr(&skb);
    assert(ntohs(tag->h_vlan_proto)==ETH_P_8021Q && ntohs(tag->h_vlan_TCI)==outer);
    assert(ntohs(tag->h_vlan_encapsulated_proto)==(customer ? customer : protocol));
    assert(skb.queue==port && mtk_select_queue(&conduit, &skb, NULL)==5+port-4);
    netdev_features_t f=vlan_features_check(&skb,MTK_HW_FEATURES);
    assert(!!(f & (NETIF_F_CSUM_MASK | NETIF_F_GSO_MASK))==!customer);
    if (switched) {
        u16 switched_tci=htons(outer+6);
        memcpy(skb.data+ETH_HLEN,&switched_tci,sizeof(switched_tci));
    }
    skb.offload_fwd_mark=!expect_mark;
    if (stripped) {
        vlan_remove_tag(&skb,&skb.vlan_tci);
        skb.mac_header=skb.data;
        skb.vlan_proto=htons(ETH_P_8021Q);
        skb.vlan=true;
    }
    __skb_pull(&skb,ETH_HLEN);
    assert(mxl862_8021q_tag_rcv(&skb,&conduit)==&skb && !skb.vlan);
    assert(skb.dev==&ports[port] && skb.offload_fwd_mark==expect_mark && skb.priority==5);
    skb_push(&skb,ETH_HLEN);
    if (customer) {
        assert(ntohs(eth_hdr(&skb)->h_proto)==customer);
        assert(!__skb_vlan_pop(&skb,&skb.vlan_tci) && skb.vlan_tci==inner);
    }
    assert(skb.len==60 && ntohs(eth_hdr(&skb)->h_proto)==protocol);
    for (int i=0; i<60; i++)
        if (i<12 || i>=14) assert(skb.data[i]==i);
}

static void check_invalid_vids(bool rtl)
{
    for (int vid=0; vid<=VLAN_VID_MASK; vid++) {
        if ((vid>=0xc04 && vid<=0xc08) || (rtl && vid>=0xc0a && vid<=0xc0e))
            continue;
        for (int stripped=0; stripped<=1; stripped++) {
            u8 data[60]={0};
            struct sk_buff skb={.data=data+ETH_HLEN, .mac_header=data, .len=46};
            struct vlan_ethhdr *hdr=vlan_eth_hdr(&skb);
            hdr->h_vlan_proto=htons(ETH_P_8021Q);
            hdr->h_vlan_TCI=htons(vid);
            hdr->h_vlan_encapsulated_proto=htons(ETH_P_IP);
            if (stripped)
                __vlan_hwaccel_put_tag(&skb,htons(ETH_P_8021Q),vid);
            assert(!mxl862_8021q_tag_rcv(&skb,&conduit));
        }
    }
}

static void check_link_local(bool rtl)
{
    if (rtl) {
        ports[4].detached=true;
        for (int vid=0xc04;vid<=0xc0a;vid+=6) {
            u8 data[60]={0};
            struct sk_buff skb={.data=data+ETH_HLEN,.mac_header=data,.len=46};
            __vlan_hwaccel_put_tag(&skb,htons(ETH_P_8021Q),vid);
            assert(!mxl862_8021q_tag_rcv(&skb,&conduit));
        }
        ports[4].detached=false;
    }
    for (int suffix=0; suffix<=0x10; suffix++)
        for (int stripped=0; stripped<=1; stripped++) {
            u8 data[60]={1,0x80,0xc2,0,0,suffix};
            struct sk_buff skb={.data=data+ETH_HLEN, .mac_header=data, .len=46,
                                .offload_fwd_mark=true};
            struct vlan_ethhdr *hdr=vlan_eth_hdr(&skb);
            u16 vid=rtl ? 0xc0a : 0xc04;
            hdr->h_vlan_proto=htons(ETH_P_8021Q);
            hdr->h_vlan_TCI=htons(vid);
            hdr->h_vlan_encapsulated_proto=htons(ETH_P_IP);
            if (stripped)
                __vlan_hwaccel_put_tag(&skb,htons(ETH_P_8021Q),vid);
            assert(mxl862_8021q_tag_rcv(&skb,&conduit)==&skb && skb.dev==&ports[4]);
            assert(skb.offload_fwd_mark==(!rtl || suffix==0x10));
        }
}

int main(void)
{
    struct dsa_device_ops ops={DSA_TAG_PROTO_MXL862_8021Q};
    struct dsa_port dp[16]={0};
    struct device chip={0};
    struct dsa_switch ds={.start=dp+4,.end=dp+9,.dev=&chip}, mtk={.start=dp+2,.end=dp+4};
    struct dsa_port cpu={.tag_ops=&ops,.ds=&ds}, other={.ds=&mtk};
    struct net_device lan={.dsa_ptr=&other}, wan={0};
    struct mtk_soc_data soc={.num_tx_queues=64};
    struct mtk_eth eth={.soc=&soc,.netdev={&lan,&wan,&conduit}};
    conduit.dsa_ptr=&cpu;
    conduit.num_tx_queues=soc.num_tx_queues;
    conduit.mac.hw=&eth;
    assert(!mtk_rtl8_4_conduit(&conduit) && !mtk_uses_dsa(&conduit));
    for (int p=2; p<=8; p++) {
        dp[p].index=p;
        dp[p].ds=p>=4 ? &ds : &mtk;
        ports[p].dsa_ptr=&dp[p];
    }
    mtk_update_dsa_queue_map(&eth);
    assert(eth.dsa_queue_count==7 && lan.mac.dsa_queue_base==3 && conduit.mac.dsa_queue_base==5);
    u8 mem[96]={0}, *data=mem+16;
    struct sk_buff skb={.data=data, .mac_header=data, .len=60, .fail_push=1};
    struct sk_buff *tx=mxl862_8021q_tag_xmit(&skb,&ports[4]);
    struct sk_buff bad={.data=data+ETH_HLEN, .mac_header=data, .len=46};
    struct vlan_ethhdr *hdr=vlan_eth_hdr(&bad);
    hdr->h_vlan_proto=htons(ETH_P_8021AD);
    hdr->h_vlan_TCI=htons(0xc04);
    hdr->h_vlan_encapsulated_proto=htons(ETH_P_IP);
    struct sk_buff *rx=mxl862_8021q_tag_rcv(&bad,&conduit);
    printf("MXL862 TX insertion failure returned skb=%d consumed=%d, invalid TPID accepted=%d\n",
           !!tx,skb.freed,!!rx);
    if (tx || skb.freed || rx) return 1;
    for (int n=1; n<=2; n++) {
        skb=(struct sk_buff){.data=data, .mac_header=data, .len=60, .fail_push=n};
        __vlan_hwaccel_put_tag(&skb,htons(ETH_P_8021Q),100);
        assert(!mxl862_8021q_tag_xmit(&skb,&ports[4]) && !skb.freed);
    }
    for (int n=0; n<VLAN_HLEN; n++) {
        bad=(struct sk_buff){.data=data+ETH_HLEN, .mac_header=data, .len=n};
        eth_hdr(&bad)->h_proto=htons(ETH_P_8021Q);
        assert(!mxl862_8021q_tag_rcv(&bad,&conduit));
    }
    __vlan_hwaccel_put_tag(&bad,htons(ETH_P_8021AD),0xc04);
    assert(!mxl862_8021q_tag_rcv(&bad,&conduit));
    const u16 types[]={ETH_P_IP,ETH_P_IPV6,ETH_P_PPP_DISC,ETH_P_PPP_SES};
    for (int rtl=0; rtl<=1; rtl++) {
        chip.of_node=rtl ? "realtek,rtl8372n" : "mxl,mxl862xx";
        assert(!mxl862_8021q_connect(&ds) && !!ds.tagger_data==rtl);
        check_invalid_vids(rtl);
        for (int p=4; p<=8; p++)
            for (int bridged=0; bridged<=1; bridged++) {
                dp[p].bridge=bridged ? &ds : NULL;
                for (int sw=0; sw<=rtl; sw++) {
                    bool mark=bridged && (!rtl || sw);
                    for (int i=0; i<4; i++)
                        for (int stripped=0; stripped<=1; stripped++) {
                            roundtrip(p,types[i],0,false,stripped,sw,mark);
                            for (int md=0; md<=1; md++) {
                                roundtrip(p,types[i],ETH_P_8021Q,md,stripped,sw,mark);
                                roundtrip(p,types[i],ETH_P_8021AD,md,stripped,sw,mark);
                            }
                        }
                }
            }
        check_link_local(rtl);
        mxl862_8021q_disconnect(&ds);
        assert(!ds.tagger_data);
    }
    puts("PASS: 1200 VLAN round trips, MXL862/RTL8372N forwarding marks, invalid VIDs, GDMA queues and ownership");
}
"""

with tempfile.TemporaryDirectory() as temp:
    exe = Path(temp) / "mxl862_tag"
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-O2", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
