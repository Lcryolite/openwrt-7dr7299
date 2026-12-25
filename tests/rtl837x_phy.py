#!/usr/bin/env python3
"""Fault-inject the actual RTL8372N PHY patch against a host MDIO stub."""

import subprocess
import tempfile
from pathlib import Path

driver = Path(__file__).resolve().parents[1] / "package/kernel/rtl837x-dsa/src/rtl837x_intphy_patch.c"
phy = driver.read_text().split('#include "rtl837x.h"')[1].split("int patch_phy_v009(")[0]
test = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef uint16_t u16;
#define __maybe_unused __attribute__((unused))
#define BIT(n) (1u << (n))
#define __GENMASK(h,l) ((BIT((h)+1) - 1) & ~(BIT(l) - 1))
#define dev_dbg(...) ((void)0)
#define dev_info(...) ((void)0)
#define dev_err(...) ((void)0)
#define read_poll_timeout(op, value, done, sleep, limit, before, ...) \
    ((value) = op(__VA_ARGS__), (done) ? 0 : -ETIMEDOUT)

struct rtl837x_priv {
    int count, fail, failed_port;
    u16 addr[8], request[8], lock[8];
    unsigned int marked, current, incompatible;
};

static int fail_io(struct rtl837x_priv *bus, int p)
{
    assert(p >= 4 && p <= 7);
    if (++bus->count != bus->fail)
        return 0;
    bus->failed_port = p;
    return -EIO;
}

static int rtl837x_phy_bits_read_c45(struct rtl837x_priv *bus, int p, int mmd,
                                    int reg, u16 mask, u16 *val)
{
    if (fail_io(bus, p))
        return -EIO;
    switch (reg) {
    case 0xa438: *val = (bus->incompatible & BIT(p)) ? 1 : 2; break;
    case 0xb800: *val = bus->request[p]; break;
    case 0xa600: *val = bus->lock[p]; break;
    default: assert(false);
    }
    return 0;
}

static int rtl837x_phy_read_c45(struct rtl837x_priv *bus, int p, int mmd, int reg, u16 *val)
{
    if (fail_io(bus, p))
        return -EIO;
    assert(reg == 0xa438 && bus->addr[p] == 0x801e);
    *val = (bus->current & BIT(p)) ? 8 : 0;
    return 0;
}

static int rtl837x_phy_bits_write_c45(struct rtl837x_priv *bus, int p, int mmd,
                                     int reg, u16 mask, u16 val)
{
    if (fail_io(bus, p))
        return -EIO;
    if (reg == 0xb820 && mask == BIT(4))
        bus->request[p] = val;
    if (reg == 0xa4a0 && mask == BIT(10))
        bus->lock[p] = val;
    return 0;
}

static int rtl837x_phy_write_c45(struct rtl837x_priv *bus, int p, int mmd, int reg, u16 val)
{
    if (fail_io(bus, p))
        return -EIO;
    if (reg == 0xa436)
        bus->addr[p] = val;
    if (reg == 0xa438 && bus->addr[p] == 0x801e) {
        assert(val == 8 && !bus->lock[p] && !bus->request[p]);
        bus->marked |= BIT(p);
    }
    return 0;
}
""" + phy + r"""
int main(void)
{
    struct rtl837x_priv good = {}, skipped = {.current = BIT(5), .incompatible = BIT(7)};
    assert(patch_phys_v008(&good, 0xf0) == 0 && good.marked == 0xf0);
    for (int i = 1; i <= good.count; i++) {
        struct rtl837x_priv bus = {.fail = i};
        assert(patch_phys_v008(&bus, 0xf0) == -EIO);
        assert(bus.failed_port && !(bus.marked & BIT(bus.failed_port)));
        for (int p = 4; p <= 7; p++) {
            if (p < bus.failed_port)
                assert(bus.marked & BIT(p));
            if (p != bus.failed_port)
                assert(!bus.lock[p]);
        }
    }
    assert(patch_phys_v008(&skipped, 0xf0) == 0 && skipped.marked == 0x50);
    printf("PASS: RTL8372N v008 success, skip and %d individual MDIO failures\n", good.count);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    binary = Path(tmp) / "rtl837x_phy"
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-O2", "-x", "c", "-", "-o", binary],
                   input=test, text=True, check=True)
    subprocess.run([binary], check=True)
