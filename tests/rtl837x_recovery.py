"""Reproduce failed VLAN rollback, linkwatch deferral and scoped HNAT cleanup."""

import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

kernel = Path(sys.argv[1])
tests = Path(__file__).resolve().parent
switch = runpy.run_path(str(tests / "rtl837x_vlan.py"))
# Also run the normal two-switch HNAT checks before reusing their fixture.
hnat = runpy.run_path(str(tests / "hnat_mxl.py"))
function = switch["function"]


def functions(path, *names):
    source = (kernel / path).read_text()
    return "".join(function(source, name) for name in names)


# The switch and PPE harnesses have different mock net_device layouts.
# Use separate translation units and pass the observed device events across.
rtl = (
    "#define main rtl_unit_tests\n"
    + switch["code"]
    + r"""
int fail_mxl_filter(bool *detached, bool *down, int *events)
{
    int ret = fail_filter(LOST_SVID);
    assert(chip.mxl_faults == BIT(4) && svid(4) == 3082);
    *detached = devices[4].detached;
    *down = devices[4].down;
    *events = devices[3].events;
    return ret;
}
void finish_mxl_filter(void)
{
    missed_write = UINT32_MAX;
    rtl8372n_teardown(&ds);
    assert(!chip.mxl_faults && !chip.mxl_failed);
}
"""
)

code = hnat["code"]
code = code.replace(
    "bool bridge;", "bool bridge, vlan_filtering; struct net_device *bridge_dev;"
)
code = code.replace(
    "struct list_head {", "struct list_head { struct list_head *next, *prev;"
)
code = code.replace(
    "struct net_device {",
    """struct net_device {
    struct list_head link_watch_list, lowers[4];
    unsigned long state;
    int refs, ifindex;""",
)
code = code.replace(
    "struct notifier_block { int unused; };",
    """struct notifier_block {
    int (*notifier_call)(struct notifier_block *, unsigned long, void *);
    struct notifier_block *next;
};""",
)
code = code.replace(
    "struct net_bridge {", "struct net_bridge { struct net_device *dev;"
)
code = code.replace(
    "struct net_device *orig_dev;", "struct net_device *orig_dev; unsigned flags;"
)
code = code.replace("} brport_flags; } u;", "} brport_flags; bool vlan_filtering; } u;")
switchdev = (kernel / "include/net/switchdev.h").read_text()
types = []
for name in ("switchdev_notifier_info", "switchdev_notifier_port_attr_info"):
    start = switchdev.index(f"struct {name} {{")
    types.append(switchdev[start : switchdev.index("\n};", start) + 3])
code = code.replace(
    "struct switchdev_notifier_port_attr_info { struct switchdev_attr *attr; };",
    "\n".join(types),
).replace("event={&", "event={.attr=&")
code = code.replace(
    "enum { NOTIFY_DONE,", "enum switchdev_notifier_type { NOTIFY_DONE,"
)

