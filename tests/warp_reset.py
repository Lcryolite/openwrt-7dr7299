#!/usr/bin/env python3
"""Run the MT7988 WARP reset and ring startup code against scripted MMIO."""

import re
import subprocess
import tempfile
from pathlib import Path

src = Path(__file__).resolve().parents[1] / "package/mtk/drivers/warp/src"
regs = src / "regs/reg_v3"
hardware = (regs / "warp_hw.c").read_text()
main = (src / "warp_main.c").read_text()


def function(source, name):
    first = re.search(rf"^(?:static )?(?:int|void)\s+{name}\(", source, re.M).start()
    return source[first:source.index("\n}", first) + 2] + "\n"


code = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include "wed_hw.h"
typedef unsigned int u32;
typedef unsigned char u8;
#define BIT(i) (1U << (i))
#define WED_RX_D_SUPPORT
#define WED_HW_TX_SUPPORT
#define WED_INTER_AGENT_SUPPORT
#define WED_RX_HW_RRO_2_0
#define CONFIG_WARP_V3
#define WED_RX_HW_RRO_3_0
#define WED_HIF_TXD_SUPPORT
#define WIFI_HW_CAP_RRO_3_0 0
#define WIFI_HW_CAP_RRO_3_1 1
#define cpu_to_le32(x) (x)
#define WED_RING_OFFSET 16
#define WIFI_ERR_RECOV_STOP_PDMA0 1
#define WIFI_ETH_ERR_STOP_WED_RX_TRAFFIC 2
#define WIFI_ETH_ERR_START_WED_RX_TRAFFIC 3
#define WARP_DMA_DISABLE 0
#define WARP_RESET_INTERFACE 2
#define WO_STATE_WF_RESET 7
#define WO_STATE_ENABLE 2
#define WO_STATE_HALT 4
#define warp_dbg(...) ((void)0)
#define dev_err(...) ((void)0)
#define udelay(us) ((void)0)
#define WARP_RESET_IDX_ONLY 0
#define WARP_RESET_IDX_MODULE 1
#define WARP_DMA_RX_DISABLE 5
struct wdma_tx_ctrl { int tx_ring_ctrl; };
struct wdma_rx_ctrl { int rx_ring_ctrl; };
struct wdma_res_ctrl { struct wdma_tx_ctrl tx_ctrl; struct wdma_rx_ctrl rx_ctrl; };
struct wdma_entry { struct wdma_res_ctrl res_ctrl; u32 wdma_tx_port; };
struct warp_rx_ring { unsigned long long cb_alloc_pa; bool spare; void *hw_desc_base_va; u32 ring_lens; };
struct wed_rx_ring_ctrl { int ring_num; struct warp_rx_ring ring[3]; };
struct wed_entry {
    struct warp_entry *warp;
    struct { struct { struct wed_rx_ring_ctrl rro_data_ring_ctrl, rro_page_ring_ctrl,
                      rro_ind_cmd_ring_ctrl; } rx_ctrl; } res_ctrl;
};
struct wifi_ops { void (*set_attach)(void *, bool); int (*stop_dma)(void *); };
struct rro_ctrl {
    int se_group_num;
    u32 ack_sn_cr, max_win_sz, particular_se_id, particular_se_base, se_base[2];
};
struct wifi_hw { void *priv; u32 hw_cap, base_phy_addr; struct rro_ctrl rro_ctl; };
#define IS_WED_HW_CAP(w, cap) 0
struct wifi_entry { struct wifi_hw hw; struct wifi_ops *ops; };
struct platform_device;
struct warp_entry {
    struct wdma_entry wdma;
    struct wed_entry wed;
    struct wifi_entry wifi;
    struct { struct { int cur_state; } wo_ctrl; } woif;
    int ring_lock;
    bool eint_enabled, dma_unsafe;
};
static struct warp_entry warp;
static struct wifi_ops ops;
static u32 reg[4096], reads[4096], clear_at[4096], resets;
static int fail_reset, attempts, rewrites, ingress, fifo_busy;
static int pools, irqs, ack, rollback, steps, failures, flush, ccif_freed;

