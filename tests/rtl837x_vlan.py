#!/usr/bin/env python3
"""Exercise RTL8372N service tags, bridge isolation and C-VLAN rollback."""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
driver = root / "package/kernel/rtl837x-dsa/src"
mxl = (root / "target/linux/mediatek/files-6.12/include/linux/dsa/mxl862_8021q.h").read_text()
chip = (driver / "rtl8372n.c").read_text()
header = (driver / "rtl837x.h").read_text()
common = (driver / "rtl837x_common.c").read_text()
dsa = Path(sys.argv[1]) / "net/dsa"
tag = (dsa / "tag_8021q.c").read_text()


def function(source, name):
    start = re.search(rf"^[\w *]+\s+{name}\([^;{{}}]*\)\n{{", source, re.M).start()
    return source[start:source.index("\n}", start) + 2] + "\n"


def defines(source, prefix):
    return "\n".join(line for line in source.replace("\\\n", "").splitlines()
                     if line.startswith("#define " + prefix)) + "\n"


code = r"""
#include <arpa/inet.h>
#include <assert.h>
#include <errno.h>
#include <linux/if_ether.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include "rtl8373_reg_definition.h"

typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;
#define BIT(n) (1u << (n))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define GENMASK(h,l) ((UINT32_MAX >> (31-(h))) & (UINT32_MAX << (l)))
#define __ffs(v) __builtin_ctz(v)
#define FIELD_PREP(mask,v) (((u32)(v) << __ffs(mask)) & (mask))
#define FIELD_GET(mask,v) (((v) & (u32)(mask)) >> __ffs(mask))
#define IS_ENABLED(x) (x)
#define dev_dbg(...) ((void)0)
static void report_error(const char *fmt, ...) { (void)fmt; }
#define dev_err(d,...) report_error(__VA_ARGS__)
#define NL_SET_ERR_MSG_MOD(...) ((void)0)
#define guard(x) guard_##x
#define guard_rtnl() ((void)0)
#define guard_mutex(x) ((void)(x))
#define hweight16(v) __builtin_popcount(v)
#define container_of(p,t,m) ((t *)((char *)(p) - offsetof(t,m)))
struct notifier_block { int (*notifier_call)(struct notifier_block *, unsigned long, void *); int priority; };
enum { NOTIFY_DONE, SWITCHDEV_PORT_ATTR_SET, SWITCHDEV_ATTR_ID_BRIDGE_VLAN_PROTOCOL,
       SWITCHDEV_ATTR_ID_PORT_VLAN_STATE };
struct switchdev_attr {
    struct net_device *orig_dev;
    int id, flags;
    union { struct { u16 vid; u8 state; } vlan_state; } u;
};
struct switchdev_notifier_port_attr_info { const struct switchdev_attr *attr; bool handled; };
static struct notifier_block *registered;
static int register_switchdev_blocking_notifier(struct notifier_block *nb)
{
    assert(!registered);
    registered = nb;
    return 0;
}
static void unregister_switchdev_blocking_notifier(struct notifier_block *nb)
{
    assert(registered == nb);
    registered = NULL;
}
#define notifier_from_errno(e) ((e) ? (e) : 1)
#define BR_LEARNING BIT(0)
#define BR_FLOOD BIT(1)
#define BR_BCAST_FLOOD BIT(2)
#define BR_MCAST_FLOOD BIT(3)
#define BR_PORT_LOCKED BIT(4)
enum { BR_STATE_DISABLED, BR_STATE_LISTENING, BR_STATE_LEARNING,
       BR_STATE_FORWARDING, BR_STATE_BLOCKING };
#define BRIDGE_VLAN_INFO_PVID 2
#define BRIDGE_VLAN_INFO_UNTAGGED 4
struct mutex {};
struct work_struct { void (*fn)(struct work_struct *); bool pending; };
#define INIT_WORK(w,cb) ((w)->fn=(cb))
#define schedule_work(w) ((w)->pending=true)
#define cancel_work_sync(w) ((w)->pending=false)
static void run_upper_work(struct work_struct *work)
{
    assert(work->pending && work->fn);
    work->pending=false;
    work->fn(work);
}
struct rtl8372n_pcs {};
"""
code += defines(chip, "RTL8372N_") + defines(header, "RTL837x_") + defines(chip, "IS_SERDES_PORT")
code += chip[chip.index("enum RTL8373_MSTP_STATE"):chip.rindex("static int rtl8372n_set_stp_state")]
code += defines(mxl, "RTL8372N_") + defines(tag, "DSA_8021Q_")
code += header[header.index("struct rtl837x_vlan_4k {"):header.index("struct rtl837x_vlan_data {")]
code += chip[chip.rindex("static const struct {", 0, chip.index("} rtl8372n_flood_regs[]")):
             chip.index("static int rtl8372n_detect")]
