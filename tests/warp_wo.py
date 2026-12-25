#!/usr/bin/env python3
"""Inject MT7988 WO boot, shutdown and posted-write failures into driver code."""

import re
import subprocess
import tempfile
from pathlib import Path

src = Path(__file__).resolve().parents[1] / "package/mtk/drivers/warp/src"
regs = src / "regs/reg_v3"


def functions(path, names):
    source = path.read_text()
    for name in names.split():
        start = re.search(rf"^(?:static )?(?:int32_t|int|void)\s+{name}\(", source, re.M).start()
        yield source[start:source.index("\n}", start) + 2] + "\n"


code = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "wed_hw.h"
#include "wox_mcu_cfg_ls.h"
typedef unsigned int u32;
typedef unsigned char u8;
typedef size_t resource_size_t;
struct completion {};
struct wed_entry;
#define _WARP_UTILITY_H_
#include "mcu/warp_fwdl.h"
#define CONFIG_WARP_V3
#define WED_HW_TX_SUPPORT
#define WED_HW_RX_SUPPORT
#define WED_RX_HW_RRO_2_0
#define BIT(i) (1U << (i))
#define WED_POLL_MAX 100
#define WARP_WED_NUM 3
#define WARP_CHIP_SET "mt7988"
#define WED_DUMMY_CR_FWDL 0
#define WOCPU_BOOT_DEV_NODE 3
#define WOCPU_DATA_DEV_NODE 2
#define FW_DL_TIMEOUT 3
#define WARP_ALREADY_DONE_STATUS 1
#define WARP_FAIL_STATUS (-1)
#define WARP_OK_STATUS 0
#define warp_dbg(...) ((void)0)
#define dev_warn(...) ((void)0)
#define dev_err(...) ((void)0)
#define usleep_range(...) (jiffies++)
#define udelay(...) ((void)0)
#define time_before(a,b) ((a) < (b))
#define warp_get_wo_emi_node(idx) 0
#define warp_get_wo_ilm_node(idx) 1
#define warp_get_dts_idx(p) (*(p) = 0)
#define container_of(p,t,m) ((t *)((char *)(p) - offsetof(t, m)))
enum { WO_STATE_UNDEFINED, WO_STATE_INIT, WO_STATE_ENABLE, WO_STATE_DISABLE,
       WO_STATE_HALT, WO_STATE_GATING, WO_STATE_SER_RESET, WO_STATE_WF_RESET };
struct warp_wo_ctrl { u8 cur_state, prev_state; };
struct woif_entry { struct warp_fwdl_ctrl fwdl_ctrl; struct warp_wo_ctrl wo_ctrl; int idx, bus; };
struct wed_entry { struct warp_entry *warp; int ver, sub_ver; };
struct wifi_ops { void (*set_dma_unsafe)(void *, bool); int (*stop_dma)(void *); };
struct warp_entry {
    struct woif_entry woif;
    struct wed_entry wed;
    struct { struct wifi_ops *ops; struct { void *priv; } hw; } wifi;
    u8 idx;
    bool dma_unsafe;
    int pdriver;
};
static int published;
static void notify(void *hw, bool unsafe)
{
    assert(hw);
    published = unsafe;
}
static int pci_stop(void *hw);
static struct wifi_ops ops = { .set_dma_unsafe = notify, .stop_dma = pci_stop };
struct wdma_entry {};
struct warp_bus {};
struct firmware { u8 *data; size_t size; };
static struct firmware test_fw;
static struct wo_fwdl_host_mode_ctrl *wo_host_exist;
static struct warp_fwdl_ops host_mode_fwdl_ops;
static unsigned long jiffies;
static int idx, drained, rings, logs, pending, stops, beats, maps;
static u32 windows[3][1024];
enum { NORMAL, BUSY_HALT, NO_ACK, TIMEOUT, BAD_WINDOW, BAD_FW, READ_ERR,
       TIMEOUT_STUCK, HALT_STUCK, WED_BUSY, TX_BUSY, RX_BUSY, PCI_BUSY, END };