# Use the kernel's actual list operations, notification stop condition,
# linkwatch queue selection, VLAN rollback and netdevice state notification.
model = r"""
#define LIST_HEAD(n) struct list_head n = { .next=&n, .prev=&n }
#define list_first_entry(h,t,m) ((t *)((char *)(h)->next - offsetof(t,m)))
#define spin_lock_irqsave(l,f) ((f)=0)
#define spin_unlock_irqrestore(l,f) ((void)(f))
#define spin_lock_irq(l) ((void)0)
#define spin_unlock_irq(l) ((void)0)
#define netdev_hold(d,t,g) ((d)->refs++)
#define netdev_tracker_free(...) ((void)0)
#define __dev_put(d) assert((d)->refs-- == 1)
#define smp_mb__before_atomic() ((void)0)
#define rfc2863_policy(d) ((void)0)
#define dev_activate(d) ((void)0)
#define dev_deactivate(d) ((void)0)
#define rtmsg_ifinfo(...) ((void)0)
#define HZ 100
#define time_after(a,b) ((long)((b)-(a))<0)
#define LW_URGENT 0
#define __LINK_STATE_LINKWATCH_PENDING 1
#define clear_bit(n,p) (*(p)&=~BIT(n))
#define test_and_set_bit(n,p) ({ bool old=*(p)&BIT(n); *(p)|=BIT(n); old; })
static unsigned long jiffies, linkwatch_nextevent, linkwatch_flags;
static LIST_HEAD(lweventlist);
struct work_struct;
static bool scheduled, rtnl_held;
static unsigned long due, changed_at;
static int changes;
#define dev_get_iflink(d) ((d)->user ? eth.netdev[2]->ifindex : (d)->ifindex)
#define netif_is_lag_port(d) false
#define netif_is_lag_master(d) false
#define qdisc_tx_changing(d) false
#define mod_delayed_work(q,w,t) do { scheduled=true; due=jiffies+(t); } while (0)
#define queue_delayed_work(q,w,t) do { if (!scheduled) mod_delayed_work(q,w,t); } while (0)
#define rtnl_lock() do { assert(!rtnl_held); rtnl_held=true; } while (0)
#define rtnl_unlock() do { assert(rtnl_held); rtnl_held=false; } while (0)
struct netdev_notifier_change_info { struct { struct net_device *dev; } info; };
#define call_netdevice_notifiers_info(ev,info) (changed_at=jiffies, changes++, notify((info)->dev,ev))
#define rcu_dereference_raw(p) (p)
#define trace_notifier_run(...) ((void)0)
#define NOTIFY_OK 1
#define NOTIFY_STOP_MASK 0x8000
"""
model += functions(
    "tools/include/linux/list.h",
    "INIT_LIST_HEAD",
    "__list_add",
    "list_add_tail",
    "__list_del",
    "__list_del_entry",
    "list_del_init",
    "list_empty",
    "__list_splice",
    "list_splice_init",
)
model += functions(
    "include/linux/notifier.h", "notifier_from_errno", "notifier_to_errno"
)
model += functions("kernel/notifier.c", "notifier_call_chain")
model += functions("net/core/dev.c", "netdev_state_change")
model += functions(
    "net/core/link_watch.c",
    "linkwatch_urgent_event",
    "linkwatch_add_event",
    "linkwatch_schedule_work",
    "linkwatch_fire_event",
    "linkwatch_do_dev",
    "__linkwatch_run_queue",
    "linkwatch_sync_dev",
    "linkwatch_event",
)
model += r"""
struct netlink_ext_ack;
#define SWITCHDEV_F_SKIP_EOPNOTSUPP 1
#define SWITCHDEV_F_DEFER 2
#define SWITCHDEV_PORT_OBJ_ADD 10
#define SWITCHDEV_PORT_OBJ_DEL 11
#define switchdev_notifier_info_to_dev(p) (((struct switchdev_notifier_info *)(p))->dev)
#define switchdev_notifier_info_to_extack(p) ((p)->extack)
#define switchdev_handle_port_obj_add_foreign(...) (assert(0), -EINVAL)
#define switchdev_handle_port_obj_del_foreign(...) (assert(0), -EINVAL)
#define switchdev_port_attr_set_defer(...) (assert(0), -EINVAL)
#define netdev_for_each_lower_dev(d,l,i) for (i=(d)->lowers; (l=i->dev); ++i)
#define WARN_ON(condition) assert(!(condition))
#undef dsa_user_dev_check
static bool dsa_user_dev_check(const struct net_device *dev) { return dev->user; }
#define br_opt_get(br,opt) ((br)->dev->vlan)
#define br_opt_toggle(br,opt,v) ((br)->dev->vlan=(v))
#define br_manage_promisc(...) assert(0)
#define recalculate_group_addr(...) assert(0)
#define br_recalculate_fwd_mask(...) assert(0)
#define br_info(...) assert(0)
#define br_multicast_toggle_vlan_snooping(...) assert(0)
extern int fail_mxl_filter(bool *, bool *, int *);
extern void finish_mxl_filter(void);
static struct net_device *fault_port;
static struct dsa_port *reject_restore;
static int native_updates, native_restores, restore_errors, visits;
static bool board = true, test_guards;
#define dsa_user_to_port(d) ((d)->dp)
#define dsa_port_is_vlan_filtering(p) ((p)->vlan_filtering)
#define dsa_port_offloads_bridge_dev(p,d) (visits++, (p)->bridge_dev==(d))
#define netdev_err(...) (restore_errors++)
#define of_machine_is_compatible(id) (board && !strcmp(id,"tplink,tl-7dr7299-v1"))

static inline int dsa_port_vlan_filtering(struct dsa_port *dp, bool enable,
                                         struct netlink_ext_ack *ack)
{
    assert(rtnl_held && !ack && dp != fault_port->dp && dp->vlan_filtering != enable);
    native_restores++;
    if (dp == reject_restore) return -ETIMEDOUT;
    dp->vlan_filtering = enable;
    return 0;
}

static int dsa_user_port_attr_set(struct net_device *dev, const void *ctx,
                                  const struct switchdev_attr *attr, struct netlink_ext_ack *ack)
{
    bool down;
    int events, err;
    if (test_guards) return dev == fault_port ? -EIO : 0;
    assert(rtnl_held && attr->orig_dev->vlan && attr->u.vlan_filtering);
    if (dev != fault_port) {
        assert(dev->dp->bridge_dev == attr->orig_dev && !dev->dp->vlan_filtering);
        dev->dp->vlan_filtering = true;
        native_updates++;
        return 0;
    }
    err = fail_mxl_filter(&fault_port->detached, &down, &events);
    assert(err == -EIO && fault_port->detached && down);
    if (fault_port->carrier) {
        fault_port->carrier = false;
        linkwatch_fire_event(fault_port);
    }
    assert(events == 0 || events == 1);
    if (events) linkwatch_fire_event(eth.netdev[2]);
    return err;
}
"""
model += functions(
    "net/switchdev/switchdev.c",
    "__switchdev_handle_port_attr_set",
    "switchdev_handle_port_attr_set",
)
# Also support an existing prepared kernel predating the board rollback patch.
# Patch only the test's input stream, never the caller's kernel.
user_path = kernel / "net/dsa/user.c"
user = user_path.read_text()
rollback = "dsa_user_vlan_filtering_rollback"
patch = (
    tests.parent
    / "target/linux/mediatek/patches-6.12/999-zzz-5437-dsa-rollback-failed-bridge-vlan-filtering.patch"
)
if rollback not in user and patch.is_file():
    user = subprocess.check_output(
        [
            "patch",
            "--batch",
            "--forward",
            "--fuzz=0",
            "-s",
            "-o",
            "-",
            user_path,
            patch,
        ],
        text=True,
    )
    print(f"Applied {patch.name} to the in-memory DSA test input.", flush=True)