static int pn_stuck = -1, pn_writes, group_stuck = -1, ready_at = 1;
static u32 read_reg(u32 addr)
{
    assert(addr < 4096 && ++reads[addr] < 1000);
    if (addr == ADDR_ELEM_BASE_TBL_CONF && (reg[addr] & 0x7f) != group_stuck &&
        reads[addr] == ready_at)
        reg[addr] |= BIT(ADDR_ELEM_BASE_TBL_CONF_FLD_WR_RDY);
    if (addr == PN_CONF_0 && (reg[addr] & 0xfff) != pn_stuck && reads[addr] == ready_at)
        reg[addr] |= BIT(PN_CONF_0_FLD_PN_WR_RDY);
    if (reads[addr] == clear_at[addr])
        reg[addr] &= addr == WED_MOD_RST ? 0 : ~BIT(26);
    return reg[addr];
}
static void write_reg(u32 addr, u32 val)
{
    assert(addr < 4096);
    reg[addr] = val;
    if (addr == ADDR_ELEM_BASE_TBL_CONF || addr == PN_CONF_0)
        reads[addr] = 0;
    if (addr == PN_CONF_0)
        pn_writes++;
    if (addr == WED_MOD_RST)
        resets |= val;
}
#define warp_io_write32(w, addr, val) write_reg(addr, val)
#define warp_io_read32(w, addr, p) (*(p) = read_reg(addr))
#define WHNAT_RESET(w, addr, val) write_reg(addr, val)
static int wed_agt_dis_ck(struct wed_entry *wed, u32 addr, u32 bit)
{
    if (addr == WED_WDMA_RX_PREF_CFG && bit == WED_WDMA_RX_PREF_CFG_FLD_DDONE2_BUSY)
        assert(!(reg[addr] & BIT(WED_WDMA_RX_PREF_CFG_FLD_ENABLE)));
    return 0;
}
#define wdma_tx_drv_fifo_check(w) (fifo_busy ? -EBUSY : 0)
#define wdma_tx_ring_poll_to_idle(w, t) ((void)(t), 0)
#define wdma_rx_ring_poll_to_idle(w, r) ((void)(r), 0)
#define wdma_tx_glo_busy_check(w) 0
#define wdma_rx_glo_busy_check(w) 0
#define rtqm_igrs_ctrl(w, v) (ingress = (v))
#define rtqm_ppe_feedback_ctrl(w, v) ((void)0)
#define rtqm_dmad_mod_ctrl(w, v) ((void)0)
#define rtqm_age_out_ctrl(w, v) ((void)0)
#define rtqm_flush_pkt(w) (++flush, 0)
static int stop_stage(int n, int op)
{
    assert(op == WARP_DMA_RX_DISABLE && ++steps == n);
    return failures & BIT(n-1) ? -EBUSY : 0;
}
#define wdma_pref_ctrl(w, op) stop_stage(1, op)
#define wdma_dma_ctrl(w, op) stop_stage(2, op)
#define wdma_wrbk_ctrl(w, op) stop_stage(3, op)