static int fault;
static int pci_stop(void *hw)
{
    assert(published != -1 && stops && !pending);
    return fault == PCI_BUSY ? -EIO : 0;
}
static int get_region_info(struct fwdl_region *r, int node, u8 slot)
{
    r->base_addr = windows[slot];
    r->base_addr_pa = 0x15194000 + slot * 0x100000 + (fault == BAD_WINDOW);
    r->size = 4096;
    maps++;
    return 0;
}
static void iounmap(void *p) { assert(!pending && maps > 0); maps--; }
static void fwdl_io_write32(struct warp_fwdl_ctrl *ctrl, u32 reg, u32 value)
{
    assert(ctrl->boot_setting.base_addr == windows[idx] && reg < 4096);
    if (reg == 0x50 && !(value & BIT(5))) {
        pending = 1;
        stops++;
        if (fault == TIMEOUT_STUCK || fault == HALT_STUCK)
            return;
    }
    windows[idx][reg / 4] = value;
}
static void fwdl_io_read32(struct warp_fwdl_ctrl *ctrl, u32 reg, u32 *value)
{
    assert(ctrl->boot_setting.base_addr == windows[idx] && reg < 4096);
    if (reg == 0x50)
        pending = 0;
    if (reg == 0x200)
        beats++;
    *value = windows[idx][reg / 4];
}
#define warp_dummy_cr_set(w, r, n) ((n) == idx + 1 ? 0 : -EINVAL)
#define warp_dummy_cr_get(w, r, v) (*(v) = fault == TIMEOUT || fault == TIMEOUT_STUCK, fault == READ_ERR ? -EIO : 0)
#define request_firmware_direct(f, name, dev) (*(f) = &test_fw, 0)
#define release_firmware(f) ((void)(f))
#define warp_load_regions(c, data, size) (fault == BAD_FW ? -EINVAL : 0)
#define warp_io_write32(w, reg, v) assert((reg) == WED_MOD_RST && (v) == BIT(WED_MOD_RST_FLD_WED))
#define warp_io_read32(w, reg, v) (*(v) = fault == WED_BUSY ? BIT(WED_MOD_RST_FLD_WED) : 0)
#define wdma_pse_port_config_state(n, en) assert((n) == idx && !(en))
#define reset_wdma_rx(w) (fault == RX_BUSY)
#define reset_wdma_tx(w) (fault == TX_BUSY)
#define woif_bus_init(...) 0
#define woif_bus_exit(...) (drained++)
#define bus_ring_exit(...) do { assert(!pending && drained); rings++; } while (0)
#define wo_exception_exit(...) (logs++)
#define wo_exception_init(...) ((void)0)
#define wo_log_event_register(...) ((void)0)
#define wo_proc_init(...) ((void)0)
#define wo_exep_proc_init(...) ((void)0)
#define warp_woctrl_send_msg_and_wait_cr(w, s) (fault == NO_ACK ? -ETIMEDOUT : 0)
#define warp_woctrl_wakeup_wo(w, s) (fault == BUSY_HALT ? -ETIMEDOUT : 0)
#define warp_woctrl_send_msg_and_wait_rsp(w, s) 0
int warp_woctrl_enter_state(struct warp_entry *, u8);
"""
code += "".join(functions(regs / "warp_mt7988.c", """
    warp_fwdl_reset warp_wo_reset warp_fwdl_get_wo_heartbeat warp_fwdl_write_start_address"""))
code += "".join(functions(src / "mcu/warp_woctrl.c", """
    warp_woctrl_enter_disable_state warp_woctrl_enter_enable_state warp_woctrl_enter_halt_state
    warp_woctrl_enter_gating_state warp_woctrl_enter_ser_reset_state warp_woctrl_enter_state
    warp_woctrl_init_state"""))
code += "".join(functions(regs / "warp_hw.c", "wed_wait_clear reset_interface"))
fwdl = src / "mcu/warp_fwdl.c"
code += "".join(functions(fwdl, """
    warp_fwdl_ctrl_init_mcu_mode warp_fwdl_write_wed_idx_mcu_mode warp_fwdl_mcu_mode
    warp_fwdl_ready_check_mcu_mode warp_fwdl_ctrl_deinit_mcu_mode warp_fwdl_done_check_mcu_mode
    warp_fwdl_clear_mcu_mode warp_fwdl_clear_host_mode"""))
source = fwdl.read_text()
code += source[source.index("struct warp_fwdl_ops mcu_mode_fwdl_ops ="):source.index("int warp_fwdl(")]
code += "".join(functions(fwdl, "warp_fwdl warp_fwdl_clear"))
code += "".join(functions(src / "warp_main.c", "warp_entry_release"))
code += "".join(functions(src / "mcu/warp_wo.c", "woif_exit woif_init"))
code += r"""
static void exercise(void)
{
    struct warp_entry warp = { .idx = idx, .wed.warp = &warp,
                               .wifi.ops = &ops, .wifi.hw.priv = &warp };
    struct woif_entry *wo = &warp.woif;
    int stuck = fault == TIMEOUT_STUCK || fault == HALT_STUCK;
    int heartbeat = fault == BUSY_HALT || fault == NO_ACK;
    int ret;

    published = -1;
    drained = rings = logs = beats = stops = 0;
    for (int i = 0; i < 3; i++)
        windows[i][0x50 / 4] = 0x8100 | i;
    windows[idx][0x200 / 4] = heartbeat;
    ret = woif_init(&warp, NULL);
    if (fault == BAD_WINDOW || fault == BAD_FW) {
        assert(ret == -EINVAL && !stops && !warp.dma_unsafe);
    } else if (fault == TIMEOUT || fault == TIMEOUT_STUCK || fault == READ_ERR) {
        assert(ret == (fault == TIMEOUT ? -ETIMEDOUT : -EIO));
        assert(stops == 1 && warp.dma_unsafe == stuck);
    } else {
        assert(ret == 0 && maps == 1 && wo->wo_ctrl.cur_state == WO_STATE_ENABLE);
        assert(windows[idx][0x50 / 4] & BIT(5));
        ret = reset_interface(&warp.wed, NULL);
        assert(ret == (fault == WED_BUSY ? -ETIMEDOUT : fault >= HALT_STUCK ? -EIO : 0));
        assert(stops == 1 && !pending && beats == (heartbeat ? 5 : 1));
        assert(wo->wo_ctrl.cur_state == (stuck ? WO_STATE_WF_RESET : WO_STATE_HALT));
        assert(warp.dma_unsafe == (ret != 0));
        assert(published == (ret != 0 && fault != PCI_BUSY));
        woif_exit(wo);
        /* A late heartbeat failure can update state before final SER drain. */
        wo->wo_ctrl.cur_state = WO_STATE_WF_RESET;
        warp_entry_release(&warp);
        if (warp.dma_unsafe)
            warp_fwdl_clear(&warp);
        else
            assert(wo->wo_ctrl.cur_state == WO_STATE_UNDEFINED);
    }
    assert(!maps && !pending && drained == 1 && rings == !stuck);
    assert(logs == (!stuck && wo->fwdl_ctrl.status == WO_FWDL_SUCCESS));
    for (int i = 0; i < 3; i++)
        assert(windows[i][0x50 / 4] == (0x8100 | i | (stuck && idx == i ? BIT(5) : 0)));
}
int main(void)
{
    for (idx = 0; idx < 3; idx++)
        for (fault = NORMAL; fault < END; fault++)
            exercise();
    printf("MT7988 WO0..2 passed %d boot, shutdown and reset readback cases\n", 3 * END);
}
"""

with tempfile.TemporaryDirectory() as directory:
    exe = Path(directory) / "warp_wo"
    subprocess.run(["cc", "-Wall", "-Werror", "-I", regs, "-I", src, "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    subprocess.run([exe], check=True, timeout=5)
