#!/usr/bin/env python3
"""Run the prepared MediaTek driver against a fake DMA API and QDMA ring."""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

driver = Path(sys.argv[1]) / "drivers/net/ethernet/mediatek/mtk_eth_soc"
src = driver.with_suffix(".c").read_text()
hdr = driver.with_suffix(".h").read_text()


def function(name):
    start = re.search(r"^static [\w *\n]+?\b" + name + r"\(", src, re.M).start()
    return src[start:src.index("\n}", start) + 2] + "\n"


def record(name):
    start = hdr.index("struct " + name + " {")
    return hdr[start:hdr.index("\n};", start) + 3] + "\n"


dma_free = function("mtk_dma_free")
rollback = function("mtk_tx_map").split("err_dma:")[1]
cleanup = function("mtk_tx_clean").split("if (ring->buf) {")[1].split("kfree(")[0]
helpers = src[src.index("static void mtk_tx_unmap"):src.index("static void setup_tx_buf")]
defines = "\n".join(re.findall(
    r"^#define (?:MTK_FQ_DMA_(?:HEAD|LENGTH)|MTK_QDMA_PAGE_SIZE|TX_DMA_(?:FPORT_SHIFT_V2|SPTAG_V3))\s+.*", hdr, re.M))
code = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint64_t dma_addr_t;
typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;
#define BIT(x) (1u << (x))
#define DIV_ROUND_UP(x, y) (((x)+(y)-1)/(y))
#define ARRAY_SIZE(x) (sizeof(x)/sizeof((x)[0]))
#define unlikely(x) (x)
#define WARN_ON_ONCE(x) (x)
#define min_t(t,x,y) ((x)<(y)?(x):(y))
#define TX_DESC_OFS(e,x) ((x)*32)
#define TX_DMA_PLEN0(n) ((n)<<16)
#define TX_DMA_PREP_ADDR64(n) 0
#define TX_DMA_LS0 BIT(30)
#define TX_DMA_OWNER_CPU BIT(31)
#define TX_DMA_DESP2_DEF 0
#define TX_DMA_SWC_V2 BIT(30)
#define TX_DMA_INS_VLAN_V2 BIT(16)
#define TX_DMA_TSO_V2 BIT(28)
#define TX_DMA_CHKSUM_V2 BIT(29)
#define FIELD_PREP(m,v) 0
#define QID_BITS_V2(q) (q)
#define MTK_HAS_CAPS(c,cap) ((cap)==MTK_QDMA)
#define mtk_is_netsys_v2_or_greater(e) 1
#define mtk_is_netsys_v3_or_greater(e) ((e)!=NULL)
#define mtk_uses_dsa(dev) ((dev)->mtk)
#define netdev_priv(dev) (&(dev)->mac)
enum { MTK_36BIT_DMA, MTK_QDMA, MTK_GMAC1_ID, MTK_GMAC2_ID, MTK_GMAC3_ID };
enum { PSE_GDM1_PORT=1, PSE_GDM2_PORT, PSE_PPE0_PORT, PSE_GDM3_PORT=15 };
struct mtk_tx_dma_v2 { u32 txd1,txd2,txd3,txd4,txd5,txd6,txd7,txd8; };
#define mtk_tx_dma mtk_tx_dma_v2
struct mtk_soc_data { struct { int fq_dma_size,desc_shift; } tx; };
""" + defines + "\n" + record("mtk_fq_ring") + record("mtk_tx_dma_desc_info") + r"""
struct mtk_tx_buf { int type,mac_id; void *data; unsigned dma_len0,dma_len1,dma_addr0,dma_addr1; };
struct mtk_tx_ring { struct mtk_tx_buf *buf; void *dma; struct mtk_tx_dma *dma_pdma,*next_free;
                     struct mtk_tx_dma *last_free; u32 phys; int dma_size,free_count,thresh,full_count; };
