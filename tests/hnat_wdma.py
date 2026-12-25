#!/usr/bin/env python3
"""Exercise WDMA staging and completion across slot reuse with the HNAT C code."""

from pathlib import Path
import subprocess
import tempfile

hnat = Path(__file__).resolve().parents[1] / "target/linux/mediatek/files-6.12/drivers/net/ethernet/mediatek/mtk_hnat"
src = (hnat / "hnat_nf_hook.c").read_text()
header = (hnat / "hnat.h").read_text()


def function(start, source=src):
    first = source.index(start)
    return source[first:source.index("\n}", first) + 2] + "\n"


code = r"""
#include <assert.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;
#define CONFIG_MEDIATEK_NETSYS_V3 1
#define MTK_GMAC1_ID 0
#define MTK_GMAC3_ID 2
#define NR_GMAC1_PORT 1
#define NR_GMAC2_PORT 2
#define NR_GMAC3_PORT 15
#define ETH_ALEN 6
#define HNAT_FLOW_TIMEOUT 300
#define HNAT_INFO_FILLED 7
#define GFP_ATOMIC 0
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,y) ((x)=(y))
#define unlikely(x) (x)
#define wmb() ((void)0)
#define spin_lock_bh(l) assert(++*(l) == 1)
#define spin_unlock_bh(l) assert(--*(l) == 0)
static void end_lock(int **l) { spin_unlock_bh(*l); }
static void (*before_lock)(void);
static int *begin_lock(int *l) {
    if (before_lock) before_lock();
    spin_lock_bh(l);
    return l;
}
#define guard(kind) int *lock __attribute__((cleanup(end_lock))) = begin_lock
#define lockdep_assert_held(l) assert(*(l))
#define time_after_eq(a,b) ((long)((a)-(b))>=0)
#define time_before(a,b) ((long)((a)-(b))<0)
#define skb_hnat_ppe(s) ((s)->ppe)
#define skb_hnat_entry(s) ((s)->slot)
#define skb_hnat_sport(s) ((s)->sport)
#define skb_hnat_filled(s) ((s)->filled)
#define skb_shared(s) ((s)->shared)
#define skb_cloned(s) ((s)->cloned)
#define eth_hdr(s) (s)
#define ether_addr_equal(a,b) (!memcmp(a,b,6))
#define ether_addr_copy(a,b) memcpy(a,b,6)
#define kzalloc(n,f) (oom ? NULL : calloc(1,n))
#define kfree(p) free(p)
enum { IPV4_HNAPT,IPV4_HNAT,IPV4_DSLITE,IPV4_MAP_T,IPV4_MAP_E,IPV6_3T_ROUTE,
       IPV6_5T_ROUTE,IPV6_6RD,IPV6_HNAPT,IPV6_HNAT,L2_BRIDGE };
enum { UNBIND=1, BIND=2 };
#define IS_L2_BRIDGE(e) ((e)->udib1.pkt_type == L2_BRIDGE)
#define IS_IPV6_HNAPT(e) ((e)->udib1.pkt_type == IPV6_HNAPT)
#define IS_IPV6_5T_ROUTE(e) ((e)->udib1.pkt_type == IPV6_5T_ROUTE)
struct sk_buff { int ppe,slot,sport,filled; bool shared,cloned; u8 h_dest[6]; };
struct hnat_ipv4_hnapt { u32 key[3],info_blk2; };
struct hnat_ipv6_5t_route { u32 key[9],resv1; };
struct hnat_l2_bridge { u32 key[4],resv1; };
struct foe_entry {
    struct { int state,pkt_type,sp,udp; } udib1;
    union {
        struct hnat_ipv4_hnapt ipv4_hnapt;
        struct hnat_ipv6_5t_route ipv6_5t_route;
        struct hnat_l2_bridge l2_bridge;
    };
    int result;
};
struct hlist_head { struct hnat_flow_entry *first; };
struct hlist_node { struct hnat_flow_entry *next,**pprev; };
#define INIT_HLIST_NODE(n) ((void)0)
#define hlist_for_each_entry(p,h,l) for (p=(h)->first;p;p=p->l.next)
static unsigned long jiffies;
static bool oom;
static struct mac { bool dsa_ppe_bypass; } native,mac;
static struct eth { struct mac *mac[3]; } eth={.mac={[0]=&native,[2]=&mac}};
static struct priv {
    int flow_entry_lock;
    struct hlist_head foe_flow[3][2];
    u32 bind_generation;
    struct eth *eth;
} hnat={.eth=&eth}, *hnat_priv=&hnat;
"""
code += function("struct hnat_flow_entry {", header).rstrip() + ";\n"
code += r"""
static void hlist_add_head(struct hlist_node *n, struct hlist_head *h) {
    n->next=h->first;
    if(n->next) n->next->list.pprev=&n->next;
    n->pprev=&h->first;
    h->first=(struct hnat_flow_entry *)n;
}
static void hlist_del_init(struct hlist_node *n) {
    *n->pprev=n->next;
    if(n->next) n->next->list.pprev=n->pprev;
}
"""
code += function("static bool hnat_ingress_matches(")
code += function("static bool hnat_flow_entry_match(")
code += function("void hnat_flow_entry_delete(")
code += function("static struct hnat_flow_entry *hnat_pending_slot(")
code += function("static int hnat_stage_wdma(")
code += function("static bool hnat_take_wdma(")
code += r"""
static struct foe_entry hw, data, result;
static u32 generation;
static int stage(struct sk_buff *skb) {
    return hnat_stage_wdma(skb,&hw,&data,skb->h_dest,hnat.bind_generation);
}
static bool take(struct sk_buff *skb) {
    return hnat_take_wdma(skb,&hw,&result,&generation);
}
static struct sk_buff replacement;
static void reuse_slot(void) {
    before_lock=NULL;
    hw.ipv4_hnapt.key[0]++;
    struct foe_entry newer=hw;
    newer.result=3;
    assert(!hnat_stage_wdma(&replacement,&hw,&newer,replacement.h_dest,hnat.bind_generation));
}
int main(void) {
    for(int p=0; p<3; p++) for(int slot=0; slot<8; slot++) {
        struct sk_buff a={.ppe=p,.slot=slot,.sport=15,.h_dest={2,3,4,5,6,7}}, b=a, c=a;
        hw=(struct foe_entry){.udib1={UNBIND,p==0?IPV4_HNAPT:p==1?IPV6_5T_ROUTE:L2_BRIDGE,15}};
        data=hw;
        data.result=1;
        assert(!stage(&a) && a.filled==7);
        ++hnat.bind_generation;
        data.result=2;
        assert(!stage(&b) && b.filled==7);
        if(take(&a)) {
            fprintf(stderr,"Late skb claimed replacement result=%d generation=%u\n",result.result,generation);
            return 1;
        }
        assert(take(&b) && result.result==2 && generation==hnat.bind_generation);
        assert(!take(&b));
        replacement=c;
        replacement.h_dest[4]++;
        before_lock=reuse_slot;
        assert(stage(&c) && !c.filled);
        assert(take(&replacement) && result.result==3);
        data=hw;
        const int wired[] = {NR_GMAC1_PORT, NR_GMAC2_PORT, NR_GMAC3_PORT};
        for (int i=0; i<3; ++i) for (int j=0; j<3; ++j) {
            a.sport=wired[i];
            hw.udib1.sp=wired[j];
            assert(hnat_ingress_matches(&a,&hw)==(i==j));
        }
        a.sport=hw.udib1.sp=NR_GMAC3_PORT;
        assert(!stage(&a));
        a.sport=2;
        assert(!take(&a));
        a.sport=15;
        assert(!stage(&a));
        assert(stage(&c) && !c.filled);
        assert(take(&a));
        assert(!stage(&a));
        b.h_dest[5]++;
        assert(!stage(&b) && !take(&a) && take(&b));
        assert(!stage(&a));
        ++hnat.bind_generation;
        assert(!take(&a));
        assert(!stage(&a));
        jiffies+=HNAT_FLOW_TIMEOUT;
        assert(!take(&a));
        assert(!stage(&a));
        hw.ipv4_hnapt.key[2]++;
        assert(!take(&a));
        data=hw;
        assert(!stage(&a));
        mac.dsa_ppe_bypass=true;
        assert(!take(&a));
        mac.dsa_ppe_bypass=false;
        a.sport=hw.udib1.sp=data.udib1.sp=NR_GMAC1_PORT;
        assert(!stage(&a));
        native.dsa_ppe_bypass=true;
        assert(!take(&a));
        assert(stage(&a));
        a.sport=hw.udib1.sp=data.udib1.sp=NR_GMAC3_PORT;
        assert(!stage(&a));
        assert(take(&a));
        native.dsa_ppe_bypass=false;
        assert(!stage(&a));
        hw.udib1.state=BIND;
        assert(!take(&a));
        hw.udib1.state=UNBIND;
        oom=true;
        assert(stage(&c) && !c.filled);
        oom=false;
        c.shared=true;
        assert(stage(&c) && !c.filled);
        c.shared=false;
        c.cloned=true;
        assert(stage(&c) && !c.filled);
        assert(!hnat.flow_entry_lock && !hnat.foe_flow[p][slot/4].first);
    }
    puts("PASS: 24 WDMA slots, delayed same-peer TX, replacement, expiry, bypass and rollback");
}
"""
with tempfile.TemporaryDirectory() as temp:
    exe = Path(temp) / "hnat_wdma"
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-O2", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    subprocess.run([exe], check=True)
