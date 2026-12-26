#!/usr/bin/env python3
"""Exercise the HNAT VLAN notifiers, deferred rearm and final bind under mock RTNL."""

import subprocess
import tempfile
from pathlib import Path

hnat = (Path(__file__).resolve().parents[1] /
        "target/linux/mediatek/files-6.12/drivers/net/ethernet/mediatek/mtk_hnat")
hooks = (hnat / "hnat_nf_hook.c").read_text()
header = (hnat / "hnat.h").read_text()
driver = (hnat / "hnat.c").read_text()


def section(source, start, end):
    first = source.index(start)
    return source[first:source.index(end, first)] + "\n"


code = r"""
#include <assert.h>
#include <limits.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>
typedef uint32_t u32;
enum { NOTIFY_DONE, SWITCHDEV_PORT_OBJ_ADD, SWITCHDEV_PORT_OBJ_DEL, SWITCHDEV_PORT_ATTR_SET,
       SWITCHDEV_OBJ_ID_PORT_VLAN, SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING,
       SWITCHDEV_ATTR_ID_BRIDGE_VLAN_PROTOCOL, SWITCHDEV_ATTR_ID_PORT_VLAN_STATE,
       SWITCHDEV_ATTR_ID_PORT_STP_STATE, SWITCHDEV_ATTR_ID_PORT_BRIDGE_FLAGS };
enum { NETDEV_PRECHANGEUPPER, NETDEV_CHANGEUPPER, NETDEV_GOING_DOWN, NETDEV_DOWN,
       NETDEV_UNREGISTER, NETDEV_CHANGEADDR, NETDEV_CHANGEMTU, NETDEV_CHANGE, NETDEV_UP,
       NETDEV_PRE_CHANGEADDR, NETDEV_PRECHANGEMTU };
enum { BR_LEARNING=1, BR_ISOLATED=2, BR_PORT_LOCKED=4, BR_FLOOD=8 };
struct notifier_block {
    int (*notifier_call)(struct notifier_block *, unsigned long, void *);
    int priority;
};
struct switchdev_attr {
    int id;
    struct net_device *orig_dev;
    union { bool vlan_filtering; struct { unsigned long mask, val; } brport_flags; } u;
};
struct switchdev_notifier_info { struct net_device *dev; };
struct switchdev_notifier_port_attr_info { struct switchdev_notifier_info info; struct switchdev_attr *attr; };
struct switchdev_obj { int id; struct net_device *orig_dev; };
struct switchdev_notifier_port_obj_info { struct switchdev_notifier_info info; struct switchdev_obj *obj; };
struct list_head { struct net_device *dev; };
struct net_device {
    bool user, bridge, carrier;
    struct net_device *real, *master;
    struct list_head uppers[3];
};
#define CONFIG_NET_DSA 1
#define IS_ENABLED(c) (c)
#define fallthrough ((void)0)
#define switchdev_notifier_info_to_dev(p) (((struct switchdev_notifier_info *)(p))->dev)
#define netdev_notifier_info_to_dev(p) (p)
#define dsa_user_dev_check(d) ((d)->user)
#define netif_is_bridge_master(d) ((d)->bridge)
#define netif_carrier_ok(d) ((d)->carrier)
#define is_vlan_dev(d) ((d)->real != NULL)
#define vlan_dev_real_dev(d) ((d)->real)
#define netdev_for_each_upper_dev_rcu(d,u,i) for (i=(d)->uppers; (u=i->dev); ++i)
#define netdev_master_upper_dev_get_rcu(d) (assert(rcu), (d)->master)
enum { MTK_GMAC2_ID=1, MTK_GMAC3_ID=2, NR_GMAC1_PORT=1, NR_GMAC2_PORT=2, NR_GMAC3_PORT=15,
       CFG_PPE_NUM=3, UNBIND=1, BIND=2 };
struct dsa_port;
struct foe_entry { struct { int state, sp; } bfib1; int dp; };
#define udib1 bfib1
static struct net_device mtk, wan, mxl;
static struct eth { struct net_device *netdev[3]; } eth = {{&mtk, &wan, &mxl}};
static struct priv {
    bool dual_dsa, mxl_blocked, mxl_bound, dsa_filter_pending;
    int entry_lock, flush_count;
    int ppe_base[CFG_PPE_NUM][1];
    u32 bind_generation, foe_etry_num;
    struct foe_entry foe_table_cpu[CFG_PPE_NUM][2];
    struct eth *eth;
} hnat = {.eth=&eth, .foe_etry_num=2}, *hnat_priv = &hnat;
static int rtnl, rcu, cache[CFG_PPE_NUM], xlat_pending[CFG_PPE_NUM][2];
static int *lock(int *p) { assert(++*p == 1); return p; }
static void unlock(int **p) { assert(--**p == 0); }
#define guard(kind) guard_##kind
#define guard_spinlock_bh(p) int *held __attribute__((cleanup(unlock))) = lock(p)
#define guard_rtnl() guard_spinlock_bh(&rtnl)
#define guard_rcu() guard_spinlock_bh(&rcu)
#define scoped_guard(kind,p) for (int *l=lock(p); l; unlock(&l), l=NULL)
#define spin_trylock_bh(p) lock(p)
#define spin_unlock_bh(p) assert(--*(p) == 0)
#define lockdep_assert_held(p) assert(*(p))
#define ASSERT_RTNL() assert(rtnl)
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,y) ((x)=(y))
#define unlikely(x) (x)
#define hook_toggle 1
#define timer_pending(t) false
#define CONFIG_MEDIATEK_NETSYS_V3 1
#define entry_hnat_is_bound(e) ((e)->bfib1.state == BIND)
#define hnat_matches_egress(e,gmac,dp_port) (assert(!(dp_port)), (e)->dp == (gmac))
#define __entry_delete(e) (assert(hnat.entry_lock && hnat.mxl_blocked), (e)->bfib1.state=0)
#define hnat_cache_clr(i) (assert(hnat.flush_count && !hnat.entry_lock), ++cache[i])
#define hnat_flow_entry_match(key,foe) true
#define hnat_foe_entry_commit(e,data,s) (assert(hnat.entry_lock), (e)->bfib1.state=(s))
static bool filtering, bypass, mtk_filtering, mtk_bypass;
static void hnat_refresh_dsa(void) { ASSERT_RTNL(); bypass=filtering; mtk_bypass=mtk_filtering; }
static int nf_hnat_netdevice_event(struct notifier_block *nb, unsigned long event, void *ptr)
{
    return 10 + hnat.mxl_blocked;
}
struct work_struct { void (*fn)(struct work_struct *); bool pending; };
#define DECLARE_WORK(name,callback) struct work_struct name = {.fn=callback}
static void schedule_work(struct work_struct *work)
{
    ASSERT_RTNL();
    assert(!hnat.entry_lock && !work->pending);
    if (hnat.mxl_blocked)
        assert(!hnat.mxl_bound);
    else
        assert(hnat.dsa_filter_pending);
    work->pending=true;
}
#define cancel_work_sync(w) ((w)->pending=false)
"""
code += section(header, "static inline void hnat_flush_begin(", "extern int mape_toggle;")
code += section(hooks, "static void foe_clear_gmac_bind_entries(", "static void foe_clear_ethdev_bind_entries(")
code += section(hooks, "bool hnat_mxl_device(", "static bool hnat_board_dsa_user(")
code += r"""
static struct net_device *retired;
static bool hnat_board_dsa_user(struct net_device *dev) { return dev->user; }
static void foe_clear_ethdev_bind_entries(struct net_device *dev) { retired=dev; }
"""
code += section(hooks, "static int hnat_vlan_event(", "static int hnat_dsa_event(")
code += section(driver, "static int hnat_netdevice_event(", "static struct notifier_block nf_hnat_netdevice_nb")
code += r"""
struct file;
#define __user
static int l4s, gmac_mask;
#define l4s_toggle (*(ASSERT_RTNL(), &l4s))
static int kstrtobool_from_user(const char *buf, size_t count, bool *enable)
{
    if (!count || (buf[0]!='0' && buf[0]!='1')) return -1;
    *enable=buf[0]=='1';
    return 0;
}
#define PPE_TB_CFG 0
#define cr_set_field(reg,mask,value) (ASSERT_RTNL(),*(reg)=(value))
static void set_gmac_ppe_fwd(int port, int enable)
{
    ASSERT_RTNL();
    assert(enable && hnat.mxl_blocked);
    gmac_mask |= 1 << port;
}
"""
code += section((hnat / "hnat_debugfs.c").read_text(), "static ssize_t hnat_l4s_toggle_write(",
                "static const struct file_operations hnat_l4s_toggle_fops")
