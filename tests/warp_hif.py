#!/usr/bin/env python3
"""Check WED reset results at the PCI, RRO and shared token owners."""

import re
import subprocess
import tempfile
from pathlib import Path

drivers = Path(__file__).resolve().parents[1] / "package/mtk/drivers"
src = drivers / "mt_hwifi/src/wlan_hwifi"
assert (drivers / "warp/src/warp_wifi.h").read_bytes() == (
    src.parent / "warp_driver/warp/warp_wifi.h").read_bytes()


def functions(file, names):
    source = (src / file).read_text()
    for name in names.split():
        start = re.search(rf"^(?:static )?(?:inline )?(?:bool|int|void)\s+{name}\((?![^()]*\);)",
                          source, re.M).start()
        yield source[start:source.index("\n}", start) + 2] + "\n"


code = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
typedef unsigned int u32;
typedef unsigned char u8;
typedef unsigned short u16;
enum { BUS_TRANS_FLAG_WED_DMA_UNSAFE, BUS_TRANS_FLAG_PCI_DMA_UNSAFE,
       HWIFI_STATE_RESET, HWIFI_STATE_RESET_FAILED, RQ_FLAG_RX_DATA_TKID };
#define Q_RX_DATA_MSDU_PG 4
#define BIT(n) (1UL << (n))
#define READ_ONCE(x) (x)
#define set_bit(n, p) (*(p) |= BIT(n))
#define test_bit(n, p) (!!(*(p) & BIT(n)))
#define assign_bit(n, p, val) (*(p) = (val) ? *(p) | BIT(n) : *(p) & ~BIT(n))
#define dev_err(...) ((void)0)
struct mtk_hw_dev { struct mtk_bus_trans *bus_trans; unsigned long state; };
struct mtk_bus_trans { struct mtk_hw_dev *dev; struct mtk_bus_trans *next; unsigned long flag; };
struct pci_dma_buf { void *alloc_va; };
struct pci_dma_cb { void *pkt; };
struct pci_queue { bool disable; struct pci_dma_buf desc_ring; struct pci_dma_cb *cb; int q_size, q_attr; };
struct pci_rx_queue { struct pci_queue q; unsigned long rq_flags; };
struct pci_tx_queue { struct pci_queue q; };
struct pci_trans {
    struct mtk_bus_trans parent;
    bool rro_mode;
    struct hw_rro_cfg *rro_cfg;
    struct pci_tx_queue *txq;
    u8 txq_num;
    unsigned long kick_txq_bitmap;
};
struct dma_ops { void (*exit_device)(void *); int (*preinit_device)(void *); void (*stop)(void *); };
struct wed_trans { struct pci_trans pci; struct dma_ops *dma_ops; void *wifi_hw; int irq, enable; bool stop_pending; };
#define to_wed_trans(hw) ((struct wed_trans *)(hw))
#define to_pci_trans(hw) ((struct pci_trans *)(hw))
#define to_bus_trans(hw) ((struct mtk_bus_trans *)(hw))
#define to_hw_dev(hw) (to_bus_trans(hw)->dev)
struct msdu_page_addr {};
struct hw_rro_cfg { int lock; struct msdu_page_addr page; };
#define MSDU_PAGE_HASH_SIZE 1
#define LIST_HEAD(head) int head
#define spin_lock_bh(p) ((void)(p))
#define spin_unlock_bh(p) ((void)(p))
#define list_splice_init(a, b) ((void)(b))
#define list_for_each_entry_safe(pg, next, head, member) \
    for ((pg) = &cfg->page, (next) = NULL; (pg); (pg) = (next))