#define guard(type) (void)
#define warp_bus_get() NULL
static bool check_and_update_warp(struct warp_entry **w, struct wed_entry **e,
                                  struct wdma_entry **d, struct wifi_entry **f, void *p)
{
    assert(p == &warp);
    *w = &warp;
    *e = &warp.wed;
    *d = &warp.wdma;
    *f = &warp.wifi;
    return true;
}
#define warp_wdma_ring_init_hw(w, d) ((void)0)
#define warp_wed_init_hw(w, d) ((void)0)
#define warp_wdma_init_hw(w, d, i) ((void)0)
#define wed_txbm_init(w, h) (++pools, 0)
#define wed_rx_bm_init(w, h) (++pools, 0)
#define hif_txd_init(w) (++pools, 0)
#define hif_txd_init_hw(w, f) ((void)0)
#define wed_rx_page_bm_init(w, h) (++pools, 0)
#define warp_rx_page_bm_init_hw(w, f) ((void)0)
#define dma_wmb() ((void)0)
#define warp_tx_bm_init_hw(w, f) ((void)0)
#define warp_rx_data_ring_init_hw(w, f) ((void)0)
#define warp_rx_bm_init_hw(w, f) ((void)0)
#define warp_rx_rro_init_hw(w, f) ((void)0)
#define warp_set_rrocfg(w, i, h) (++ack, 0)
#define warp_eint_init_hw(w) ((void)0)
#define WRITE_ONCE(k, v) ((k) = (v))
#define warp_eint_ctrl_hw(w, v) (irqs += (v))
#define warp_int_ctrl_hw(w, f, d, a, v, b, i) ((void)(bus), irqs += (v))
static int pci_stop_error, pci_stops;
static int stop_dma(void *priv)
{
    assert(priv == &warp && attempts && !rewrites && pools == 4);
    pci_stops++;
    return pci_stop_error;
}
static int warp_reset_hw(struct wed_entry *wed, int type)
{
    assert(!ccif_freed);
    attempts |= BIT(type);
    if (type == WARP_RESET_INTERFACE) {
        ++rollback;
        warp.dma_unsafe = !!(fail_reset & BIT(type));
        warp.woif.wo_ctrl.cur_state = warp.dma_unsafe ? WO_STATE_WF_RESET : WO_STATE_HALT;
        if (pci_stop_error) {
            warp.dma_unsafe = true;
            return pci_stop_error;
        }
    }
    return fail_reset & BIT(type) ? -EIO : 0;
}
#define wed_rx_ring_reset(w) (++rewrites)
#define wed_tx_ring_reset(w) (++rewrites)
#define wdma_tx_ring_reset(d) (++rewrites)
#define warp_stop_hw(w, d, t) 0
#define warp_restore_hw(w, d, t) ((void)0)
#define warp_entry_get_by_privdata(p) (p)
#define warp_dma_ctrl_hw(w, cfg) 0
#define hif_txd_exit(w) wed_rx_bm_exit(w)
#define wed_rx_page_bm_exit(w) wed_rx_bm_exit(w)
#define wed_rx_bm_exit(w) do { if (pools) --pools; } while (0)
#define wed_txbm_exit(w) wed_rx_bm_exit(w)
#define synchronize_irq(...) ((void)0)
static struct warp_entry *warp_entry_get_by_pdev(struct platform_device *p) { return &warp; }
#define wo_proc_exit(w) ((void)0)
#define wo_exep_proc_exit(w) ((void)0)
#define woif_exit(wo) (assert((wo)->wo_ctrl.cur_state == WO_STATE_HALT && !pools), ++ccif_freed)
#define warp_disconnect_wifi(w) ((void)0)
#define wdma_entry_proc_exit(w, d) ((void)(d))
#define wdma_exit(p, d) ((void)(d))
#define rxbm_proc_exit(w, e) ((void)(e))
#define wed_entry_proc_exit(w, e) ((void)(e))
#define wed_exit(p, e) ((void)(e))
#define warp_entry_release_pdev(w) ((void)0)
#define warp_msg_deinit(idx) ((void)0)
"""
code += re.search(r"^#define WED_POLL_MAX .*", (src / "warp_hw.h").read_text(), re.M)[0] + "\n"
for name in ("wed_wait_clear", "wdma_ctrl", "reset_wed_rx_drv", "reset_wed_rx_rro_drv",
             "reset_wed_rx_dma", "reset_wed_rx_rro", "reset_wed_rx_bm", "reset_wed_rx_page_bm",
             "stop_rx_traffic", "warp_rx_route_qm_init_hw",
             "warp_rx_ind_cmd_conf_init_hw", "warp_rx_addr_elem_init_hw",
             "warp_rx_pn_chk_set_hw", "warp_rx_pn_chk_init_hw", "warp_rx_ind_cmd_init_hw",
             "warp_rx_rro_data_ring_init_hw", "warp_rx_rro_page_ring_init_hw"):
    code += function(hardware, name)
for name in ("warp_wpdma_ring_init_hw", "warp_free_pools", "warp_ring_init", "warp_stop_eint",
             "warp_ring_exit", "warp_remove", "warp_reset_handler", "warp_dma_handler"):
    code += function(main, name)
code += r"""
static int errors;
#define CHECK(expr) do { if (!(expr)) { puts("FAIL: " #expr); ++errors; } } while (0)
int main(void)
{
    warp.wed.warp = &warp;
    warp.wifi.hw.priv = &warp;
    warp.wifi.ops = &ops;
    warp.woif.wo_ctrl.cur_state = WO_STATE_ENABLE;
    clear_at[WED_MOD_RST] = WED_POLL_MAX;
    CHECK(warp_ring_init(&warp) == 0);
    CHECK(reads[WED_MOD_RST] == WED_POLL_MAX && ack == 1 && irqs == 2);
    warp_ring_exit(&warp);
    warp_remove(NULL);
    CHECK(!pools && rollback == 1 && ccif_freed == 1);

    irqs = ack = rollback = ccif_freed = reads[WED_MOD_RST] = clear_at[WED_MOD_RST] = 0;
    warp.woif.wo_ctrl.cur_state = WO_STATE_ENABLE;
    reg[WED_CTRL] = 0;
    CHECK(warp_ring_init(&warp) == -ETIMEDOUT);
    CHECK(!pools && rollback == 1 && !irqs && !ack && !warp.eint_enabled);
    CHECK(!(reg[WED_CTRL] & BIT(WED_CTRL_FLD_WED_RX_ROUTE_QM_EN)));
    warp_remove(NULL);
    CHECK(rollback == 1 && ccif_freed == 1);

    /* Probe succeeded but PCI init failed before the bus started. */
    rollback = ccif_freed = 0;
    warp.woif.wo_ctrl.cur_state = WO_STATE_ENABLE;
    warp_remove(NULL);
    CHECK(rollback == 1 && ccif_freed == 1);

    reg[WED_GLO_CFG] = BIT(WED_GLO_CFG_FLD_RX_DMA_BUSY);
    resets = 0;
    CHECK(reset_wed_rx_dma(&warp.wed, WARP_RESET_IDX_ONLY) == -ETIMEDOUT);
    CHECK(resets == BIT(WED_MOD_RST_FLD_WED_RX_DMA));
    reg[WED_GLO_CFG] = BIT(WED_GLO_CFG_FLD_TX_DMA_EN);
    resets = 0;
    CHECK(!reset_wed_rx_dma(&warp.wed, WARP_RESET_IDX_ONLY));
    CHECK(!resets);
    reg[WED_RRO_RX_HW_STS] = BIT(WED_RRO_RX_HW_STS_FLD_RX_ADDR_ELEM_BUSY);
    CHECK(reset_wed_rx_rro(&warp.wed, WARP_RESET_IDX_ONLY) == -ETIMEDOUT);
    reg[WED_RRO_RX_HW_STS] = 0;
    CHECK(!reset_wed_rx_rro(&warp.wed, WARP_RESET_IDX_ONLY));
    reg[WED_CTRL] = BIT(WED_CTRL_FLD_WED_RX_BM_BUSY);
    CHECK(reset_wed_rx_bm(&warp.wed, WARP_RESET_IDX_ONLY) == -ETIMEDOUT);
    CHECK(!reset_wed_rx_page_bm(&warp.wed, WARP_RESET_IDX_ONLY));
    reg[WED_CTRL] = BIT(WED_CTRL_FLD_WED_RX_PG_BM_BUSY);
    CHECK(reset_wed_rx_page_bm(&warp.wed, WARP_RESET_IDX_ONLY) == -ETIMEDOUT);
    CHECK(!reset_wed_rx_bm(&warp.wed, WARP_RESET_IDX_ONLY));

    reg[WED_CTRL] = BIT(WED_CTRL_FLD_WED_TX_BM_EN) | BIT(WED_CTRL_FLD_WDMA_INT_AGT_EN);
    reset_wed_rx_drv(&warp.wed, WARP_RESET_IDX_MODULE);
    CHECK(reg[WED_CTRL] == BIT(WED_CTRL_FLD_WED_TX_BM_EN));
    reg[WED_WDMA_RX_PREF_CFG] = BIT(WED_WDMA_RX_PREF_CFG_FLD_ENABLE);
    reset_wed_rx_drv(&warp.wed, WARP_RESET_IDX_ONLY);
    CHECK(reg[WED_WDMA_RX_PREF_CFG] & BIT(WED_WDMA_RX_PREF_CFG_FLD_ENABLE));

    const unsigned int pg = RRO_MSDU_PG_RING2_CFG1, data = RRO_RX_D_RING_CFG_ADDR_2;
    clear_at[pg] = clear_at[data] = 1 + WED_POLL_MAX;
    CHECK(!reset_wed_rx_rro_drv(&warp.wed, WARP_RESET_IDX_ONLY));
    CHECK(reads[data] == clear_at[data]);
    reads[pg] = reads[data] = clear_at[pg] = 0;
    CHECK(reset_wed_rx_rro_drv(&warp.wed, WARP_RESET_IDX_MODULE) == -ETIMEDOUT);
    CHECK(reads[data] == clear_at[data]);

    /* With RRO 3 enabled, either stuck CLR must abort before publishing rings. */
    ccif_freed = 0;
    warp.wifi.hw.hw_cap = BIT(WIFI_HW_CAP_RRO_3_0);
    warp.wed.res_ctrl.rx_ctrl.rro_data_ring_ctrl.ring_num = 2;
    warp.wed.res_ctrl.rx_ctrl.rro_page_ring_ctrl.ring_num = 3;
    for (int stuck = 0; stuck < 2; stuck++) {
        warp.woif.wo_ctrl.cur_state = WO_STATE_ENABLE;
        reads[pg] = reads[data] = 0;
        reg[pg] = reg[data] = 0x1403;
        clear_at[data] = stuck ? 2 : 0;
        clear_at[pg] = stuck ? 0 : 2;
        CHECK(warp_ring_init(&warp) == -ETIMEDOUT);
        CHECK(!pools && !ack && !irqs && !warp.eint_enabled);
        CHECK(reads[pg] == (stuck ? 1 + WED_POLL_MAX : 0));
    }

    struct wed_rx_ring_ctrl *ind = &warp.wed.res_ctrl.rx_ctrl.rro_ind_cmd_ring_ctrl;
    ind->ring_num = 1;
    ind->ring[0].ring_lens = 256;
    warp.wifi.hw.rro_ctl.se_group_num = 2;
    for (int fault = 0; fault < 4; fault++) {
        warp.woif.wo_ctrl.cur_state = WO_STATE_ENABLE;
        reads[pg] = reads[data] = pn_writes = 0;
        clear_at[data] = clear_at[pg] = 2;
        ind->ring[0].cb_alloc_pa = fault == 0 ? 1 : 0x1000;
        warp.wifi.hw.rro_ctl.max_win_sz = fault == 1 ? 33 : 256;
        group_stuck = fault == 2 ? 1 : -1;
        pn_stuck = fault == 3 ? 17 : -1;
        CHECK(warp_ring_init(&warp) == (fault < 2 ? -EINVAL : -ETIMEDOUT));
        CHECK(!pools && !ack && !irqs && !warp.eint_enabled);
        CHECK(!(reg[WED_CTRL] & BIT(WED_CTRL_FLD_WED_RX_IND_CMD_EN)));
        CHECK(pn_writes == (fault == 3 ? 18 : 0));
    }
    pn_writes = 0;
    pn_stuck = -1;
    reg[IND_CMD_0_CTRL_2] = 0xfffff;
    ready_at = WED_POLL_MAX;
    CHECK(!warp_rx_ind_cmd_init_hw(&warp.wed, &warp.wifi));
    CHECK(pn_writes == 1024 && (reg[IND_CMD_0_CTRL_2] & 0xf0ff0) == 256);
    CHECK(reg[WED_CTRL] & BIT(WED_CTRL_FLD_WED_RX_IND_CMD_EN));
    ready_at = 1;

    /* A failed module reset cannot recycle live buffers or restart a halted WO. */
    ops.stop_dma = stop_dma;
    for (int n = 0; n < 4; n++) {
        warp.woif.wo_ctrl.cur_state = WO_STATE_ENABLE;
        reads[pg] = reads[data] = reads[WED_MOD_RST] = 0;
        clear_at[data] = clear_at[pg] = 2;
        clear_at[WED_MOD_RST] = 1;
        CHECK(warp_ring_init(&warp) == 0 && pools == 4);
        CHECK(warp_ring_init(&warp) == -EBUSY);
        rewrites = attempts = 0;
        fail_reset = BIT(n) - 1;
        CHECK(warp_reset_handler(&warp, WIFI_ERR_RECOV_STOP_PDMA0) == (n < 2 ? 0 : -EIO));
        CHECK(attempts == (n == 0 ? 1 : n == 1 ? 3 : 7));
        CHECK(rewrites == (n < 2 ? 3 : 0));
        CHECK(pools == (n == 3 ? 4 : 0));
        CHECK(warp_dma_handler(&warp, 3) == -EIO);
        if (n >= 2)
            CHECK(warp_ring_init(&warp) == -EIO);
        fail_reset = 0;
        if (n == 3)
            warp_ring_exit(&warp);
        CHECK(!pools && !warp.dma_unsafe);
    }
    CHECK(pci_stops == 4);

    /* WED reset succeeds, but PCI still holds the WED ring addresses. */
    warp.woif.wo_ctrl.cur_state = WO_STATE_ENABLE;
    reads[pg] = reads[data] = reads[WED_MOD_RST] = 0;
    CHECK(!warp_ring_init(&warp) && pools == 4);
    rewrites = attempts = 0;
    pci_stop_error = -EIO;
    CHECK(warp_reset_handler(&warp, WIFI_ERR_RECOV_STOP_PDMA0) == -EIO);
    CHECK(pci_stops == 5 && attempts == (BIT(WARP_RESET_IDX_ONLY) | BIT(WARP_RESET_INTERFACE)));
    CHECK(warp.woif.wo_ctrl.cur_state == WO_STATE_HALT && warp.dma_unsafe);
    CHECK(!rewrites && pools == 4 && warp_ring_init(&warp) == -EIO);

    fifo_busy = 1;
    CHECK(stop_rx_traffic(&warp.wed, &warp.wdma) == -EBUSY && ingress == 1);
    fifo_busy = 0;
    for (failures = 0; failures < 8; failures++) {
        ingress = 1;
        flush = steps = 0;
        CHECK(stop_rx_traffic(&warp.wed, &warp.wdma) == (failures ? -EBUSY : 0));
        CHECK(steps == 3 && flush == !failures && !ingress);
    }
    if (!errors)
        puts("WARP L1 escalation, RRO 3 startup rollback, CCIF teardown and all 8 WDMA stop combinations passed");
    return !!errors;
}
"""

with tempfile.TemporaryDirectory() as directory:
    exe = Path(directory) / "warp_reset"
    subprocess.run(["cc", "-Wall", "-Werror", "-I", regs, "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    subprocess.run([exe], check=True, timeout=5)