code += r"""
struct netlink_ext_ack;
struct phy_device;
struct switchdev_obj { struct net_device *orig_dev; };
struct switchdev_obj_port_vlan {
    u16 vid, flags;
    struct switchdev_obj obj;
    bool changed, non_forwarding;
};
struct switchdev_brport_flags { u32 mask, val; };
struct dsa_bridge { int id; struct net_device *dev; };
#define br_vlan_enabled(d) ((d)->vlan_filtering)
enum dsa_tag_protocol { DSA_TAG_PROTO_RTL8_4, DSA_TAG_PROTO_MXL862_8021Q, DSA_TAG_PROTO_MTK };
struct dsa_device_ops { enum dsa_tag_protocol proto; };
struct rtl837x_priv {
    struct rtl8372n *chip_data;
    struct rtl837x_ops *ops;
    enum dsa_tag_protocol tag_proto;
    u32 *map;
    struct dsa_switch *ds;
    struct work_struct upper_recheck;
};
struct rtl837x_ops {
    int (*get_vlan_4k)(struct rtl837x_priv *, u32, struct rtl837x_vlan_4k *);
    int (*set_vlan_4k)(struct rtl837x_priv *, const struct rtl837x_vlan_4k *);
    int (*phy_write_c45)(struct rtl837x_priv *, int, int, int, u16);
};
struct net_device {
    bool detached, down, dsa, vlan_filtering, upper, running;
    int events;
    u16 pvid, proto;
    struct dsa_port *dp;
};
struct netdev_notifier_changeupper_info { bool linking; struct net_device *upper_dev; };
#define is_vlan_dev(dev) ((dev)->upper)
#define vlan_uses_dev(dev) ((dev)->upper)
static int br_vlan_get_proto(struct net_device *dev, u16 *proto) { *proto=dev->proto; return 0; }
static int br_vlan_get_pvid(struct net_device *dev, u16 *pvid) { *pvid=dev->pvid; return 0; }
static struct net_device devices[9];
#define netif_device_detach(d) ((d)->detached=true)
#define netif_carrier_off(d) ((d)->down=true)
#define netif_running(d) ((d)->running)
#define netdev_uses_dsa(d) ((d)->dsa)
#define linkwatch_fire_event(d) ((d)->events++)
struct dsa_port {
    struct dsa_switch *ds;
    int index, bridge;
    bool filtering, learning;
    struct net_device *user, *conduit;
    struct dsa_port *cpu_dp;
    struct dsa_device_ops *tag_ops;
};
struct dsa_switch {
    struct rtl837x_priv *priv;
    int index;
    bool setup, vlan_filtering_is_global, vlan_filtering;
};
struct sk_buff { struct net_device *dev; bool offload_fwd_mark; };
#define dsa_user_to_port(dev) ((dev)->dp)
static struct dsa_port ports[9];
#define dsa_switch_for_each_port(p,d) for ((p)=ports; (p)<ports+9; (p)++)
#define dsa_switch_for_each_user_port(p,d) dsa_switch_for_each_port(p,d) if ((p)->user)
#define dsa_switch_for_each_cpu_port(p,d) dsa_switch_for_each_port(p,d) if ((p)->index==3)
#define dsa_cpu_ports(d) BIT(3)
#define dsa_port_to_conduit(p) ((p)->conduit)
#define dsa_port_bridge_dev_get(p) (&devices[0])
#define dsa_port_offloads_bridge_dev(p,d) ((p)->bridge && (d)==&devices[0])
#define dsa_port_offloads_bridge(p,b) ((p)->bridge==(b)->id)
#define dsa_to_port(d,p) ((void)(d), &ports[p])
#define dsa_is_user_port(d,p) (ports[p].user)
#define dsa_port_is_vlan_filtering(p) ((p)->ds->vlan_filtering_is_global ? (p)->ds->vlan_filtering : (p)->filtering)

/* Drive the kernel's per-VLAN state path through the driver's notifier. */
#define ASSERT_RTNL() ((void)0)
#define BR_KERNEL_STP 1
#define CONFIG_NET_SWITCHDEV 1
#define SWITCHDEV_F_SKIP_EOPNOTSUPP 2
static bool tl7299 = true;
#define of_machine_is_compatible(name) (tl7299 && !strcmp(name, "tplink,tl-7dr7299-v1"))
struct net_bridge { int stp_enabled; struct net_device *dev; };
struct net_bridge_port { struct net_bridge *br; struct net_device *dev; int offload_count; };
struct net_bridge_vlan { struct net_bridge *br; struct net_bridge_port *port; u16 vid; u8 state; };
struct net_bridge_vlan_group { u16 pvid; u8 state; };
#define br_vlan_is_brentry(v) ((v)->port==NULL)
#define br_opt_get(br,opt) false
#define br_get_pvid(g) ((g)->pvid)
#define br_vlan_set_pvid_state(g,s) ((g)->state=(s))
#define br_vlan_set_state(v,s) ((v)->state=(s))
static int switchdev_port_attr_set(struct net_device *dev, const struct switchdev_attr *attr,
                                   struct netlink_ext_ack *extack)
{
    struct switchdev_notifier_port_attr_info info = {attr};
    assert(dev==attr->orig_dev);
    if (!registered)
        return -EOPNOTSUPP;
    int ret = registered->notifier_call(registered, SWITCHDEV_PORT_ATTR_SET, &info);
    if (ret==NOTIFY_DONE && !info.handled)
        return -EOPNOTSUPP;
    assert(info.handled);
    return ret < 0 ? ret : 0;
}
"""
code += function((dsa.parent / "bridge/br_vlan_options.c").read_text(), "br_vlan_modify_state")
code += r"""
#define SWITCHDEV_OBJ_PORT_VLAN(p) container_of(p,struct switchdev_obj_port_vlan,obj)
#define dsa_port_skip_vlan_configuration(p) (!(p)->filtering)
#define rcu_read_lock() ((void)0)
#define rcu_read_unlock() ((void)0)
#define dsa_user_vlan_check_for_8021q_uppers(dev,vlan) 0
#define dsa_port_vlan_add(dp,vlan,extack) ((void)(vlan),0)
"""
code += function((dsa / "user.c").read_text(), "dsa_user_vlan_add")
code += r"""
static void check_vlan_state_offload(void)
{
    struct dsa_device_ops ops = {DSA_TAG_PROTO_MTK};
    struct dsa_port cpu = {.tag_ops=&ops}, dp = {.cpu_dp=&cpu};
    struct net_device user = {.dp=&dp};
    struct net_bridge master = {0};
    struct net_bridge_port bp = {&master,&user,1};
    struct net_bridge_vlan v = {.port=&bp,.vid=100,.state=BR_STATE_FORWARDING};
    struct net_bridge_vlan_group vg = {100,BR_STATE_FORWARDING};
    struct switchdev_obj_port_vlan replay = {.vid=100,.obj.orig_dev=&user};
    bool changed = false;

    for (int state=BR_STATE_DISABLED; state<=BR_STATE_BLOCKING; state++) {
        if (state==BR_STATE_FORWARDING)
            continue;
        assert(br_vlan_modify_state(&vg,&v,state,&changed,NULL)==-EOPNOTSUPP);
        assert(!changed && v.state==BR_STATE_FORWARDING && vg.state==BR_STATE_FORWARDING);
    }
    bp.offload_count=0;
    assert(!br_vlan_modify_state(&vg,&v,BR_STATE_BLOCKING,&changed,NULL));
    assert(changed && v.state==BR_STATE_BLOCKING && vg.state==BR_STATE_BLOCKING);

    /* Replay must fail even before the port starts filtering VLANs. */
    assert(!dsa_user_vlan_add(&user,&replay.obj,NULL));
    replay.non_forwarding=true;
    assert(dsa_user_vlan_add(&user,&replay.obj,NULL)==-EBUSY);
    dp.filtering=true;
    ops.proto=DSA_TAG_PROTO_RTL8_4;
    assert(dsa_user_vlan_add(&user,&replay.obj,NULL)==-EBUSY);
    ops.proto=DSA_TAG_PROTO_MXL862_8021Q;
    assert(!dsa_user_vlan_add(&user,&replay.obj,NULL));
    replay.obj.orig_dev=&devices[0];
    assert(dsa_user_vlan_add(&user,&replay.obj,NULL)==-EBUSY);

    bp.offload_count=1;
    assert(!br_vlan_modify_state(&vg,&v,BR_STATE_FORWARDING,&changed,NULL));
    tl7299=false;
    assert(!br_vlan_modify_state(&vg,&v,BR_STATE_BLOCKING,&changed,NULL));
    assert(!dsa_user_vlan_add(&user,&replay.obj,NULL));
    tl7299=true;
    v.port=NULL;
    v.br=&master;
    assert(!br_vlan_modify_state(&vg,&v,BR_STATE_DISABLED,&changed,NULL));
    puts("PASS: per-VID state rejection, replay, software ports and bridge self");
}

static struct rtl837x_vlan_4k vlans[4096];
static u32 regs[0x10000];
static bool filters[4096];
static int steps, inject, second_fault, third_fault;
static u32 missed_write=UINT32_MAX;
static bool late_error;
static u32 users;
static const u32 floods[] = {
    RTL8373_L2_UNKN_UC_FLD_PMSK_ADDR, RTL8373_L2_UNKN_MC_FLD_PMSK_ADDR,
    RTL8373_IPV4_UNKN_MC_FLD_PMSK_ADDR, RTL8373_IPV6_UNKN_MC_FLD_PMSK_ADDR,
    RTL8373_L2_BC_FLD_PMSK_ADDR,
};
static const u32 misses[] = {
    RTL8373_L2_PORT_UC_LM_ACT_ADDR(0), RTL8373_L2_PORT_MC_LM_ACT_ADDR(0),
    RTL8373_IPV4_PORT_MC_LM_ACT_ADDR(0), RTL8373_IPV6_PORT_MC_LM_ACT_ADDR(0),
};
static const u32 traps[] = {
    RTL8373_RMA_OP_CTRL_00_ADDR, RTL8373_RMA_OP_CTRL_02_ADDR,
    RTL8373_RMA_OP_CTRL_03_ADDR, RTL8373_RMA_OP_CTRL_04_ADDR,
    RTL8373_RMA_OP_CTRL_08_ADDR, RTL8373_RMA_OP_CTRL_0D_ADDR,
    RTL8373_RMA_OP_CTRL_0E_ADDR, RTL8373_RMA_OP_CTRL_LLDP_ADDR,
};
#define OLD_TRAP 0xacbd003fu
#define OLD_PAUSE 0x22u
#define OLD_FLOOD(i) (0xabcd0207u | ((i) << 12))
#define OLD_MISS(i) (0xacefffffu ^ ((i) << 20))
static bool fault(void) { return ++steps==inject || steps==second_fault || steps==third_fault; }
static int regmap_update_bits(u32 *map, u32 reg, u32 mask, u32 value)
{
    assert(reg < 0x10000);
    bool fail = fault();
    if (fail && !late_error) return -EIO;
    if (reg==missed_write) return 0;
    map[reg] = (map[reg] & ~mask) | (value & mask);
    return fail ? -EIO : 0;
}
static int regmap_update_bits_check(u32 *map, u32 reg, u32 mask, u32 value, bool *changed)
{
    u32 old = map[reg];
    int ret = regmap_update_bits(map,reg,mask,value);
    *changed = old != map[reg];
    return ret;
}
static int rtl837x_reg_read(struct rtl837x_priv *p, u32 reg, u32 *val)
{
    assert(reg < ARRAY_SIZE(regs));
    if (fault()) return -EIO;
    *val = p->map[reg];
    return 0;
}
static int rtl837x_reg_write(struct rtl837x_priv *p, u32 reg, u32 val)
{
    if (reg == RTL8373_VS_UPLINK_PORT_ADDR && val)
        assert(p->chip_data->tagged_ports == users && p->chip_data->rx_ports == users &&
               p->chip_data->flood_count == ARRAY_SIZE(rtl8372n_flood_regs));
    /* Model a bus error reported after the flood register was written. */
    for (int i=0; i<ARRAY_SIZE(rtl8372n_flood_regs); i++)
        if (reg == rtl8372n_flood_regs[i].reg) p->map[reg] = val;
    return regmap_update_bits(p->map, reg, UINT32_MAX, val);
}
static int get(struct rtl837x_priv *p, u32 vid, struct rtl837x_vlan_4k *vlan)
{
    assert(vid < 4096);
    if (fault()) return -EIO;
    *vlan = vlans[vid];
    vlan->vid = vid;
    return 0;
}
static int put(struct rtl837x_priv *p, const struct rtl837x_vlan_4k *vlan)
{
    assert(vlan->vid < 4096);
    bool fail = fault();
    if (!fail || late_error) vlans[vlan->vid] = *vlan;
    return fail ? -EIO : 0;
}
static int phy_write(struct rtl837x_priv *priv, int port, int devad, int reg, u16 val)
{
    assert(port>=4 && port<=7 && devad==31 && reg==0xa610);
    assert(val==0x2058 || val==0x2858);
    if (val==0x2058 && !ports[port].bridge && priv->tag_proto==DSA_TAG_PROTO_MXL862_8021Q) {
        assert(!priv->chip_data->mxl_filtering && !priv->chip_data->mxl_faults);
        assert(!priv->chip_data->c2s_count && !(regs[RTL8373_VLAN_CTRL_ADDR] & 4));
    }
    return fault() ? -EIO : 0;
}
static int vlan_vid_add(struct net_device *dev, u16 proto, u16 vid)
{
    assert(dev==&devices[3] && proto==htons(ETH_P_8021Q) && !filters[vid]);
    if (fault()) return -ENOMEM;
    filters[vid] = true;
    return 0;
}
static void vlan_vid_del(struct net_device *dev, u16 proto, u16 vid)
{
    assert(dev==&devices[3] && proto==htons(ETH_P_8021Q) && filters[vid]);
    filters[vid] = false;
}

/* Simulate one MAC moving between the host and the switch ports. */
static u32 lut[3];
static const u8 address[6] = {2, 3, 4, 5, 6, 7};
#define get_unaligned_be16(p) (((p)[0]<<8) | (p)[1])
#define get_unaligned_be32(p) (((u32)get_unaligned_be16(p)<<16) | get_unaligned_be16((p)+2))
#define is_valid_ether_addr(a) (!((a)[0]&1))
#define rtl8372n_wait_flush(p) 0
static int lut_port(void)
{
    return FIELD_GET(RTL8372N_LUT_PORT_LO,lut[1]) | FIELD_GET(RTL8372N_LUT_PORT_HI,lut[2])<<2;
}
static int rtl8372n_lut_access(struct rtl837x_priv *p, const u32 entry[3], bool write)
{
    if (fault()) return -EIO;
    assert(entry[0]==0x04050607 && (entry[1] & 0xffff)==0x0203);
    assert(!!(entry[1] & RTL8372N_LUT_IVL) == !!(entry[1] & RTL8372N_LUT_VID));
    if (write)
        memcpy(lut,entry,sizeof(lut));
    else if (!(lut[2] & RTL8372N_LUT_AGE))
        return -ENOENT;
    else
        for (int i=0; i<3; i++) regs[RTL8373_ITA_READ_DATA0_ADDR(i)]=lut[i];
    return 0;
}
static int rtl8372n_flush_ports(struct rtl837x_priv *p, u32 mask, bool all)
{
    if (fault()) return -EIO;
    if ((mask & BIT(lut_port())) && (all || !(lut[2] & RTL8372N_LUT_STATIC)))
        memset(lut,0,sizeof(lut));
    return 0;
}
"""
code += function((Path(sys.argv[1]) / "include/net/dsa.h").read_text(), "dsa_user_ports")
code += function(common, "rtl837x_reg_bits_write") + function(common, "rtl837x_reg_bits_read")
code += function(tag, "dsa_tag_8021q_standalone_vid")
code += function((dsa / "tag.h").read_text(), "dsa_default_offload_fwd_mark")
for name in ("drop_untagged", "set_pvid", "set_tag_rtl", "teardown_tag_rtl", "set_mxl_flood",
             "set_fid", "teardown_tag_8021q", "write_checked", "set_tag_8021q", "change_tag_protocol",
             "fdb_update", "port_pre_bridge_flags", "port_bridge_flags",
             "port_set_isolation", "set_stp_state", "mxl_program", "mxl_cpu_only",
             "mxl_vlan_ready", "mxl_port_vlan", "mxl_vlan_stop", "mxl_vlan_start",
             "mxl_fallback", "port_fast_age", "mxl_switch", "mxl_vlan_quiesce", "mxl_vlan_enable",
             "mxl_vlan_event", "mxl_upper_recheck", "connect_tag_protocol",
             "port_prechangeupper", "mxl_vlan_change",
             "port_stp_state_set",
             "set_egress_mode", "vlan_filtering", "port_vlan_change", "vlan_add", "vlan_del",
             "port_add_isolation", "port_remove_isolation", "port_bridge_leave",
             "port_bridge_join", "port_enable", "port_disable", "teardown"):
    code += function(chip, "rtl8372n_" + name)