#define list_del(...) ((void)0)
static int unsafe_retry, drained, removed, sw, hw_exit, startup, freed_pages, unmapped;
static int meta, coherent, ddr, dbg, bias, token_free, token_init;
#define synchronize_irq(i) (++drained)
#define pci_dma_hw_exit_device(t) ((void)(t), ++hw_exit)
#define pci_dma_sw_exit_device(t) ((void)(t), ++sw)
#define kfree(p) ((void)(p), ++meta)
#define dma_free_coherent(...) (++coherent)
#define dma_unmap_single(...) (++unmapped)
#define page_frag_free(...) (++freed_pages)
#define put_page(...) (++freed_pages)
#define pci_rx_queue_page_drain(rq) (++bias)
#define rro_exit_ddr(t) (++ddr)
#define rro_exit_dbg(t) (++dbg)
#define mtk_tx_tk_init(d) (++token_init, 0)
#define mtk_tx_tk_bmc_init(d) (++token_init, 0)
#define mtk_tx_tk_rsv_init(d) (++token_init, 0)
#define mtk_rx_tk_init(d) (++token_init, 0)
#define mtk_rx_tk_exit(d) (++token_free)
#define mtk_tx_tk_exit(d) (++token_free)
#define mtk_tx_tk_bmc_exit(d) (++token_free)
#define mtk_tx_tk_rsv_exit(d) (++token_free)
static void warp_client_remove(void *hw);
static void warp_ring_exit(void *hw);
static int attempts, pci_busy, napi, tx_freed, retries, unsafe_first;
static int warp_reset_handler(void *hw, int status);
#define WARP_VERSION(a, b) ((a) * 256 + (b))
#define WARP_VERSION_CODE 0x0301
#define WIFI_ERR_RECOV_STOP_PDMA0 1
#define warp_dma_handler(hw, op) (assert(!attempts), 0)
#define xchg(p, val) __atomic_exchange_n(p, val, __ATOMIC_SEQ_CST)
#define dev_warn(...) ((void)0)
#define bus_set(t, a, b) ((void)(t))
#define bus_clear(t, a, b) ((void)(t))
#define bus_read(t, a) (attempts <= pci_busy)
#define udelay(us) ((void)0)
#define WF_WFDMA_EXT_WRAP_CSR_WFDMA_HIF_MISC_HIF_BUSY_MASK 1
#define _mt7992_pdma_pause(t) (++attempts)
#define _mt7992_pdma_irq_disable(t) ((void)0)
#define pci_chip_dma_disable(t) mt7992_pdma_disable(t)
#define WRITE_ONCE(a, b) ((a) = (b))
#define pci_dma_queue_napi_exit(t, q) (++napi)
#define pci_dma_exit_tx_queue(t, q) (++tx_freed)
"""
code += "".join(functions("bus.h", "mtk_bus_dma_unsafe"))
code += "".join(functions("bus/mtk_wed.c", """
    wed_set_dma_unsafe wed_stop_dma wed_remove_client wed_preinit_device wed_exit_device wed_stop"""))
code += "".join(functions("chips/mt7992/mt7992.c", """
    _mt7992_pdma_poll _mt7992_pdma_disable mt7992_pdma_disable"""))
code += "".join(functions("bus/mtk_pci_dma.c", """
    pci_dma_stop pci_dma_sw_exit_tx_queue
    pci_dma_exit_device pci_dma_tx_free_cb pci_dma_rx_free_cb
    pci_dma_exit_rx_event_queue pci_dma_exit_rx_data_queue"""))
code += "".join(functions("bus/mtk_rro.c", "rro_exit_msdu_page_hash rro_sw_exit"))
code += "".join(functions("tk_mgmt.c", "mtk_tk_dma_unsafe mtk_tk_init mtk_tk_exit"))
code += r"""
static void warp_ring_exit(void *hw)
{
    assert(!sw && !hw_exit && !retries);
    if (drained)
        retries++;
    else
        assert(!attempts);
    wed_set_dma_unsafe(hw, drained ? unsafe_retry : unsafe_first);
    assert(wed_stop_dma(hw) == (pci_busy == 2 ? -EIO : 0));
}
static int warp_reset_handler(void *hw, int status)
{
    assert(status == WIFI_ERR_RECOV_STOP_PDMA0);
    warp_ring_exit(hw);
    return mtk_bus_dma_unsafe(hw) ? -EIO : 0;
}
static void warp_client_remove(void *hw)
{
    assert(drained && sw && !removed);
    removed++;
}
static int preinit(void *hw) { startup++; return 0; }

