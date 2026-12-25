#!/usr/bin/env python3
"""Check HNAT's L3 offsets, VLAN stack and PPPoE session handling on synthetic skbs."""

import subprocess
import tempfile
from pathlib import Path

mtk = Path(__file__).resolve().parents[1] / "target/linux/mediatek"
nf = (mtk / "files-6.12/drivers/net/ethernet/mediatek/mtk_hnat/hnat_nf_hook.c").read_text()
parser = nf[nf.index("static int hnat_hw_path_add_vlan("):nf.index("static bool hnat_prot_3t_support(")]
code = r"""
#include <assert.h>
#include <errno.h>
#include <linux/if_pppox.h>
#include <linux/ip.h>
#include <linux/ipv6.h>
#include <linux/ppp_defs.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint16_t u16;
#define htons(x) (__BYTE_ORDER__ == __ORDER_BIG_ENDIAN__ ? (x) : __builtin_bswap16(x))
#define ntohs(x) htons(x)
#define BIT(x) (1U << (x))
#define ARRAY_SIZE(x) (sizeof(x)/sizeof((x)[0]))
#define IS_ENABLED(x) (x)
#define CONFIG_BRIDGE_NETFILTER 1
#define VLAN_HLEN 4
#define VLAN_MAX_DEPTH 8
enum { DEV_PATH_PPPOE = 3, BRNF_PROTO_8021Q, BRNF_PROTO_PPPOE };
struct vlan_hdr { __be16 h_vlan_TCI, h_vlan_encapsulated_proto; };
struct flow_offload_hw_path {
    unsigned int flags;
    __be16 vlan_proto[2];
    u16 vlan_id[2];
    unsigned char num_vlans;
    u16 pppoe_sid;
};
struct sk_buff {
    unsigned char *data;
    unsigned int len, linear;
    int mac, network, orig_proto;
    __be16 protocol, vlan_proto;
    u16 vlan_tci;
    bool hw_vlan, has_mac;
};
#define skb_mac_header_was_set(s) ((s)->has_mac)
#define skb_mac_header_len(s) ((s)->network - (s)->mac)
#define skb_mac_offset(s) ((s)->mac)
#define skb_network_offset(s) ((s)->network)
#define skb_headlen(s) ((s)->linear)
#define skb_vlan_tag_present(s) ((s)->hw_vlan)
#define skb_vlan_tag_get(s) ((s)->vlan_tci)
#define eth_type_vlan(p) ((p)==htons(ETH_P_8021Q) || (p)==htons(ETH_P_8021AD))
#define nf_bridge_info_exists(s) ((s)->orig_proto != 0)
#define nf_bridge_info_get(s) (s)
static void *skb_header_pointer(const struct sk_buff *s, int off, int n, void *buf)
{
    if (off<s->mac || off+n>(int)s->len)
        return NULL;
    if (off+n<=(int)s->linear)
        return s->data+off;
    return memcpy(buf,s->data+off,n);
}
""" + parser + r"""
/* data starts just after the Ethernet header, as for a bridge RX skb.
 * A negative mac offset also covers headers pulled by br_netfilter.
 */
static unsigned char frame[128] __attribute__((aligned(4)));
static struct sk_buff skb;
static struct flow_offload_hw_path path;
static u16 offset;
static int accepted, rejected;

static void packet(int v6, int session, int vlan, int hw, int pulled)
{
    __be16 inner=htons(v6 ? ETH_P_IPV6 : ETH_P_IP);
    __be16 proto=session ? htons(ETH_P_PPP_SES) : inner;
    unsigned int iplen=(v6 ? sizeof(struct ipv6hdr) : sizeof(struct iphdr))+16;
    unsigned char *p=frame+16;
    memset(frame,0,sizeof(frame));
    path=(struct flow_offload_hw_path){0};
    skb=(struct sk_buff){.data=p, .mac=-ETH_HLEN, .has_mac=true, .protocol=proto,
                         .hw_vlan=hw, .vlan_tci=0xb005, .vlan_proto=htons(ETH_P_8021AD)};
    if (vlan) {
        struct vlan_hdr *tag=(void *)p;
        tag->h_vlan_TCI=htons(0x6064);
        tag->h_vlan_encapsulated_proto=proto;
        skb.protocol=htons(ETH_P_8021Q);
        p+=VLAN_HLEN;
    }
    if (session) {
        struct pppoe_hdr *ph=(void *)p;
        ph->type=1; ph->ver=1;
        ph->sid=htons(0x1234);
        ph->length=htons(iplen+2);
        *(__be16 *)(p+sizeof(*ph))=htons(v6 ? PPP_IPV6 : PPP_IP);
        p+=PPPOE_SES_HLEN;
    }
    if (v6) {
        struct ipv6hdr *ip=(void *)p;
        ip->version=6; ip->payload_len=htons(16); ip->nexthdr=17;
    } else {
        struct iphdr *ip=(void *)p;
        ip->version=4; ip->ihl=5; ip->tot_len=htons(iplen); ip->protocol=17;
    }
    if (pulled) {
        skb.orig_proto=vlan ? BRNF_PROTO_8021Q : BRNF_PROTO_PPPOE;
        skb.protocol=inner;
        skb.data+=pulled;
        skb.mac-=pulled;
    }
    skb.len=skb.linear=p+iplen-skb.data;
    offset=0xffff;
}

static void valid(int v6, int session, int vlan, int hw, int pulled)
{
    packet(v6,session,vlan,hw,pulled);
    /* A split payload is safe. The IP header itself must be linear. */
    skb.linear-=16;
    const int type=v6 ? ETH_P_IPV6 : ETH_P_IP;
    assert(hnat_get_hdr_protocol(&skb,&offset,NULL)==type);
    assert(hnat_get_hdr_protocol(&skb,&offset,&path)==type);
    assert(offset==vlan*VLAN_HLEN+session*PPPOE_SES_HLEN-pulled);
    assert(path.num_vlans==vlan+hw);
    if (hw)
        assert(path.vlan_proto[0]==htons(ETH_P_8021AD) && path.vlan_id[0]==0xb005);
    if (vlan)
        assert(path.vlan_proto[hw]==htons(ETH_P_8021Q) && path.vlan_id[hw]==0x6064);
    assert(path.flags==(session ? BIT(DEV_PATH_PPPOE) : 0));
    assert(path.pppoe_sid==(session ? 0x1234 : 0));
    accepted++;
}

static void fallback(void)
{
    assert(hnat_get_hdr_protocol(&skb,&offset,&path)==-EPROTO);
    rejected++;
}

static void rollover(void)
{
    int truncated[2];
    for (int v6=0; v6<2; v6++) {
        packet(v6,0,1,0,0);
        skb.len=--skb.linear;
        truncated[v6]=hnat_get_hdr_protocol(&skb,&offset,&path);
    }
    packet(1,1,0,0,0);
    path.flags=BIT(DEV_PATH_PPPOE);
    path.pppoe_sid=0x4567;
    int nested=hnat_get_hdr_protocol(&skb,&offset,&path);
    printf("HNAT truncated IPv4/IPv6: %d/%d, nested PPPoE: %d, original SID 0x4567 now %#x\n",
           truncated[0],truncated[1],nested,path.pppoe_sid);
    assert(truncated[0]==-EPROTO && truncated[1]==-EPROTO && nested==-EPROTO);
    assert(path.pppoe_sid==0x4567);
}

int main(void)
{
    setbuf(stdout,NULL);
    rollover();
    for (int v6=0; v6<=1; v6++) {
        for (int sess=0; sess<=1; sess++)
            for (int vlan=0; vlan<=1; vlan++)
                for (int hw=0; hw<=1; hw++) {
                    valid(v6,sess,vlan,hw,0);
                    if (vlan || sess)
                        valid(v6,sess,vlan,hw,vlan ? VLAN_HLEN : PPPOE_SES_HLEN);
                }

        /* Routed PPPoE before __pppoe_xmit, with a VLAN on its lower device. */
        packet(v6,0,0,0,0);
        skb.has_mac=false;
        path.flags=BIT(DEV_PATH_PPPOE);
        path.pppoe_sid=0xfffe;
        assert(!hnat_hw_path_add_vlan(&path,htons(ETH_P_8021Q),201));
        assert(hnat_get_hdr_protocol(&skb,&offset,&path)==(v6 ? ETH_P_IPV6 : ETH_P_IP));
        assert(!offset && path.pppoe_sid==0xfffe && path.num_vlans==1 && path.vlan_id[0]==201);
        accepted++;
        path.pppoe_sid=0;
        fallback();
        path.pppoe_sid=0xffff;
        fallback();

        for (int fault=0; fault<13; fault++) {
            packet(v6,1,1,0,0);
            struct pppoe_hdr *ph=(void *)(skb.data+VLAN_HLEN);
            switch (fault) {
            case 0: ph->sid=0; break;
            case 1: ph->sid=htons(0xffff); break;
            case 2: ph->code=1; break;
            case 3: ph->ver=2; break;
            case 4: ph->type=0; break;
            case 5: ph->length=htons(2); break;
            case 6: ph->length=htons(ntohs(ph->length)+1); break;
            case 7: ph->length=htons(ntohs(ph->length)-1); break;
            case 8: skb.linear-=17; break;
            case 9: skb.len=skb.linear=VLAN_HLEN+PPPOE_SES_HLEN-1; break;
            case 10: skb.len=skb.linear=VLAN_HLEN-1; break;
            case 11: *(__be16 *)(skb.data+VLAN_HLEN+sizeof(*ph))=htons(PPP_LCP); break;
            case 12: skb.data[VLAN_HLEN+PPPOE_SES_HLEN]=0x55; break;
            }
            fallback();
        }
    }
    packet(1,0,0,0,0);
    ((struct ipv6hdr *)skb.data)->payload_len=0;
    fallback();
    packet(0,0,0,0,0);
    ((struct iphdr *)skb.data)->ihl=4;
    fallback();
    packet(0,0,0,0,0);
    skb.protocol=htons(ETH_P_PPP_DISC);
    fallback();
    packet(1,1,1,1,0);
    assert(!hnat_hw_path_add_vlan(&path,htons(ETH_P_8021Q),77));
    fallback();
    printf("PASS: %d valid HNAT paths and %d software fallbacks\n",accepted,rejected+3);
}
"""

with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "hnat_pppoe"
    subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    subprocess.run([exe], check=True)