code += r"""
static struct rtl837x_ops ops = {get, put, phy_write};
static struct rtl8372n chip;
static struct rtl837x_priv priv = {&chip, &ops, DSA_TAG_PROTO_RTL8_4, regs};
static struct dsa_switch ds = {&priv};

static void check_flood(u32 active)
{
    assert(chip.flood_count == (active ? ARRAY_SIZE(rtl8372n_flood_regs) : 0));
    assert(regs[RTL8373_RMA_PTP_TRAP_CTRL_ADDR] ==
           (active ? (OLD_TRAP & ~0x30000u) | 0x20000u : OLD_TRAP));
    for (int i=0; i<ARRAY_SIZE(traps); i++)
        assert(regs[traps[i]] == (active ? (OLD_TRAP & ~0x33u) | 0x10u : OLD_TRAP));
    assert(regs[RTL8373_RMA_OP_CTRL_01_ADDR]==OLD_PAUSE);
    for (int i=0; i<ARRAY_SIZE(floods); i++) {
        u32 expected = active ? (OLD_FLOOD(i) & ~0x3ffu) | active : OLD_FLOOD(i);
        assert(regs[floods[i]] == expected);
    }
    for (int i=0; i<ARRAY_SIZE(misses); i++) {
        u32 expected = OLD_MISS(i);
        for (int p=0; p<10; p++)
            if (active & BIT(p)) expected &= ~(3u << (p*2));
        assert(regs[misses[i]] == expected);
    }
}

static void check_tags(bool active)
{
    check_flood(active ? BIT(3)|users : 0);
    assert(chip.tagged_ports == (active ? users : 0));
    assert(chip.rx_ports == chip.tagged_ports && !chip.switched);
    assert(ds.vlan_filtering_is_global == active);
    assert(regs[RTL8373_VS_UPLINK_PORT_ADDR] == (active ? BIT(3) : 0));
    assert(!!(regs[RTL8373_VLAN_CTRL_ADDR] & RTL8373_VLAN_CTRL_CVLAN_FILTER_MASK) == !active);
    for (int p=4; p<=8; ++p) {
        bool enabled = active && (users & BIT(p));
        u16 vid = 0xc00 | p, rx = vid + RTL8372N_RX_PORT_OFFSET;
        assert(filters[vid] == enabled && filters[rx] == enabled);
        assert(vlans[vid].member == (enabled ? BIT(3) | BIT(p) : 0));
        assert(vlans[vid].untag == (enabled ? BIT(p) : 0));
        assert(vlans[rx].member == (enabled ? BIT(3) | users : 0));
        assert(vlans[rx].untag == (enabled ? users : 0));
        assert(((regs[RTL8373_VS_PORT_DFLT_SVID_ADDR(p)] >>
                 RTL8373_VS_PORT_DFLT_SVID_PORT_DFLT_SVID_OFFSET(p)) & 0xfff) ==
               (enabled ? vid : 0));
    }
}

static void reset(void)
{
    inject = second_fault = third_fault = 0;
    missed_write=UINT32_MAX;
    late_error=false;
    memset(devices,0,sizeof(devices));
    devices[3].dsa = true;
    devices[0].proto = ETH_P_8021Q;
    ds.vlan_filtering = false;
    priv.ds = &ds;
    ds.setup = false;
    users = GENMASK(8,4);
    regs[RTL8373_PORT_BASED_FID_EN_ADDR] = users;
    regs[RTL8373_RMA_PTP_TRAP_CTRL_ADDR] = OLD_TRAP;
    for (int i=0; i<ARRAY_SIZE(traps); i++) regs[traps[i]] = OLD_TRAP;
    regs[RTL8373_RMA_OP_CTRL_01_ADDR] = OLD_PAUSE;
    for (int i=0; i<ARRAY_SIZE(floods); i++) regs[floods[i]] = OLD_FLOOD(i);
    for (int i=0; i<ARRAY_SIZE(misses); i++) regs[misses[i]] = OLD_MISS(i);
    regs[RTL8373_VLAN_CTRL_ADDR] = RTL8373_VLAN_CTRL_CVLAN_FILTER_MASK;
    for (int p=3; p<=8; ++p) {
        devices[p].running = true;
        devices[p].dp = &ports[p];
        ports[p] = (struct dsa_port){.ds=&ds,.index=p,.conduit=&devices[3],.user=p>3 ? &devices[p] : NULL};
        regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(p)] = p==3 ? GENMASK(8,4) : BIT(3);
        assert(!rtl8372n_set_egress_mode(&priv,p,false));
    }
    for (int i=0; i<=RTL837x_C2SIDXMAX; ++i) {
        regs[RTL8373_VLAN_C2S_ENTRY_ADDR(i)] = 0xc04;
        regs[RTL8373_VLAN_C2S_ENTRY_ADDR(i)+4] = 0x3ff;
    }
    assert(!rtl8372n_set_tag_rtl(&ds));
    assert(regs[RTL8373_CPU_TAG_CTRL_ADDR] & RTL8373_CPU_TAG_CTRL_EXT_CPUTAG_EN_MASK);
    steps = 0;
}

static void check_rtl_bridge(void)
{
    struct dsa_bridge br = {1};
    struct sk_buff skb = {.dev=&devices[8]};
    struct switchdev_obj_port_vlan customer = {100, BRIDGE_VLAN_INFO_PVID | BRIDGE_VLAN_INFO_UNTAGGED};
    struct switchdev_obj_port_vlan trunk = {100, 0};
    dsa_default_offload_fwd_mark(&skb);
    assert(!skb.offload_fwd_mark);
    ports[4].bridge = ports[8].bridge = 1;
    ports[5].bridge = 2;
    assert(!rtl8372n_port_bridge_join(&ds, 8, br, NULL, NULL));
    dsa_default_offload_fwd_mark(&skb);
    assert(skb.offload_fwd_mark);
    assert(regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(8)] == (BIT(3)|BIT(4)));
    assert(regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(4)] == (BIT(3)|BIT(8)));
    assert(regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(5)] == BIT(3));
    assert(!rtl8372n_vlan_filtering(&ds,4,true,NULL));
    ports[4].filtering = true;
    for (int n=1; n<=4; ++n) {
        inject = steps+n;
        assert(rtl8372n_vlan_add(&ds,4,&customer,NULL)==-EIO);
        assert(!chip.pvid[4] && !vlans[100].member && !vlans[100].untag);
    }
    inject = 0;
    assert(!rtl8372n_vlan_add(&ds,4,&customer,NULL));
    assert(!rtl8372n_vlan_add(&ds,8,&trunk,NULL));
    assert(!rtl8372n_vlan_add(&ds,3,&trunk,NULL));
    assert(chip.pvid[4]==100 && !chip.pvid[8]);
    assert(vlans[100].member==(BIT(3)|BIT(4)|BIT(8)) && vlans[100].untag==BIT(4));
    check_tags(false);
    assert(!rtl8372n_vlan_del(&ds,4,&customer));
    assert(!chip.pvid[4] && vlans[100].member==(BIT(3)|BIT(8)) && !vlans[100].untag);
    assert(!rtl8372n_vlan_del(&ds,8,&trunk));
    assert(!rtl8372n_vlan_del(&ds,3,&trunk));
    rtl8372n_port_bridge_leave(&ds,8,br);
    ports[8].bridge = 0;
    dsa_default_offload_fwd_mark(&skb);
    assert(!skb.offload_fwd_mark);
    assert(regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(8)] == BIT(3));
    assert(regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(4)] == BIT(3));
    assert(!rtl8372n_vlan_filtering(&ds,4,false,NULL));
    check_tags(false);
}

static struct dsa_bridge br = {1, &devices[0]};

static int join(int p, struct dsa_bridge bridge)
{
    bool tx_offload = false;
    ports[p].bridge = bridge.id;
    int ret = rtl8372n_port_bridge_join(&ds,p,bridge,&tx_offload,NULL);
    assert(!tx_offload);
    if (ret) ports[p].bridge = 0;
    return ret;
}

static void learning(int p, bool enable)
{
    struct switchdev_brport_flags flags = {BR_LEARNING, enable ? BR_LEARNING : 0};

    assert(!rtl8372n_port_bridge_flags(&ds,p,flags,NULL));
    ports[p].learning = enable;
}

static void leave(int p)
{
    ports[p].bridge = 0;
    rtl8372n_port_bridge_leave(&ds,p,br);
    ports[p].learning = false;
}

static int filtering(int p, bool enable)
{
    devices[0].vlan_filtering = enable;
    int ret = rtl8372n_vlan_filtering(&ds,p,enable,NULL);
    if (!ret) ds.vlan_filtering = enable;
    devices[0].vlan_filtering = ds.vlan_filtering;
    return ret;
}

static int fid(int p)
{
    assert(regs[RTL8373_PORT_BASED_FID_EN_ADDR] & BIT(p));
    return FIELD_GET(RTL8373_PORT_BASED_FID_FID_MASK(p),regs[RTL8373_PORT_BASED_FID_ADDR(p)]);
}

static u16 svid(int p)
{
    return FIELD_GET(RTL8373_VS_PORT_DFLT_SVID_PORT_DFLT_SVID_MASK(p),
                     regs[RTL8373_VS_PORT_DFLT_SVID_ADDR(p)]);
}

/* Model a lookup in the forced FID followed by S-VLAN and isolation checks. */
static u32 egress(int p, u16 vid, u32 miss)
{
    u32 mask = regs[miss];
    if (miss==RTL8373_L2_UNKN_UC_FLD_PMSK_ADDR && !fid(p) && (lut[2] & RTL8372N_LUT_AGE))
        mask = BIT(lut_port());
    assert(vlans[vid].member & BIT(p));
    return mask & vlans[vid].member & regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(p)];
}

static void check_paths(u32 switched)
{
    const u32 uc = RTL8373_L2_UNKN_UC_FLD_PMSK_ADDR;

    check_flood(users | BIT(3));
    assert(chip.switched==switched && fid(3)==15);
    assert(!regs[RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(3)]);
    assert(regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(3)]==users);
    assert(!(lut[2] & RTL8372N_LUT_AGE));
    for (int p=4; p<=8; ++p) {
        bool local = switched & BIT(p);
        u32 peers = local ? switched & ~BIT(p) : 0;
        u16 tx = 3072+p;
        assert(fid(p)==(local ? 0 : 15));
        assert(svid(p)==(local ? tx+6 : tx));
        assert(regs[RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(p)]==
               (local && ports[p].learning ? RTL8372N_LUT_ENTRIES : 0));
        assert(regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(p)]==(BIT(3)|peers));
        for (int i=0; i<ARRAY_SIZE(floods); ++i) {
            assert(egress(p,svid(p),floods[i])==(BIT(3)|peers));
            assert(egress(3,tx,floods[i])==BIT(p));
        }
    }

    /* The bridge MAC is installed on the host in FID 0. A stale delete
     * after a move must not evict the new owner. Even a learned destination
     * in FID 0 cannot override the CPU's choice of output port.
     */
    assert(!rtl8372n_fdb_update(&ds,3,address,0,true));
    assert(lut_port()==3 && (lut[2] & RTL8372N_LUT_STATIC));
    for (int p=4; p<=8; ++p) {
        assert(egress(p,svid(p),uc)==BIT(3));
        assert(egress(3,3072+p,uc)==BIT(p));
    }
    for (int q=4; q<=8; ++q) {
        if (!(switched & BIT(q)) || !ports[q].learning) continue;
        assert(!rtl8372n_fdb_update(&ds,q,address,0,true));
        assert(!rtl8372n_fdb_update(&ds,3,address,0,false));
        assert(lut_port()==q && (lut[2] & RTL8372N_LUT_STATIC));
        lut[2] &= ~RTL8372N_LUT_STATIC;
        assert(!rtl8372n_fdb_update(&ds,q,address,0,false));
        for (int p=4; p<=8; ++p) {
            if (p!=q)
                assert(egress(p,svid(p),uc)==((switched & BIT(p)) ? BIT(q) : BIT(3)));
            assert(egress(3,3072+p,uc)==BIT(p));
        }
        rtl8372n_port_fast_age(&ds,q);
        assert(!(lut[2] & RTL8372N_LUT_AGE));
    }
    assert(!rtl8372n_fdb_update(&ds,3,address,0,false));
    assert(!(lut[2] & RTL8372N_LUT_AGE));
}

static void check_mxl_bridge(void)
{
    struct switchdev_obj_port_vlan customer = {100, BRIDGE_VLAN_INFO_PVID | BRIDGE_VLAN_INFO_UNTAGGED};
    struct dsa_bridge other = {2, &devices[1]};
    const u32 flood_flags[] = {BR_FLOOD, BR_BCAST_FLOOD, BR_MCAST_FLOOD};

    for (int i=0; i<ARRAY_SIZE(flood_flags); ++i) {
        struct switchdev_brport_flags off = {flood_flags[i],0};
        assert(rtl8372n_port_pre_bridge_flags(&ds,4,off,NULL)==-EINVAL);
        assert(rtl8372n_port_bridge_flags(&ds,4,off,NULL)==-EINVAL);
    }
    struct switchdev_brport_flags locked = {BR_PORT_LOCKED, BR_PORT_LOCKED};
    assert(rtl8372n_port_bridge_flags(&ds,4,locked,NULL)==-EINVAL);
    locked.val=0;
    assert(!rtl8372n_port_bridge_flags(&ds,4,locked,NULL));
    for (u32 mask=0; mask<=users; mask+=BIT(4)) {
        for (int p=4; p<=8; ++p) {
            if (!(mask & BIT(p))) continue;
            assert(!join(p,br));
            learning(p,true);
        }
        check_paths(mask);
        for (int p=8; p>=4; --p)
            if (mask & BIT(p)) leave(p);
        check_paths(0);
    }

    assert(!join(4,br));
    learning(4,true);
    assert(join(5,other)==-EOPNOTSUPP);
    /* The SMI transaction may have committed before the error is reported. */
    late_error = true;
    int before = steps;
    assert(!join(8,br));
    int join_steps = steps-before;
    leave(8);
    for (int n=1; n<=join_steps; ++n) {
        inject = steps+n;
        assert(join(8,br)==-EIO);
        inject = 0;
        check_paths(BIT(4));
    }

    assert(!join(8,br));
    learning(8,true);
    late_error=false;
    inject=steps+1;
    rtl8372n_port_stp_state_set(&ds,8,BR_STATE_BLOCKING);
    inject=0;
    late_error=true;
    for (int i=0; i<=RTL837x_FIDMAX; ++i)
        assert(FIELD_GET(RTL8373_STP_STATE_MASK(8),regs[RTL8373_MSPT_STATE_ADDR(i)])==MSTP_BLOCKING);
    assert(!rtl8372n_set_stp_state(&ds,8,BR_STATE_FORWARDING));
    for (int i=0; i<=RTL837x_FIDMAX; ++i)
        assert(FIELD_GET(RTL8373_STP_STATE_MASK(8),regs[RTL8373_MSPT_STATE_ADDR(i)])==MSTP_FORWARDING);
    for (int state=1; state>=0; --state) {
        before = steps;
        assert(!filtering(4,state));
        int count = steps-before;
        assert(!filtering(4,!state));
        for (int n=1; n<=count; ++n) {
            inject = steps+n;
            assert(filtering(4,state)==-EIO);
            inject = 0;
            check_paths(state ? BIT(4)|BIT(8) : 0);
        }
        if (state) {
            assert(!rtl8372n_fdb_update(&ds,8,address,0,true));
            lut[2] &= ~RTL8372N_LUT_STATIC;
        }
        assert(!filtering(4,state));
        assert(!(lut[2] & RTL8372N_LUT_AGE));
        if (state) {
            assert(!join(6,br));
            learning(6,true);
            customer.obj.orig_dev = &devices[4];
            before = steps;
            assert(!rtl8372n_vlan_add(&ds,4,&customer,NULL));
            assert(chip.pvid[4]==100 && !chip.mxl_filtering);
            assert(!rtl8372n_vlan_del(&ds,4,&customer));
            assert(steps==before && !vlans[100].member && !chip.pvid[4]);
            assert(!rtl8372n_fdb_update(&ds,4,address,100,true));
            assert((lut[1] & RTL8372N_LUT_IVL) && FIELD_GET(RTL8372N_LUT_VID,lut[1])==100);
            assert(!rtl8372n_fdb_update(&ds,4,address,100,false));
            check_paths(0);
            leave(6);
            learning(8,false);
        }
        check_paths(state ? 0 : BIT(4)|BIT(8));
    }
    assert(!rtl8372n_fdb_update(&ds,8,address,0,true));
    before = steps;
    leave(8);
    assert(!(lut[2] & RTL8372N_LUT_AGE));
    int leave_steps = steps-before;
    for (int n=1; n<=leave_steps; ++n) {
        assert(!join(8,br));
        learning(8,true);
        inject = steps+n;
        leave(8);
        inject = 0;
        check_paths(BIT(4));
    }
    late_error = false;
    assert(!join(8,br));
    learning(8,true);
    inject=steps+1;
    second_fault=steps+2;
    leave(8);
    inject=second_fault=0;
    assert(chip.mxl_failed && !chip.mxl_faults);
    check_paths(0);
    assert(!filtering(4,true) && !filtering(4,false));
    check_paths(0);
    leave(4);
    for (int p=3; p<=8; ++p)
        assert((regs[RTL8373_VLAN_PORT_EGR_TAG_ADDR(p)] & RTL8373_VLAN_PORT_EGR_TAG_MODE_MASK(p)) ==
               FIELD_PREP(RTL8373_VLAN_PORT_EGR_TAG_MODE_MASK(p), RTL8372N_EGRESS_KEEP_FORMAT));
    check_tags(true);
}

static void check_mxl_recovery(void)
{
    const u32 missed[] = {RTL8373_PORT_ISO_PORT_PMSK_ADDR(4),
                          RTL8373_VS_PORT_DFLT_SVID_ADDR(4),
                          RTL8373_PORT_BASED_FID_ADDR(4),
                          RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(4)};
    for (int n=0;n<9;n++) {
        reset();
        assert(!rtl8372n_change_tag_protocol(&ds,DSA_TAG_PROTO_MXL862_8021Q));
        assert(!join(4,br) && !join(8,br));
        learning(4,true);
        learning(8,true);
        assert(!rtl8372n_fdb_update(&ds,4,address,0,true));
        inject=steps+1;
        rtl8372n_port_fast_age(&ds,4);
        assert((lut[2] & RTL8372N_LUT_STATIC) && !chip.mxl_failed);
        lut[2]&=~RTL8372N_LUT_STATIC;
        rtl8372n_port_stp_state_set(&ds,4,BR_STATE_BLOCKING);
        inject=steps+1;
        rtl8372n_port_fast_age(&ds,4);
        assert(!(lut[2] & RTL8372N_LUT_AGE) && !chip.mxl_failed);
        assert(!rtl8372n_fdb_update(&ds,4,address,0,true));
        lut[2]&=~RTL8372N_LUT_STATIC;
        learning(8,false);
        inject=steps+1;
        second_fault=steps+2;
        if (n<4) missed_write=missed[n];
        if (n==4) regs[RTL8373_PORT_BASED_FID_EN_ADDR]&=~BIT(4);
        if (n==5 || n==6) third_fault=steps+3;
        late_error=n==6;
        /* Two flush attempts, five ports with four writes each, full flush. */
        if (n==7) third_fault=steps+2+5*4+1+1;
        rtl8372n_port_fast_age(&ds,4);
        assert(chip.mxl_failed && !chip.switched && !(lut[2] & RTL8372N_LUT_AGE));
        assert(!devices[8].detached && rtl8372n_mxl_cpu_only(&ports[8]));
        if (n==6 || n==8) {
            assert(!chip.mxl_faults && !devices[4].detached);
            assert(!devices[3].events);
            check_paths(0);
        } else {
            assert(chip.mxl_faults==BIT(4) && devices[4].detached && devices[4].down);
            assert(devices[3].events==1);
            assert(rtl8372n_mxl_switch(&ds,BIT(4))==-EIO);
            rtl8372n_port_stp_state_set(&ds,4,BR_STATE_FORWARDING);
            for (int i=0;i<=RTL837x_FIDMAX;i++)
                assert(FIELD_GET(RTL8373_STP_STATE_MASK(4),regs[RTL8373_MSPT_STATE_ADDR(i)])==MSTP_DISABLE);
        }
        missed_write=UINT32_MAX;
        late_error=false;
        rtl8372n_teardown(&ds);
    }
    puts("PASS: fast-age retries, fallback readback, third MDIO fault and dropped register writes");
}

enum { ROLLBACK, CPU_ONLY, LOST_SVID, FLUSH_FAILED, REMOVED };

static int fail_filter(int scenario)
{
    reset();
    assert(!rtl8372n_change_tag_protocol(&ds,DSA_TAG_PROTO_MXL862_8021Q));
    assert(!chip.mxl_faults && !chip.mxl_failed);
    assert(!join(4,br) && !join(8,br));
    learning(4,true);
    learning(8,true);
    devices[3].dsa = scenario!=REMOVED;
    inject=steps+1;
    if (scenario!=ROLLBACK) second_fault=steps+2;
    if (scenario==LOST_SVID || scenario==REMOVED)
        missed_write=RTL8373_VS_PORT_DFLT_SVID_ADDR(4);
    if (scenario==FLUSH_FAILED)
        third_fault=steps+2+5*4+1; /* All five ports share this flush. */
    return filtering(4,true);
}

static void check_vlan_failure(void)
{
    for (int scenario=ROLLBACK; scenario<=REMOVED; scenario++) {
        assert(fail_filter(scenario)==-EIO && !ds.vlan_filtering);
        if (scenario==ROLLBACK) {
            assert(!chip.mxl_failed && !chip.mxl_faults);
            check_paths(BIT(4)|BIT(8));
        } else if (scenario==CPU_ONLY) {
            assert(chip.mxl_failed && !chip.mxl_faults);
            check_paths(0);
        } else {
            assert(chip.mxl_failed && !chip.switched);
            assert(chip.mxl_faults==(scenario==FLUSH_FAILED ? users : BIT(4)));
            assert(devices[4].detached && devices[4].down);
            if (scenario!=FLUSH_FAILED) assert(svid(4)==3082);
            assert(devices[3].events==(scenario!=REMOVED));
            rtl8372n_mxl_fallback(&ds);
            assert(rtl8372n_mxl_switch(&ds,BIT(4))==-EIO);
        }
        assert(devices[3].events==(scenario==LOST_SVID || scenario==FLUSH_FAILED));
        missed_write=UINT32_MAX;
        rtl8372n_teardown(&ds);
        assert(!chip.mxl_faults && !chip.mxl_failed);
    }
    puts("PASS: VLAN rollback, verified fallback, detached ports, one conduit event, teardown and reprobe");
}

#define ACCESS (BRIDGE_VLAN_INFO_PVID | BRIDGE_VLAN_INFO_UNTAGGED)

static int change(int p, u16 vid, int flags)
{
    struct switchdev_obj_port_vlan v = { .vid=vid, .obj.orig_dev=&devices[p] };
    if (flags < 0)
        return rtl8372n_vlan_del(&ds,p,&v);
    v.flags = flags;
    v.changed = !!(chip.vlan[vid].member & BIT(p));
    return rtl8372n_vlan_add(&ds,p,&v,NULL);
}

static void vlan_setup(void)
{
    reset();
    assert(!rtl8372n_change_tag_protocol(&ds,DSA_TAG_PROTO_MXL862_8021Q));
    assert(!rtl8372n_connect_tag_protocol(&ds,priv.tag_proto) && registered);
    for (int p=4; p<=8; ++p) {
        assert(!join(p,br));
        learning(p,true);
        if (p<8) assert(!change(p,p<=5 ? 100 : 200,ACCESS));
    }
    assert(!change(8,100,0) && !change(8,200,0));
    assert(!chip.mxl_filtering && !vlans[100].member && !vlans[200].member);
}

/* Decode the programmed C2S and VLAN words independently of the driver.
 * Return the flood mask after both membership checks and port isolation.
 */
static u32 vlan_flood(int p, u16 vid, u16 service, u16 *rx)
{
    u32 mask = regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(p)];
    u16 match = 0;

    if (!vid) {
        if (FIELD_GET(RTL8373_VLAN_PORT_AFT_CTAG_ACCEPT_TYPE_MASK(p),
                      regs[RTL8373_VLAN_PORT_AFT_ADDR(p)]) == 1)
            return 0;
        vid = FIELD_GET(RTL8373_VLAN_PORT_PB_VLAN_PVID_MASK(p),
                        regs[RTL8373_VLAN_PORT_PB_VLAN_ADDR(p)]);
    }
    if (regs[RTL8373_VLAN_CTRL_ADDR] & 4) {
        if ((regs[RTL8373_VLAN_PORT_IGR_FLTR_ADDR(p)] & BIT(p)) &&
            !(vlans[vid].member & BIT(p))) return 0;
        mask &= vlans[vid].member;
    }
    for (int i=0; i<128; i++) {
        u32 hi = regs[0x57e4 + 8*i];
        assert(!(hi & BIT(3)));
        if ((hi & BIT(p)) && (hi>>10)==vid) {
            assert(!match);
            match = regs[0x57e0 + 8*i];
        }
    }
    *rx = match ? match : (p==3 ? service : svid(p));
    assert(vlans[*rx].member & BIT(p));
    return mask & vlans[*rx].member;
}

static void check_filtered_paths(void)
{
    u16 rx = 0;
    assert(chip.mxl_filtering && chip.switched==users && chip.c2s_count==6);
    assert((regs[RTL8373_VLAN_CTRL_ADDR] & 7)==6 && fid(3)==15);
    assert(!(regs[RTL8373_PORT_BASED_FID_EN_ADDR] & users));
    assert(vlans[100].untag==(BIT(4)|BIT(5)) && vlans[200].untag==(BIT(6)|BIT(7)));
    assert(vlans[100].member==(BIT(3)|BIT(4)|BIT(5)|BIT(8)));
    assert(vlans[200].member==(BIT(3)|BIT(6)|BIT(7)|BIT(8)));
    assert(!vlan_flood(8,0,0,&rx));
    for (int p=4; p<=8; p++) {
        assert(svid(p)==3072+p);
        assert(FIELD_GET(RTL8373_VLAN_PORT_EGR_KEEP_PMSK_MASK(p),
                         regs[RTL8373_VLAN_PORT_EGR_KEEP_ADDR(p)])==BIT(3));
        assert(!(regs[RTL8373_VLAN_PORT_EGR_TAG_ADDR(p)] &
                 RTL8373_VLAN_PORT_EGR_TAG_MODE_MASK(p)));
        assert(regs[RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(p)]==RTL8372N_LUT_ENTRIES);
        assert(vlan_flood(3,0,3072+p,&rx)==BIT(p) && rx==3072+p);
        if (p<8) {
            assert(vlan_flood(p,0,0,&rx)==(BIT(3)|BIT(p^1)|BIT(8)));
            assert(rx==3078+p);
        }
        for (int vid=1; vid<=4095; ++vid) {
            u32 mask = vlan_flood(p,vid,0,&rx);
            if ((vid==100 && (p<=5 || p==8)) || (vid==200 && p>=6)) {
                assert(mask==(vlans[vid].member & ~BIT(p)) && rx==3078+p);
                assert(vlan_flood(3,vid,3072+p,&rx)==BIT(p) && rx==3072+p);
            } else {
                assert(!(mask & users));
                if (mask) assert(rx==3072+p);
            }
        }
    }
}

static void check_transparent(void)
{
    assert(!chip.mxl_filtering && !chip.c2s_count && !chip.switched);
    assert(!(regs[RTL8373_VLAN_CTRL_ADDR] & 4));
    for (int i=0;i<128;i++) assert(!regs[0x57e4+8*i]);
    for (int p=4;p<=8;p++) {
        assert(rtl8372n_mxl_cpu_only(&ports[p]));
        assert(!(regs[RTL8373_VLAN_PORT_IGR_FLTR_ADDR(p)] & BIT(p)));
        assert(!FIELD_GET(RTL8373_VLAN_PORT_AFT_CTAG_ACCEPT_TYPE_MASK(p),
                          regs[RTL8373_VLAN_PORT_AFT_ADDR(p)]));
    }
    check_tags(true);
}

/* net/core/dev.c updates netif_running() before ndo_open/ndo_stop. */
static void close_port(int p)
{
    assert(devices[p].running);
    devices[p].running = false;
    rtl8372n_port_disable(&ds,p);
}

static int open_port(int p)
{
    assert(!devices[p].running);
    devices[p].running = true;
    int ret = rtl8372n_port_enable(&ds,p,NULL);
    if (ret) devices[p].running = false;
    return ret;
}

static void check_idle_paths(void)
{
    const u32 active = BIT(5)|BIT(6)|BIT(7);
    u16 rx;

    assert(chip.mxl_filtering && chip.switched==active && chip.c2s_count==3);
    assert(vlans[100].member==(BIT(3)|BIT(5)) && vlans[100].untag==BIT(5));
    assert(vlans[200].member==(BIT(3)|BIT(6)|BIT(7)) && vlans[200].untag==(BIT(6)|BIT(7)));
    for (int p=4; p<=8; p++) {
        if (!(active & BIT(p))) {
            assert(fid(p)==15 && svid(p)==3072+p);
            assert(regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(p)]==BIT(3));
            assert(!regs[RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(p)]);
            assert(!(vlan_flood(p,100,0,&rx) & users));
            assert(!(vlan_flood(p,200,0,&rx) & users));
            continue;
        }
        assert(regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(p)]==(BIT(3)|(active & ~BIT(p))));
        assert(regs[RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(p)]==RTL8372N_LUT_ENTRIES);
        assert(vlan_flood(p,0,0,&rx)==(BIT(3)|(p==5 ? 0 : BIT(p^1))) && rx==3078+p);
        assert(vlan_flood(3,0,3072+p,&rx)==BIT(p) && rx==3072+p);
    }
}

static void idle_setup(void)
{
    vlan_setup();
    for (int p=4; p<=8; p+=4) {
        close_port(p);
        leave(p);
        rtl8372n_port_stp_state_set(&ds,p,BR_STATE_FORWARDING);
        for (int i=0; i<=RTL837x_FIDMAX; i++)
            assert(FIELD_GET(RTL8373_STP_STATE_MASK(p),regs[RTL8373_MSPT_STATE_ADDR(i)])==MSTP_DISABLE);
    }
    assert(!filtering(5,true));
    check_idle_paths();
}

static void check_idle_ports(void)
{
    u16 rx;

    idle_setup();
    for (int p=4; p<=8; p+=4) {
        /* Both service rows remain reserved even on an idle user. */
        for (int off=0; off<=6; off+=6) {
            assert(!change(5,3072+p+off,0));
            check_transparent();
            assert(!change(5,3072+p+off,-1));
            check_idle_paths();
        }
        devices[p].upper = true;
        assert(!change(5,100,ACCESS));
        check_transparent();
        devices[p].upper = false;
        assert(!change(5,100,ACCESS));
        check_idle_paths();

        assert(!open_port(p));
        rtl8372n_port_stp_state_set(&ds,p,BR_STATE_FORWARDING);
        for (int i=0; i<=RTL837x_FIDMAX; i++)
            assert(FIELD_GET(RTL8373_STP_STATE_MASK(p),regs[RTL8373_MSPT_STATE_ADDR(i)])==MSTP_FORWARDING);
        check_transparent();
        /* Loss of carrier alone must not make a standalone port idle. */
        devices[p].down = true;
        assert(!change(5,100,ACCESS));
        check_transparent();
        devices[p].down = false;
        close_port(p);
        check_idle_paths();
        assert(!join(p,br) && (chip.switched & BIT(p)));
        assert(!change(p,100,p==4 ? ACCESS : 0));
        learning(p,true);
        assert(vlan_flood(5,0,0,&rx)==(BIT(3)|BIT(p)) && rx==3083);
        leave(p);
        assert(!chip.pvid[p] && !(chip.vlan[100].member & BIT(p)));
        check_idle_paths();
    }
    for (int p=5; p<=7; p++) {
        close_port(p);
        leave(p);
    }
    check_transparent();
    rtl8372n_teardown(&ds);

    idle_setup();
    /* A stale customer membership must not reopen a standalone port. */
    assert(!change(4,100,ACCESS));
    check_transparent();
    assert(!change(4,100,-1));
    check_idle_paths();
    /* During join rollback DSA calls leave before clearing dp->bridge. */
    assert(!join(4,br));
    rtl8372n_port_bridge_leave(&ds,4,br);
    ports[4].bridge = 0;
    check_transparent();
    assert(!change(5,100,ACCESS));
    check_idle_paths();
    assert(!open_port(4));
    inject = steps+1;
    close_port(4);
    inject = 0;
    check_transparent();
    assert(!open_port(8));
    devices[3].dsa = false;
    close_port(8);
    check_transparent();
    rtl8372n_teardown(&ds);

    for (int p=4; p<=8; p+=4) {
        idle_setup();
        missed_write = RTL8373_VLAN_C2S_ENTRY_ADDR(0)+4;
        assert(open_port(p)==-EIO);
        assert(!devices[p].running && devices[p].detached && devices[p].down);
        assert(!chip.switched && chip.mxl_faults==users && devices[3].events==1);
        missed_write = UINT32_MAX;
        assert(open_port(p)==-EIO);
        rtl8372n_teardown(&ds);
    }
    puts("PASS: idle PHY and SerDes isolation, reserved SVIDs, bridge changes, reopen and stop failures");
}

static void check_full_c2s(void)
{
    u16 rx;

    /* The last two entries share VID 521 so both must switch to a peer. */
    assert(chip.mxl_filtering && chip.c2s_count==128);
    assert(regs[0x57e4+8*127]==((521<<10)|BIT(8)) && regs[0x57e0+8*127]==3086);
    assert(vlan_flood(8,521,0,&rx)==(BIT(3)|BIT(4)) && rx==3086);
    assert(vlan_flood(4,521,0,&rx)==(BIT(3)|BIT(8)) && rx==3082);
    assert(!vlan_flood(8,522,0,&rx));
}

static void check_mxl_vlans(void)
{
    struct switchdev_attr attr = {.orig_dev=&devices[8], .id=SWITCHDEV_ATTR_ID_BRIDGE_VLAN_PROTOCOL};
    struct switchdev_notifier_port_attr_info info = {&attr};
    struct net_bridge master = {0};
    struct net_bridge_port bp = {&master,&devices[4],1};
    struct net_bridge_vlan v = {.port=&bp,.vid=100,.state=BR_STATE_FORWARDING};
    struct net_bridge_vlan_group vg = {100, BR_STATE_FORWARDING};
    bool changed = false;
    struct net_device upper = {.upper=true};
    struct netdev_notifier_changeupper_info link = {true,&upper};
    struct switchdev_obj_port_vlan host = {.vid=300};
    u16 rx;

    vlan_setup();
    /* The registered MXL notifier must ignore ports on the integrated switch. */
    assert(registered);
    check_vlan_state_offload();
    assert(!rtl8372n_fdb_update(&ds,3,address,100,true));
    assert(!filtering(4,true));
    check_filtered_paths();
    assert(!change(4,100,0));
    assert(!chip.pvid[4] && !(vlans[100].untag&BIT(4)) && !vlan_flood(4,0,0,&rx));
    assert(!change(4,100,ACCESS));
    devices[4].pvid = 100;
    assert(!change(4,200,ACCESS) && chip.pvid[4]==200);
    assert(!change(4,200,-1) && chip.pvid[4]==100);
    assert(!change(8,100,-1));
    assert(vlan_flood(4,0,0,&rx)==(BIT(3)|BIT(5)));
    assert(!vlan_flood(8,100,0,&rx));
    assert(!change(8,100,0));
    assert((lut[2] & RTL8372N_LUT_STATIC) && lut_port()==3);
    assert(!rtl8372n_fdb_update(&ds,3,address,100,false));
    check_filtered_paths();

    for (int i=4; i<=8; i++) {
        for (int off=0;off<=6;off+=6) {
            assert(!change(i,3072+i+off,0));
            check_transparent();
            assert(!change(i,3072+i+off,-1));
            check_filtered_paths();
        }
    }
    assert(!rtl8372n_vlan_add(&ds,4,&host,NULL) && !chip.vlan[300].member);
    assert(!rtl8372n_vlan_del(&ds,4,&host));
    /* The VLAN core rejects this link without issuing an unlink. */
    assert(!rtl8372n_port_prechangeupper(&ds,4,&link));
    check_transparent();
    run_upper_work(&priv.upper_recheck);
    check_filtered_paths();
    assert(!rtl8372n_port_prechangeupper(&ds,4,&link));
    devices[4].upper=true;
    run_upper_work(&priv.upper_recheck);
    check_transparent();
    assert(!change(4,100,ACCESS));
    check_transparent();
    devices[4].upper=link.linking=false;
    assert(!rtl8372n_port_prechangeupper(&ds,4,&link));
    check_filtered_paths();
    assert(!br_vlan_modify_state(&vg,&v,BR_STATE_BLOCKING,&changed,NULL));
    assert(changed && vg.state==BR_STATE_BLOCKING && chip.vlan[100].blocked==BIT(4));
    assert(!change(4,100,ACCESS));
    check_transparent();
    assert(!br_vlan_modify_state(&vg,&v,BR_STATE_FORWARDING,&changed,NULL));
    check_filtered_paths();
    struct switchdev_obj_port_vlan replay = {.vid=100,.obj.orig_dev=&devices[8],.non_forwarding=true};
    assert(!rtl8372n_vlan_add(&ds,8,&replay,NULL));
    check_transparent();
    assert(!change(8,100,-1) && !change(8,100,0));
    check_filtered_paths();
    assert(!registered->notifier_call(registered,SWITCHDEV_PORT_ATTR_SET,&info));
    assert(chip.mxl_filtering);
    attr.orig_dev=&devices[0];
    assert(registered->notifier_call(registered,SWITCHDEV_PORT_ATTR_SET,&info)==1);
    devices[0].proto=ETH_P_8021AD;
    assert(!change(8,100,0));
    check_transparent();
    devices[0].proto=ETH_P_8021Q;
    assert(!change(8,100,0));
    check_filtered_paths();
    assert(!filtering(4,false));
    check_paths(users);
    for (int vid=401;vid<=521;vid++) assert(!change(8,vid,0));
    assert(!change(4,521,0));
    assert(!filtering(4,true));
    check_full_c2s();
    assert(!change(8,522,0));
    check_transparent();
    assert(vlan_flood(8,521,0,&rx)==BIT(3) && rx==3080);
    assert(vlan_flood(8,522,0,&rx)==BIT(3) && rx==3080);
    assert(!change(8,522,-1));
    check_full_c2s();
    assert(!change(4,521,-1));
    leave(8);
    check_transparent();
    assert(!join(8,br) && chip.mxl_filtering && chip.c2s_count==4);
    assert(!change(8,100,0) && !change(8,200,0));
    learning(8,true);
    check_filtered_paths();
    link.linking=true;
    assert(!rtl8372n_port_prechangeupper(&ds,4,&link));
    assert(priv.upper_recheck.pending);
    rtl8372n_teardown(&ds);
    assert(!registered && !priv.upper_recheck.pending);
    check_tags(false);
    puts("PASS: filtered MXL access/trunk, all C-VIDs, CPU TX, PVID, port state, protocol, upper and 128/129 matches");
}

static void check_mxl_vlan_faults(void)
{
    vlan_setup();
    int start = steps;
    assert(!filtering(4,true));
    int enter = steps-start;
    start = steps;
    assert(!change(8,100,-1));
    int remove = steps-start;
    rtl8372n_teardown(&ds);

    /* Fail each bus operation before or after the write. A failed
     * removal may never leave the old port in the forwarding mask.
     */
    for (int after=0; after<=1; after++) {
        for (int n=1; n<=enter; n++) {
            vlan_setup();
            late_error = after;
            inject = steps+n;
            int ret = filtering(4,true);
            inject = 0;
            if (ret) {
                assert(ret==-EIO && !ds.vlan_filtering);
                check_paths(users);
            } else {
                assert(!chip.mxl_failed && chip.mxl_filtering && chip.c2s_count==6);
            }
            rtl8372n_teardown(&ds);
        }
        for (int n=1; n<=remove; n++) {
            u16 rx;
            vlan_setup();
            assert(!filtering(4,true));
            late_error = after;
            inject=steps+n;
            assert(!change(8,100,-1));
            inject=0;
            assert(!chip.mxl_failed && chip.mxl_filtering && chip.c2s_count==5);
            assert(vlan_flood(4,0,0,&rx)==(BIT(3)|BIT(5)));
            assert(!vlan_flood(8,100,0,&rx));
            rtl8372n_teardown(&ds);
        }
    }
    vlan_setup();
    missed_write=RTL8373_VS_PORT_DFLT_SVID_ADDR(4);
    assert(filtering(4,true)==-EIO);
    /* One default-SVID register holds both ports 4 and 5. */
    assert(!chip.mxl_filtering && !chip.switched && chip.mxl_faults==(BIT(4)|BIT(5)));
    missed_write=UINT32_MAX;
    rtl8372n_teardown(&ds);

    vlan_setup();
    missed_write=RTL8373_VLAN_C2S_ENTRY_ADDR(0)+4;
    assert(!filtering(4,true) && chip.mxl_failed);
    check_transparent();
    missed_write=UINT32_MAX;
    rtl8372n_teardown(&ds);

    vlan_setup();
    assert(!filtering(4,true));
    missed_write=RTL8373_VLAN_C2S_ENTRY_ADDR(0)+4;
    assert(change(8,100,-1)==-EIO);
    assert(!chip.switched && chip.mxl_faults==users && devices[3].events==1);
    for (int p=4;p<=8;p++) assert(devices[p].detached && devices[p].down);
    missed_write=UINT32_MAX;
    rtl8372n_teardown(&ds);

    /* Another DSA tree failed the unfilter request. The bridge flag
     * is still false when DSA asks this driver to roll back.
     */
    vlan_setup();
    assert(!filtering(4,true) && !filtering(4,false));
    inject=steps+1;
    assert(!rtl8372n_vlan_filtering(&ds,4,true,NULL) && chip.mxl_failed);
    check_transparent();
    rtl8372n_teardown(&ds);
    printf("PASS: %d enable and %d delete fault points, before/after writes, stuck SVID/C2S and reverse rollback\n",
           enter,remove);
}

int main(void)
{
    struct switchdev_obj_port_vlan reserved = {3076, 0};
    reset();
    assert(!rtl8372n_vlan_add(&ds,4,&reserved,NULL));
    assert(!rtl8372n_vlan_del(&ds,4,&reserved));
    check_rtl_bridge();
    reset();
    if (!CONFIG_NET_DSA_TAG_MXL862_8021Q) {
        check_vlan_state_offload();
        assert(rtl8372n_change_tag_protocol(&ds,DSA_TAG_PROTO_MXL862_8021Q)==-EPROTONOSUPPORT);
        assert(!steps);
        check_tags(false);
        puts("PASS: RTL8_4 fallback without MXL");
        return 0;
    }
    assert(!rtl8372n_change_tag_protocol(&ds,DSA_TAG_PROTO_MXL862_8021Q));
    int count = steps;
    assert(!(regs[RTL8373_CPU_TAG_CTRL_ADDR] & RTL8373_CPU_TAG_CTRL_EXT_CPUTAG_EN_MASK));
    assert(!(regs[RTL8373_CPU_TAG_AWARE_CTRL_ADDR] & BIT(3)));
    assert(regs[RTL8373_VS_GLB_CTRL_ADDR] == ETH_P_8021Q);
    for (int i=0; i<=RTL837x_C2SIDXMAX; ++i) {
        assert(!regs[RTL8373_VLAN_C2S_ENTRY_ADDR(i)]);
        assert(!regs[RTL8373_VLAN_C2S_ENTRY_ADDR(i)+4]);
    }
    check_tags(true);
    ds.setup = true;
    assert(rtl8372n_change_tag_protocol(&ds,DSA_TAG_PROTO_RTL8_4)==-EBUSY);
    for (int i=3072; i<=4095; i++) {
        /* Replaying customer VLANs must leave both service ranges intact. */
        reserved.vid = i;
        reserved.obj.orig_dev = &devices[4];
        assert(!rtl8372n_vlan_add(&ds,4,&reserved,NULL));
        assert(!rtl8372n_vlan_del(&ds,3,&reserved));
        assert(!rtl8372n_vlan_del(&ds,4,&reserved));
    }
    assert(steps==count);
    check_tags(true);
    check_mxl_bridge();
    ports[8].user = NULL;
    rtl8372n_teardown(&ds);
    check_tags(false);
    check_vlan_failure();
    check_mxl_recovery();
    check_mxl_vlans();
    check_idle_ports();
    check_mxl_vlan_faults();
    /* An unused port inside the range must not be included by a fixed mask. */
    reset();
    ports[6].user = NULL;
    users &= ~BIT(6);
    assert(!rtl8372n_change_tag_protocol(&ds,DSA_TAG_PROTO_MXL862_8021Q));
    check_tags(true);
    assert(!filters[0xc06] && !vlans[0xc06].member);
    rtl8372n_teardown(&ds);
    check_tags(false);
    for (int i=1; i<=count; i++) {
        reset();
        inject = i;
        int result = rtl8372n_change_tag_protocol(&ds,DSA_TAG_PROTO_MXL862_8021Q);
        assert(result==-EIO || result==-ENOMEM);
        assert(priv.tag_proto==DSA_TAG_PROTO_RTL8_4);
        rtl8372n_teardown(&ds);
        check_tags(false);
    }
    printf("PASS: 32 MXL bridge subsets, directional tags, FDB moves, VLAN fallback, RTL8_4 and %d setup faults\n",count);
    return 0;
}
"""

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "rtl837x_vlan"
        for enabled in (0, 1):
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-O2", "-I", driver,
                            "-fsanitize=undefined", "-fno-sanitize-recover=all",
                            f"-DCONFIG_NET_DSA_TAG_MXL862_8021Q={enabled}", "-x", "c", "-", "-o", exe],
                           input=code, text=True, check=True)
            subprocess.run([exe], check=True)