if rollback in user:
    model += function(user, rollback)
model += function(user, "dsa_user_switchdev_blocking_event")
model += r"""
static int run_notifiers(unsigned long event, void *info)
{
    struct notifier_block last = {hnat_dsa_event};
    struct notifier_block dsa = {dsa_user_switchdev_blocking_event,&last}, *head = &dsa;
    int calls = 0;
    int ret = notifier_call_chain(&head,event,info,-1,&calls);
    assert(calls == 1);
    return ret;
}
#define raw_notifier_call_chain(head,event,data) run_notifiers(event,data)
"""
model += functions(
    "net/switchdev/switchdev.c",
    "call_switchdev_blocking_notifiers",
    "switchdev_port_attr_notify",
    "switchdev_port_attr_set_now",
    "switchdev_port_attr_set",
)
model += functions("net/bridge/br_vlan.c", "br_vlan_filter_toggle")
model += r"""
static void run_work(void)
{
    assert(scheduled && due >= jiffies && due - jiffies <= HZ);
    jiffies = due;
    scheduled = false;
    linkwatch_event(NULL);
}

static void check_rollback_guards(struct net_device *master)
{
    enum { OTHER_BOARD, JOIN, CONTEXT, OTHER_ATTR, OTHER_ORIGIN, NOT_BRIDGE,
           SUCCESS, OTHER_BRIDGE, RESTORE_ERROR };
    struct dsa_port *a = master->lowers[0].dev->dp, *b = master->lowers[1].dev->dp;
    struct switchdev_attr attr = {.id=SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING,
                                  .orig_dev=master, .u.vlan_filtering=false};
    struct switchdev_notifier_port_attr_info info = {.info.dev=master, .attr=&attr};
    test_guards = true;
    rtnl_lock();
    /* A failed disable restores filtering. Continue after one restore fails
     * and keep the original error from the failed switch.
     */
    fault_port->dp->vlan_filtering = true;
    for (int mode=OTHER_BOARD; mode<=RESTORE_ERROR; mode++) {
        bool restore = mode==OTHER_BRIDGE || mode==RESTORE_ERROR;
        board = mode != OTHER_BOARD;
        master->bridge = mode != NOT_BRIDGE;
        master->lowers[2].dev = mode==SUCCESS ? NULL : fault_port;
        info.handled = false;
        info.info.dev = mode==JOIN ? fault_port : master;
        info.info.ctx = mode==CONTEXT ? fault_port->dp : NULL;
        attr.id = mode==OTHER_ATTR ? SWITCHDEV_ATTR_ID_PORT_STP_STATE :
                                    SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING;
        attr.orig_dev = mode==OTHER_ORIGIN ? fault_port : master;
        a->bridge_dev = mode==OTHER_BRIDGE ? NULL : master;
        reject_restore = mode==RESTORE_ERROR ? a : NULL;
        native_restores = visits = 0;
        int ret = dsa_user_switchdev_blocking_event(NULL,SWITCHDEV_PORT_ATTR_SET,&info);
        assert(info.handled && notifier_to_errno(ret)==(mode==SUCCESS ? 0 : -EIO));
        assert(visits==(restore ? 3 : 0));
        assert(native_restores==(restore ? 1+(mode==RESTORE_ERROR) : 0));
        assert(!a->vlan_filtering && b->vlan_filtering==restore);
        assert(restore_errors==(mode==RESTORE_ERROR));
        b->vlan_filtering = false;
    }
    fault_port->dp->vlan_filtering = false;
    rtnl_unlock();
    test_guards = false;
}

static void check_failure(struct net_device *rtl, struct net_device *master)
{
    struct net_device *conduit = eth.netdev[2];
    struct net_bridge bridge = {.dev=master};
    struct foe_entry pending = flow(4,15,2,0,0);
    pending.bfib1.state = UNBIND;
    fault_port = rtl;
    rtl->dp->bridge_dev = master;
    rtl->ifindex = 4;
    rtl->dev.of_node = htonl(rtl->dp->index);
    conduit->flags = IFF_UP;
    conduit->ifindex = 3;
    INIT_LIST_HEAD(&conduit->link_watch_list);
    INIT_LIST_HEAD(&rtl->link_watch_list);
    for (int native=0; native<=2; native++) for (int scenario=0; scenario<3; scenario++) {
        bool carrier = scenario != 1, stop = scenario == 2;
        master->lowers[native].dev = rtl;
        for (int i=0; i<2; i++) {
            struct net_device *port = eth.netdev[0]->uppers[i].dev;
            master->lowers[i+(i>=native)].dev = port;
            port->dp->bridge_dev = master;
        }
        native_updates = native_restores = 0;
        rtl->carrier = conduit->carrier = carrier;
        rtl->stp = BR_STATE_FORWARDING;
        changes = 0;
        int before = flushed;
        for (int p=0; p<CFG_PPE_NUM; p++) {
            struct foe_entry *e = hnat.foe_table_cpu[p];
            e[0]=flow(4,1,15,ETH_P_8021Q,3076);
            e[1]=flow(6,15,1,BIT(2),0);
            e[2]=flow(4,15,2,0,0);
            e[3]=flow(6,2,15,ETH_P_8021Q,3080);
            e[4]=flow(4,15,9,0,0);
            e[5]=flow(4,1,2,0,0);
            e[6]=flow(6,2,1,BIT(3),0);
            e[7]=flow(4,2,9,0,0);
            xlat_pending[p][0] = NR_GMAC3_PORT+1;
            xlat_pending[p][5] = NR_GMAC1_PORT+1;
            cache_clears[p] = 0;
        }
        unsigned long first_normal_pass = jiffies + HZ;
        linkwatch_nextevent = first_normal_pass;
        rtnl_lock();
        assert(br_vlan_filter_toggle(&bridge,1,NULL) == -EIO);
        assert(native_updates==native && native_restores==native && !restore_errors);
        for (int i=0; i<2; i++) assert(!eth.netdev[0]->uppers[i].dev->dp->vlan_filtering);
        assert(!master->vlan && rtl->detached && !changes && flushed==before);
        if (stop) {
            /* DSA closes the users on NETDEV_GOING_DOWN of the conduit. */
            for (int i=0; i<5; i++) {
                rtl[i].flags = 0;
                notify(&rtl[i], NETDEV_DOWN);
            }
            conduit->flags = 0;
            notify(conduit, NETDEV_DOWN);
        }
        rtnl_unlock();
        /* The detached user's urgent pass cannot consume the normal event. */
        if (scheduled && due==jiffies) run_work();
        assert(!changes);
        for (int i=0;i<3 && scheduled;i++) run_work();
        fprintf(stderr,"carrier=%d changes=%d GDMA3=%s cross=%d/%d WAN=%d stopped=%d native_first=%d\n",
                carrier,changes,hnat_gdma_target(regs[2]),
                hnat.foe_table_cpu[0][0].bfib1.state==BIND,
                hnat.foe_table_cpu[2][1].bfib1.state==BIND,
                hnat.foe_table_cpu[0][5].bfib1.state==BIND, stop, native);
        assert(changes==!stop && eth.mac[2]->dsa_ppe_bypass && !regs[2]);
        assert(stop || changed_at==first_normal_pass);
        assert(!conduit->refs && rtl->refs==carrier && !hnat_get_mac(conduit));
        assert(!flushing && flushed==before+1 && generation==flushed);
        assert(regs[0]==BITS_GDM_ALL_FRC_P_PPE);
        for (int p=0; p<CFG_PPE_NUM; p++) {
            struct foe_entry *e = hnat.foe_table_cpu[p];
            for (int i=0; i<8; i++) assert(e[i].bfib1.state==(i<5 ? INVALID : BIND));
            assert(!xlat_pending[p][0] && xlat_pending[p][5]==NR_GMAC1_PORT+1);
            assert(cache_clears[p]==1);
        }
        if (stop) {
            conduit->flags = IFF_UP;
            notify(conduit, NETDEV_UP);
            for (int i=1; i<5; i++) {
                rtl[i].flags = IFF_UP;
                notify(&rtl[i], NETDEV_UP);
            }
            assert(eth.mac[2]->dsa_ppe_bypass && !regs[2]);
        }
        assert(!hnat_flow_entry_match(&pending,&pending));
        rtl->carrier = true;
        assert(hnat_dsa_fill_stag(rtl,&pending,ETH_P_IP,0)==-ENETDOWN);
        rtl->carrier = false;
        /* Only after checking cleanup, drain the deferred user as on removal. */
        rtnl_lock();
        rtl->flags = 0;
        linkwatch_sync_dev(rtl);
        assert(list_empty(&lweventlist) && !rtl->refs && changes==!stop && flushed==before+1);
        notify(rtl, NETDEV_UNREGISTER);
        finish_mxl_filter();
        rtl->detached = false;
        notify(rtl, NETDEV_REGISTER);
        rtl->flags = IFF_UP;
        notify(rtl, NETDEV_UP);
        assert(!eth.mac[2]->dsa_ppe_bypass && regs[2]==BITS_GDM_ALL_FRC_P_PPE2);
        assert(hnat_flow_entry_match(&pending,&pending));
        rtnl_unlock();
        if (scheduled) run_work();
    }
    check_rollback_guards(master);
    /* The conduit may still be up after DSA clears dsa_ptr. */
    struct dsa_port *cpu = conduit->dsa_ptr;
    for (int up=0; up<=1; up++) {
        int before = flushed;
        changes = 0;
        linkwatch_fire_event(conduit);
        linkwatch_fire_event(conduit);
        assert(conduit->refs==1);
        conduit->dsa_ptr = NULL;
        conduit->flags = up ? IFF_UP : 0;
        run_work();
        assert(changes==up && flushed==before && !conduit->refs);
        assert(list_empty(&lweventlist) && !scheduled);
        conduit->dsa_ptr = cpu;
        conduit->flags = IFF_UP;
    }
    puts("PASS: switchdev stop, VLAN rollback, detached linkwatch, GDMA3-only cleanup and reprobe");
}
"""
code = code.replace(
    "static void check_switches(", model + "static void check_switches("
)
cross_pairs = "    for (int m=0;m<2;m++) for (int r=0;r<5;r++) {"
assert code.count(cross_pairs) == 1
code = code.replace(cross_pairs, "    check_failure(rtl,br);\n" + cross_pairs)

with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "recovery"
    src = Path(tmp) / "rtl.c"
    src.write_text(rtl)
    subprocess.run(
        [
            "cc",
            "-std=gnu11",
            "-Wall",
            "-Werror",
            "-O2",
            "-I",
            switch["driver"],
            "-fsanitize=undefined",
            "-fno-sanitize-recover=all",
            "-DCONFIG_NET_DSA_TAG_MXL862_8021Q=1",
            src,
            "-x",
            "c",
            "-",
            "-o",
            exe,
        ],
        input=code,
        text=True,
        check=True,
    )
    subprocess.run([exe], check=True)
