#!/usr/bin/env python3
"""Run the HNAT worker while the bridge still points at the old port."""

import subprocess
import tempfile
from pathlib import Path

driver = (Path(__file__).resolve().parents[1] /
          "target/linux/mediatek/files-6.12/drivers/net/ethernet/mediatek/mtk_hnat/hnat.c").read_text()

code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef uint64_t u64;
typedef int atomic_t;
struct work_struct;
struct llist_node { struct llist_node *next; };
struct hlist_node { int unused; };
#define ATOMIC_INIT(x) (x)
#define atomic_xchg(p,v) __atomic_exchange_n(p,v,__ATOMIC_SEQ_CST)
#define LLIST_HEAD(name) struct llist_node *name
#define llist_del_all(p) atomic_xchg(p,NULL)
#define llist_entry(p,type,member) ((type *)(p))
#define llist_for_each_entry(e,head,member) \
    for (e=(void *)(head); e; e=(void *)e->member.next)
#define llist_for_each_entry_safe(e,t,head,member) \
    for (e=(void *)(head); e && (t=(void *)e->member.next, true); e=t)
#define DECLARE_HASHTABLE(name,bits) unsigned name
#define hash_init(x) ((x)=0)
#define hash_add(x,node,key) ((x)|=(key))
#define hnat_batch_has_mac(b,k) ((b)->macs & (k))
#define kfree(e) (++freed)
"""
code += driver[driver.index("struct hnat_roam_event {"):driver.index("static bool hnat_batch_has_mac(")]
code += driver[driver.index("static LLIST_HEAD(hnat_roam_pending)"):driver.index("static void hnat_roam_work_handler(")]
code += r"""
static int waits, freed;
static unsigned bound = 4;
static bool old_port = true;
static void finish_move(void)
{
    /* The last old-port bind can commit right before the FDB write. */
    if (old_port)
        bound |= 3;
    old_port = false;
}
static inline void synchronize_net(void)
{
    if (++waits == 1) {
        finish_move();
        /* A later allocation failure must wait for its own writer. */
        hnat_roam_flush = 1;
    } else {
        assert(waits == 2);
        bound |= 8;
    }
}
static void hnat_delete_mac_entries(const struct hnat_mac_filter *filter)
{
    bound &= ~(filter->batch ? filter->batch->macs : filter->single);
}
static void foe_clear_all_bind_entries(void) { bound = 0; }
"""
code += driver[driver.index("static void hnat_roam_work_handler("):driver.index("static DECLARE_WORK(hnat_roam_work,")]
code += r"""
int main(void)
{
    struct hnat_roam_event a = {.mac=1}, b = {.mac=2, .pending.next=&a.pending};
    hnat_roam_pending = &b.pending;
    hnat_roam_work_handler(NULL);
    finish_move();
    assert(bound == 4);
    assert(waits == 1 && freed == 2 && hnat_roam_flush);
    hnat_roam_work_handler(NULL);
    assert(waits == 2 && !bound && !hnat_roam_flush);
    hnat_roam_work_handler(NULL);
    assert(waits == 2);
}
"""

with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "hnat_fdb_move"
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-O2", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    subprocess.run([exe], check=True, cwd=tmp)
print("PASS: HNAT FDB moves, deferred allocation failure and empty batch")