struct mtk_eth { struct mtk_soc_data *soc; struct mtk_fq_ring fq_ring; struct mtk_tx_ring tx_ring; };
struct mtk_mac { struct mtk_eth *hw; int id; };
struct net_device_stats { int tx_dropped; };
struct net_device { struct mtk_mac mac; bool mtk; struct net_device_stats stats; };
static struct mtk_soc_data soc = { .tx.desc_shift=5 };
static struct mtk_eth device = { .soc=&soc };
static int barrier,early,maps,unmaps,allocs,fail_alloc,fail_map,limit,errors;
static unsigned lengths[MTK_FQ_DMA_HEAD], peak, regs[4], writes;
static struct mtk_tx_dma descs[4096];
#define dma_wmb() (barrier=1)
#define WRITE_ONCE(d,v) do { if (&(d)==&desc->txd3 && (!barrier || desc->txd8)) early++; (d)=(v); } while(0)
#define mtk_dma_ring_alloc(e,len,addr,...) (*(addr)=0x1000, memset(descs,0xa5,sizeof(descs)))
#define mtk_w32(e,v,reg) do {assert(writes<4); regs[writes++]=(v);} while(0)
#define kcalloc(n,size,g) allocate((n)*(size))
static void *allocate(unsigned size) {
    if (size>peak) peak=size;
    if (allocs==fail_alloc || size>limit) return NULL;
    allocs++;
    return malloc(size);
}
static void kfree(void *ptr) { if (ptr) allocs--; free(ptr); }
#define dma_map_single(d,p,len,dir) map_page(len)
#define dma_mapping_error(d,addr) ((addr)==UINT64_MAX)
static dma_addr_t map_page(int len) {
    if (maps==fail_map) return UINT64_MAX;
    lengths[maps]=len;
    return (dma_addr_t)maps++ * MTK_FQ_DMA_LENGTH * MTK_QDMA_PAGE_SIZE;
}
#define dma_unmap_single(d,addr,len,dir) unmap(addr,len)
void unmap(dma_addr_t addr, unsigned len) {
    assert(unmaps<maps && lengths[unmaps]==len);
    assert(addr==(dma_addr_t)unmaps * MTK_FQ_DMA_LENGTH * MTK_QDMA_PAGE_SIZE);
    unmaps++;
}
""" + function("mtk_init_fq_dma") + r"""
static void cleanup_fq(struct mtk_eth *eth) {
    const struct mtk_soc_data *soc=eth->soc;
    int i;
""" + dma_free[dma_free.rindex("for (i ="):] + r"""
static void fq(int n, int bad_alloc, int bad_map, int max_alloc) {
    soc.tx.fq_dma_size=n;
    barrier=maps=unmaps=writes=peak=0;
    fail_alloc=bad_alloc; fail_map=bad_map; limit=max_alloc;
    int rc=mtk_init_fq_dma(&device);
    bool injected=bad_alloc>=0 || bad_map>=0;
    if (rc!=(injected ? -ENOMEM : 0)) errors++;
    if (rc) assert(!writes);
    else {
        assert(writes==4 && regs[1]==0x1000+(n-1)*32);
        for (int i=0; i<n; i++) {
            assert(descs[i].txd1==i*MTK_QDMA_PAGE_SIZE);
            if (descs[i].txd2!=(i==n-1 ? 0 : 0x1000+(i+1)*32)) errors++;
        }
        if (!barrier) errors++;
    }
    cleanup_fq(&device);
    cleanup_fq(&device);
    assert(!allocs);
    if (unmaps!=maps) errors++;
    if (n==4096 && !injected)
        printf("FQ limit=%d peak=%u rc=%d mapped=%d unmapped=%d tail=%#x\n",
               limit,peak,rc,maps,unmaps,descs[n-1].txd2);
}
enum { MTK_DMA_DUMMY_DESC=1, MTK_TYPE_SKB, MTK_TYPE_XDP_TX, MTK_TYPE_XDP_NDO };
struct xdp_frame_bulk;
static int mask, released, premature;
#define dma_unmap_len(b,k) ((b)->k)
#define dma_unmap_addr(b,k) ((b)->k)
#define dma_unmap_len_set(b,k,v) ((b)->k=(v))
#define dma_unmap_page(d,a,l,dir) do { assert(!(mask & BIT(a))); mask |= BIT(a); } while (0)
static void release(void *p) { if (mask!=0x81) premature++; released++; }
#define napi_consume_skb(p,n) release(p)
#define dev_kfree_skb_any(p) release(p)
#define xdp_return_frame_rx_napi(p) release(p)
#define xdp_return_frame_bulk(p,bq) release(p)
#define xdp_return_frame(p) release(p)
""" + helpers + function("mtk_qdma_phys_to_virt") + function("mtk_desc_to_tx_buf") + function("qdma_to_pdma") + r"""
static int rollback_tx(struct mtk_eth *eth, struct mtk_tx_ring *ring, int count) {
    const struct mtk_soc_data *soc=eth->soc;
    struct mtk_tx_dma *itxd=&descs[7];
    struct {struct mtk_tx_dma *txd; int ndesc;} state={&descs[(6+count)%8],count};
    (void)state;
""" + rollback + r"""
static void shutdown_tx(struct mtk_eth *eth, struct mtk_tx_ring *ring) {
    int i;
""" + cleanup + r"""
}
static void tx(void) {
    struct mtk_tx_buf buf[8]={0};
    struct mtk_tx_ring ring={.dma=descs,.dma_pdma=descs,.buf=buf,.dma_size=8};
    for (int n=1; n<=7; n++) {
        mask=0;
        for(int i=0; i<8; i++) {
            descs[i].txd2=((i+1)%8)*32;
            buf[i].dma_len0=1; buf[i].dma_addr0=i;
        }
        assert(rollback_tx(&device,&ring,n)==-ENOMEM);
        if (n<=2) printf("TX rollback descriptors=%d unmapped_mask=%#x\n",n,mask);
        if (mask!=(0x80 | (BIT(n-1)-1))) errors++;
    }
    mask=0;
    memset(buf,0,sizeof(buf));
    buf[7].dma_len0=1; buf[7].dma_addr0=7;
    buf[0].dma_len0=1; buf[0].type=MTK_TYPE_SKB; buf[0].data=&ring;
    shutdown_tx(&device,&ring);
    if (released!=1 || premature) errors++;
    printf("TX wrap premature_release=%d\n",premature);
    mask=0;
    buf[0].dma_len0=1; buf[0].type=MTK_TYPE_XDP_TX;
    mtk_tx_unmap(&device,buf,NULL,false);
    if (mask) errors++;
}
""" + function("mtk_tx_set_dma_desc_v2") + r"""
#define mtk_tx_set_dma_desc mtk_tx_set_dma_desc_v2
#define setup_tx_buf(...) abort()
""" + src[src.index("struct mtk_tx_map_state {"):src.index("static void\nmtk_tx_update_ipaddr")] + r"""
struct sk_buff { int gso_type, gso_size, check; };
struct netdev_queue { bool stopped; };
struct skb_shared_info { int nr_frags,frags[1]; };
struct xdp_frame { int len,headroom; void *data; struct skb_shared_info info; };
static struct netdev_queue queue;
static int resetting,more,fail_tx,locked;
typedef int netdev_tx_t;
enum {NETDEV_TX_OK,NETDEV_TX_BUSY,SKB_GSO_FRAGLIST=1,SKB_GSO_TCPV4=2,SKB_GSO_TCPV6=4};
#define netdev_get_tx_queue(...) (&queue)
#define skb_vlan_tag_present(s) false
#define eth_proto_is_802_3(t) true
#define __vlan_hwaccel_push_inside(s) (s)
#define spin_lock(x) assert(!locked++)
#define spin_unlock(x) assert(locked--==1)
#define test_bit(b,s) resetting
#define mtk_cal_txd_req(e,s) 1
#define atomic_read(p) (*(p))
#define atomic_inc(p) (++*(p))
#define atomic_sub(n,p) (*(p)-=(n))
#define netif_tx_stop_all_queues(d) (queue.stopped=true)
#define netif_xmit_stopped(q) ((q)->stopped)
#define netdev_xmit_more() more
#define netif_err(...) ((void)0)
#define netif_warn(...) ((void)0)
#define skb_is_gso(s) false
#define skb_tcp_all_headers(s) 0
#define mtk_skb_valid_gso(e,s,h) (h)
#define skb_gso_segment(s,f) NULL
#define IS_ERR(s) false
#define consume_skb(s) ((void)0)
#define skb_shinfo(s) (s)
#define skb_cow_head(s,n) 0
#define tcp_hdr(s) (s)
#define htons(x) (x)
#define skb_list_walk_safe(head,s,n) for(n=NULL;s;s=n)
#define mtk_skb_has_small_frag(s) false
#define skb_linearize(s) 0
#define mtk_tx_map(s,d,n,r,g,h) ((void)(g), fail_tx ? -ENOMEM : ((r)->next_free++, --(r)->free_count, 0))
#define xdp_get_shared_info_from_frame(x) (&(x)->info)
#define xdp_frame_has_frags(x) ((x)->info.nr_frags)
#define skb_frag_size(f) (*(f))
#define skb_frag_address(f) (f)
#define TX_DMA_LS1 1
#define wmb() ((void)0)
#define NEXT_DESP_IDX(i,n) (((i)+1)%(n))
#define mtk_xdp_frame_map(e,d,t,desc,b,data,h,i,m) ((void)(data), (b)->data=(void *)MTK_DMA_DUMMY_DESC, \
    (b)->dma_len0=(t)->size, (b)->dma_addr0=(desc)-descs, (b)->type=MTK_TYPE_XDP_NDO, 0)
""" + (function("mtk_qdma_tx_kick") if "mtk_qdma_tx_kick" in src else "") + function("mtk_start_xmit") + function("txd_to_idx") + function("mtk_xdp_submit_frame") + r"""
static void batch(void) {
    struct net_device dev={.mac={&device,MTK_GMAC1_ID}};
    struct sk_buff skb={0};
    struct mtk_tx_buf buf[8]={0};
    struct mtk_tx_ring *ring=&device.tx_ring;
    *ring=(struct mtk_tx_ring){.next_free=descs,.dma=descs,.dma_pdma=descs,.buf=buf,
                               .phys=0x2000,.free_count=4,.thresh=2,.dma_size=8};
    writes=0;
    more=1;
    assert(!mtk_start_xmit(&skb,&dev) && !writes);
    if (mtk_start_xmit(&skb,&dev) || !queue.stopped || writes!=1 || regs[0]!=0x2040) errors++;
    queue.stopped=false;
    more=0;
    fail_tx=1;
    if (mtk_start_xmit(&skb,&dev) || !dev.stats.tx_dropped || writes!=2 || regs[1]!=0x2040) errors++;
    ring->free_count=1;
    if (mtk_start_xmit(&skb,&dev)!=NETDEV_TX_BUSY || writes!=3 || regs[2]!=0x2040) errors++;
    resetting=1;
    if (mtk_start_xmit(&skb,&dev) || writes!=3) errors++;
    resetting=0;
    struct xdp_frame xdpf={.len=128,.info={1,{64}}};
    ring->phys=0; ring->free_count=6; ring->next_free=&descs[7];
    ring->last_free=&descs[0];
    descs[7].txd2=0; descs[0].txd2=32;
    struct mtk_tx_map_state state={.txd=&descs[7],.tx_buf=&buf[7],.nbuf=1,.ndesc=1};
    struct mtk_tx_dma_desc_info info={.addr=3,.size=128};
    mask=0;
    if (mtk_tx_map_info(&device,ring,&dev,&state,&info)>=0 || mask!=BIT(3) ||
        state.ndesc!=1 || state.txd!=&descs[7]) errors++;
    mask=writes=0;
    if (mtk_xdp_submit_frame(&device,&xdpf,&dev,true)!=-ENOMEM || writes || mask!=0x80) errors++;
    ring->last_free=&descs[3];
    if (mtk_xdp_submit_frame(&device,&xdpf,&dev,true) || writes!=1 || regs[0]!=32 ||
        buf[7].data!=(void *)MTK_DMA_DUMMY_DESC || buf[0].data!=&xdpf) errors++;
    assert(!locked);
}
static void publish(void) {
    struct net_device dev={.mac={&device,MTK_GMAC1_ID}};
    struct mtk_tx_dma_desc_info info={.first=1,.last=1,.size=128};
    for (int path=0; path<3; path++) {
        dev.mtk=path!=0;
        barrier=0;
        memset(descs,0xa5,32);
""" + ("        info.to_ppe=path==2;\n" if "to_ppe" in record("mtk_tx_dma_desc_info") else "") + r"""
        mtk_tx_set_dma_desc_v2(&dev,descs,&info);
        if (((descs->txd4>>TX_DMA_FPORT_SHIFT_V2)&15)!=(path==2 ? PSE_PPE0_PORT : PSE_GDM1_PORT)) errors++;
        if (!!(descs->txd5&TX_DMA_SPTAG_V3)!=(path==1)) errors++;
    }
    printf("TX early ownership writes=%d\n",early);
    errors+=early;
}
int main(void) {
    fq(4096,-1,-1,8388608);
    fq(4096,-1,-1,262144);
    fq(2048,-1,-1,8388608);
    fq(257,-1,-1,8388608);
    for (int i=0; i<DIV_ROUND_UP(4096,MTK_FQ_DMA_LENGTH); i++) {
        fq(4096,i,-1,8388608);
        fq(4096,-1,i,8388608);
    }
    tx();
    publish();
    batch();
    printf("QDMA checks failed=%d\n",errors);
    return errors!=0;
}
"""

with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "qdma"
    subprocess.run(["cc", "-std=gnu11", "-O1", "-Wall", "-Werror", "-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