code += r"""
static int commit(struct foe_entry *foe, u32 generation, bool download)
{
"""
code += section(hooks, "if (!spin_trylock_bh(&hnat_priv->entry_lock))", "if (debug_level >= 7)")
code += r"""
    return 0;
}
static void run_work(bool blocked)
{
    assert(rtnl && hnat.mxl_blocked==blocked && hnat_mxl_work.pending);
    rtnl=0;
    hnat_mxl_work.pending=false;
    hnat_mxl_work.fn(&hnat_mxl_work);
    assert(!rtnl && !hnat.entry_lock && !hnat.flush_count && !hnat.mxl_blocked);
    assert(!rcu && !hnat.dsa_filter_pending);
    rtnl=1;
}
static void finish(void) { run_work(true); }
static void vlan(int event, void *info)
{
    assert(hnat_vlan_nb.notifier_call(&hnat_vlan_nb,event,info) == NOTIFY_DONE);
}
int main(void)
{
    struct net_device bridge={.bridge=true}, mtk_bridge={.bridge=true}, other={0};
    struct net_device user={.user=true,.carrier=true,.master=&bridge};
    struct net_device mtk_user={.user=true,.master=&mtk_bridge};
    struct net_device subif={.real=&bridge}, mtk_subif={.real=&mtk_bridge};
    struct switchdev_obj obj={SWITCHDEV_OBJ_ID_PORT_VLAN,&user};
    struct switchdev_notifier_port_obj_info port={{&bridge},&obj};
    struct switchdev_attr attr={SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING,&bridge};
    struct switchdev_notifier_port_attr_info info={{&user},&attr};
    struct foe_entry *down=hnat.foe_table_cpu[0], *up=hnat.foe_table_cpu[1];
    struct foe_entry *unrelated=hnat.foe_table_cpu[2];
    u32 before=hnat.bind_generation;
    rtnl=1;
    mxl.uppers[0].dev=&other;
    mxl.uppers[1].dev=&user;
    mtk.uppers[0].dev=&mtk_user;
    assert(!hnat_mxl_device(NULL) && !hnat_mxl_device(&other) && !hnat_mxl_device(&mtk_subif));
    assert(hnat_mxl_device(&user) && hnat_mxl_device(&subif) && hnat_mxl_device(&bridge));
    eth.netdev[MTK_GMAC3_ID]=NULL;
    assert(hnat_mxl_device(&wan) && !hnat_mxl_device(&user));
    eth.netdev[MTK_GMAC3_ID]=&mxl;
    assert(hnat_vlan_nb.priority == INT_MAX);
    vlan(SWITCHDEV_PORT_OBJ_ADD,&port);
    assert(hnat_netdevice_event(NULL,NETDEV_DOWN,&mxl) == 10);
    hnat.dual_dsa=true;
    obj.id=0;
    vlan(SWITCHDEV_PORT_OBJ_DEL,&port);
    attr.id=0;
    vlan(SWITCHDEV_PORT_ATTR_SET,&info);
    assert(hnat_netdevice_event(NULL,NETDEV_CHANGE,&user) == 10);
    assert(hnat_netdevice_event(NULL,NETDEV_UP,&mxl) == 10);
    assert(hnat_netdevice_event(NULL,NETDEV_DOWN,&other) == 10);
    assert(!hnat_mxl_work.pending && !hnat.mxl_blocked);

    *down=(struct foe_entry){{UNBIND,2},NR_GMAC3_PORT};
    *up=(struct foe_entry){{BIND,NR_GMAC3_PORT},8};
    *unrelated=(struct foe_entry){{BIND,1},2};
    xlat_pending[0][0]=NR_GMAC3_PORT+1;
    xlat_pending[2][0]=2;
    assert(!commit(down,before,true) && hnat.mxl_bound);

    /* Neither a separate DSA tree nor unrelated bridge flags retire this download. */
    attr.id=SWITCHDEV_ATTR_ID_PORT_BRIDGE_FLAGS;
    attr.u.brport_flags.mask=BR_FLOOD;
    vlan(SWITCHDEV_PORT_ATTR_SET,&info);
    attr.orig_dev=&mtk_user;
    info.info.dev=&mtk_user;
    attr.u.brport_flags.val=attr.u.brport_flags.mask=BR_LEARNING;
    vlan(SWITCHDEV_PORT_ATTR_SET,&info);
    assert(!retired);
    attr.u.brport_flags.val=0;
    vlan(SWITCHDEV_PORT_ATTR_SET,&info);
    assert(retired==&mtk_user);
    retired=NULL;
    obj.id=SWITCHDEV_OBJ_ID_PORT_VLAN;
    port.info.dev=info.info.dev=&mtk_user;
    obj.orig_dev=attr.orig_dev=&mtk_bridge;
    vlan(SWITCHDEV_PORT_OBJ_ADD,&port);
    vlan(SWITCHDEV_PORT_OBJ_DEL,&port);
    attr.id=SWITCHDEV_ATTR_ID_PORT_STP_STATE;
    vlan(SWITCHDEV_PORT_ATTR_SET,&info);
    assert(hnat_netdevice_event(NULL,NETDEV_DOWN,&mtk_user)==10);
    assert(hnat_netdevice_event(NULL,NETDEV_PRE_CHANGEADDR,&mtk_bridge)==10);
    assert(hnat_netdevice_event(NULL,NETDEV_PRECHANGEMTU,&mtk_subif)==10);
    assert(!hnat_mxl_work.pending && !hnat.mxl_blocked);

    /* A separate tree may still need a deferred refresh after a failed filter change. */
    attr.id=SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING;
    mtk_filtering=attr.u.vlan_filtering=true;
    vlan(SWITCHDEV_PORT_ATTR_SET,&info);
    assert(mtk_bypass && hnat.dsa_filter_pending && !hnat.mxl_blocked);
    mtk_filtering=false;
    run_work(false);
    assert(!mtk_bypass && hnat.bind_generation==before && hnat.mxl_bound);
    assert(entry_hnat_is_bound(down) && entry_hnat_is_bound(up) && entry_hnat_is_bound(unrelated));
    assert(xlat_pending[0][0]==NR_GMAC3_PORT+1 && !cache[0] && !cache[1] && !cache[2]);

    /* The object origin alone identifies the MXL tree. */
    obj.orig_dev=&user;
    vlan(SWITCHDEV_PORT_OBJ_ADD,&port);
    assert(hnat.mxl_blocked && !down->bfib1.state && !up->bfib1.state);
    assert(!xlat_pending[0][0] && xlat_pending[2][0]==2 && entry_hnat_is_bound(unrelated));
    assert(cache[0]==1 && cache[1]==1 && !cache[2]);
    u32 during=hnat.bind_generation;
    down->bfib1.state=up->bfib1.state=UNBIND;
    assert(commit(down,during,true)<0 && !hnat.mxl_bound);
    assert(!commit(up,during,false));
    vlan(SWITCHDEV_PORT_OBJ_DEL,&port);
    assert(hnat_netdevice_event(NULL,NETDEV_PRECHANGEUPPER,&bridge) == 11);
    assert(hnat.bind_generation==during && entry_hnat_is_bound(up));
    finish();
    assert(commit(down,before,true)<0 && commit(down,during,true)<0);
    assert(!commit(down,hnat.bind_generation,true));

    /* DSA rejects the proposed flag. The bridge rolls back without a second event. */
    attr.orig_dev=&bridge;
    filtering=attr.u.vlan_filtering=true;
    vlan(SWITCHDEV_PORT_ATTR_SET,&info);
    assert(bypass && hnat.dsa_filter_pending && !down->bfib1.state);
    filtering=false;
    finish();
    assert(!bypass);
    down->bfib1.state=UNBIND;
    assert(!commit(down,hnat.bind_generation,true));
    filtering=true;
    vlan(SWITCHDEV_PORT_ATTR_SET,&info);
    finish();
    assert(bypass);
    filtering=attr.u.vlan_filtering=false;
    vlan(SWITCHDEV_PORT_ATTR_SET,&info);
    assert(bypass);
    finish();
    assert(!bypass);

    /* Only the notification target belongs to MXL for these attributes and object. */
    attr.orig_dev=obj.orig_dev=&mtk_bridge;
    port.info.dev=info.info.dev=&user;
    for (attr.id=SWITCHDEV_ATTR_ID_BRIDGE_VLAN_PROTOCOL;
         attr.id<=SWITCHDEV_ATTR_ID_PORT_STP_STATE; ++attr.id) {
        vlan(SWITCHDEV_PORT_ATTR_SET,&info);
        finish();
    }
    attr.id=SWITCHDEV_ATTR_ID_PORT_BRIDGE_FLAGS;
    attr.orig_dev=&user;
    for (unsigned mask=BR_LEARNING; mask<=BR_PORT_LOCKED; mask<<=1) {
        attr.u.brport_flags.mask=mask;
        vlan(SWITCHDEV_PORT_ATTR_SET,&info);
        assert(retired==(mask==BR_LEARNING ? &user : NULL));
        retired=NULL;
        finish();
    }

    /* An in-flight packet alone must also become stale across rearm. */
    before=hnat.bind_generation;
    down->bfib1.state=UNBIND;
    vlan(SWITCHDEV_PORT_OBJ_DEL,&port);
    assert(hnat.bind_generation==before && commit(down,before,true)<0);
    finish();
    assert(commit(down,before,true)<0 && !commit(down,hnat.bind_generation,true));
    user.carrier=false;
    assert(hnat_netdevice_event(NULL,NETDEV_CHANGE,&user) == 11 && !down->bfib1.state);
    finish();
    assert(hnat_netdevice_event(NULL,NETDEV_PRECHANGEUPPER,&bridge) == 11);
    finish();
    assert(hnat_netdevice_event(NULL,NETDEV_PRE_CHANGEADDR,&subif) == 11);
    finish();
    assert(hnat_netdevice_event(NULL,NETDEV_PRECHANGEMTU,&user) == 11);
    finish();
    assert(hnat_netdevice_event(NULL,NETDEV_GOING_DOWN,&wan) == 11);
    finish();
    for (int enable=1; enable>=0; --enable) {
        rtnl=gmac_mask=0;
        assert(hnat_l4s_toggle_write(NULL,enable ? "1" : "0",1,NULL)==1);
        assert(!rtnl && l4s==enable && gmac_mask==((1<<1)|(1<<2)|(1<<15)));
        for (int i=0; i<CFG_PPE_NUM; i++) assert(*hnat.ppe_base[i]==enable);
        rtnl=1;
        finish();
    }
    assert(hnat_netdevice_event(NULL,NETDEV_UNREGISTER,&mxl) == 11);
    hnat_mxl_stop();
    assert(!hnat_mxl_work.pending);
}
"""

with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "hnat_vlan_events"
    subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    subprocess.run([exe], check=True, cwd=tmp)
print("PASS: HNAT VLAN pre-change blocking, scoped cleanup, coalescing and rollback")