static void exercise(int l1, int failed, int sibling)
{
    struct dma_ops ops = { pci_dma_exit_device, preinit, pci_dma_stop };
    struct hw_rro_cfg cfg;
    struct wed_trans t = { .dma_ops = &ops, .irq = 4, .enable = 1,
                           .pci.rro_mode = 1, .pci.rro_cfg = &cfg };
    struct mtk_bus_trans other = { .next = &t.pci.parent };
    struct mtk_hw_dev dev = { .bus_trans = &other, .state = l1 ? BIT(HWIFI_STATE_RESET) : 0 };
    struct pci_dma_cb pkt = { .pkt = &pkt };
    struct pci_rx_queue rx = { .q.cb = &pkt, .q.q_size = 1, .q.desc_ring.alloc_va = &pkt };
    struct pci_tx_queue tx = { .q.desc_ring.alloc_va = &pkt };
    int unsafe = failed == 2 || pci_busy == 2;

    t.pci.parent.dev = other.dev = &dev;
    drained = removed = sw = hw_exit = startup = freed_pages = unmapped = 0;
    meta = coherent = ddr = dbg = bias = token_free = token_init = 0;
    t.pci.txq = &tx;
    t.pci.txq_num = 1;
    unsafe_first = failed != 0;
    unsafe_retry = failed == 2;
    attempts = napi = tx_freed = retries = 0;
    wed_set_dma_unsafe(&other, sibling);
    assert(!wed_stop_dma(&t) && !attempts);
    wed_stop(&t);
    assert(!t.stop_pending);
    assert(attempts == (pci_busy ? 2 : 1));
    assert(test_bit(HWIFI_STATE_RESET_FAILED, &dev.state) == (l1 && (pci_busy == 2 || failed)));
    wed_exit_device(&t);
    assert(attempts == (pci_busy ? 2 : 1));
    assert(removed == (!l1 || unsafe) && drained == 1 && retries == !!failed);
    pci_dma_sw_exit_tx_queue(&t.pci);
    assert(napi == 1 && tx_freed == (pci_busy != 2));
    assert(hw_exit == !unsafe && sw == 1);
    assert(mtk_bus_dma_unsafe(&t.pci.parent) == unsafe);
    pci_dma_exit_rx_event_queue(&t.pci, &rx);
    pkt.pkt = &pkt;
    pci_dma_exit_rx_data_queue(&t.pci, &rx);
    rro_sw_exit(&t.pci);
    assert(bias == 2 && dbg == 1 && ddr == !unsafe);
    assert(freed_pages == (unsafe ? 0 : 3) && unmapped == freed_pages);
    mtk_tk_exit(&dev);
    assert(token_free == (unsafe || sibling ? 0 : 3));
    assert(mtk_tk_init(&dev) == (unsafe || sibling ? -EIO : 0));
    assert(token_init == (unsafe || sibling ? 0 : 4));
    assert(wed_preinit_device(&t) == (unsafe ? -EIO : 0));
    assert(startup == !unsafe);

    /* Resource release can run after the slave has lost its master. */
    t.pci.parent.dev = NULL;
    pci_dma_rx_free_cb(&t.pci, &rx, 1);
    pci_dma_tx_free_cb(&t.pci, &tx, 1);
    assert(meta == 3 && coherent == (unsafe ? 0 : 2));
}
int main(void)
{
    for (int l1 = 0; l1 < 2; l1++)
        for (int failed = 0; failed < 3; failed++)
            for (int sibling = 0; sibling < 2; sibling++)
                for (pci_busy = 0; pci_busy < 3; pci_busy++)
                    exercise(l1, failed, sibling);
    puts("WED PCI, RRO and shared token ownership passed 36 stop and retry cases");
}
"""

with tempfile.TemporaryDirectory() as directory:
    exe = Path(directory) / "warp_hif"
    subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    subprocess.run([exe], check=True, timeout=5)
