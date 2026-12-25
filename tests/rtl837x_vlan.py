#!/usr/bin/env python3
"""Exercise RTL8372N service tags, bridge isolation and C-VLAN rollback."""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

driver = Path(__file__).resolve().parents[1] / "package/kernel/rtl837x-dsa/src"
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
#include <stdio.h>
#include <string.h>
#include "rtl8373_reg_definition.h"

typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;
#define BIT(n) (1u << (n))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define GENMASK(h,l) ((BIT((h)+1) - 1) & ~(BIT(l) - 1))
#define __ffs(v) __builtin_ctz(v)
#define FIELD_PREP(mask,v) (((u32)(v) << __ffs(mask)) & (mask))
#define IS_ENABLED(x) (x)
#define dev_dbg(...) ((void)0)
#define dev_err(...) ((void)0)
#define NL_SET_ERR_MSG_MOD(...) ((void)0)
#define guard(x) guard_rtnl
#define guard_rtnl() ((void)0)
#define BRIDGE_VLAN_INFO_PVID 2
#define BRIDGE_VLAN_INFO_UNTAGGED 4
struct mutex {};
struct rtl8372n_pcs {};
"""
code += defines(chip, "RTL8372N_") + defines(header, "RTL837x_C2SIDXMAX")
code += defines(tag, "DSA_8021Q_")
code += header[header.index("struct rtl837x_vlan_4k {"):header.index("struct rtl837x_vlan_data {")]
code += chip[chip.rindex("static const struct {", 0, chip.index("} rtl8372n_flood_regs[]")):
             chip.index("static int rtl8372n_detect")]
code += r"""
struct netlink_ext_ack;
struct switchdev_obj_port_vlan { u16 vid, flags; };
struct dsa_bridge { int id; };
enum dsa_tag_protocol { DSA_TAG_PROTO_RTL8_4, DSA_TAG_PROTO_MXL862_8021Q };
struct rtl837x_priv {
    struct rtl8372n *chip_data;
    struct rtl837x_ops *ops;
    enum dsa_tag_protocol tag_proto;
    u32 *map;
    struct dsa_switch *ds;
};
struct rtl837x_ops {
    int (*get_vlan_4k)(struct rtl837x_priv *, u32, struct rtl837x_vlan_4k *);
    int (*set_vlan_4k)(struct rtl837x_priv *, const struct rtl837x_vlan_4k *);
};
struct dsa_port {
    struct dsa_switch *ds;
    int index, bridge, conduit;
    bool filtering, user;
};
struct dsa_switch { struct rtl837x_priv *priv; int index; bool setup; };
struct sk_buff { struct dsa_port *dev; bool offload_fwd_mark; };
#define dsa_user_to_port(dev) (dev)
static struct dsa_port ports[9];
#define dsa_switch_for_each_port(p,d) for ((p)=ports; (p)<ports+9; (p)++)
#define dsa_switch_for_each_user_port(p,d) dsa_switch_for_each_port(p,d) if ((p)->user)
#define dsa_switch_for_each_cpu_port(p,d) dsa_switch_for_each_port(p,d) if ((p)->index==3)
#define dsa_cpu_ports(d) BIT(3)
#define dsa_port_to_conduit(p) ((p)->conduit)
#define dsa_port_offloads_bridge(p,b) ((p)->bridge==(b)->id)
#define dsa_to_port(d,p) ((void)(d), &ports[p])
#define dsa_is_user_port(d,p) (ports[p].user)
#define dsa_port_is_vlan_filtering(p) ((p)->filtering)
#define rtl8372n_port_fast_age(ds,p) ((void)0)
#define rtl8372n_flush_ports(p,mask,all) 0

static struct rtl837x_vlan_4k vlans[4096];
static u32 regs[0x10000];
static bool filters[4096];
static int steps, inject;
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
#define OLD_FLOOD(i) (0xabcd0207u | ((i) << 12))
#define OLD_MISS(i) (0xacefffffu ^ ((i) << 20))
static bool fault(void) { return ++steps==inject; }
static int regmap_update_bits(u32 *map, u32 reg, u32 mask, u32 value)
{
    assert(reg < 0x10000);
    if (fault()) return -EIO;
    map[reg] = (map[reg] & ~mask) | (value & mask);
    return 0;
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
        assert(p->chip_data->tagged_ports == users && p->chip_data->flood_count==9);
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
    if (fault()) return -EIO;
    vlans[vlan->vid] = *vlan;
    return 0;
}
static int vlan_vid_add(int dev, u16 proto, u16 vid)
{
    assert(dev==3 && proto==htons(ETH_P_8021Q) && !filters[vid]);
    if (fault()) return -ENOMEM;
    filters[vid] = true;
    return 0;
}
static void vlan_vid_del(int dev, u16 proto, u16 vid)
{
    assert(dev==3 && proto==htons(ETH_P_8021Q) && filters[vid]);
    filters[vid] = false;
}
"""
code += function(common, "rtl837x_reg_bits_write")
code += function(tag, "dsa_tag_8021q_standalone_vid") + function(tag, "vid_is_dsa_8021q")
code += function((dsa / "tag.h").read_text(), "dsa_default_offload_fwd_mark")
for name in ("drop_untagged", "set_pvid", "set_tag_rtl", "teardown_tag_rtl", "set_mxl_flood",
             "teardown_tag_8021q", "set_tag_8021q", "change_tag_protocol", "reserved_vid",
             "set_egress_mode", "vlan_filtering", "port_vlan_change", "vlan_add", "vlan_del",
             "port_add_isolation", "port_remove_isolation", "port_bridge_leave",
             "port_bridge_join", "teardown"):
    code += function(chip, "rtl8372n_" + name)
code += r"""
static struct rtl837x_ops ops = {get, put};
static struct rtl8372n chip;
static struct rtl837x_priv priv = {&chip, &ops, DSA_TAG_PROTO_RTL8_4, regs};
static struct dsa_switch ds = {&priv};

static void check_flood(u32 active)
{
    assert(chip.flood_count == (active ? 9 : 0));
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
    assert(chip.tagged_ports == (active ? GENMASK(8,4) : 0));
    assert(regs[RTL8373_VS_UPLINK_PORT_ADDR] == (active ? BIT(3) : 0));
    assert(!!(regs[RTL8373_VLAN_CTRL_ADDR] & RTL8373_VLAN_CTRL_CVLAN_FILTER_MASK) == !active);
    for (int p=4; p<=8; ++p) {
        u16 vid = 0xc00 | p;
        assert(filters[vid] == active);
        assert(vlans[vid].member == (active ? BIT(3) | BIT(p) : 0));
        assert(vlans[vid].untag == (active ? BIT(p) : 0));
        assert(((regs[RTL8373_VS_PORT_DFLT_SVID_ADDR(p)] >>
                 RTL8373_VS_PORT_DFLT_SVID_PORT_DFLT_SVID_OFFSET(p)) & 0xfff) ==
               (active ? vid : 0));
    }
}

static void reset(void)
{
    inject = 0;
    priv.ds = &ds;
    ds.setup = false;
    users = GENMASK(8,4);
    for (int i=0; i<ARRAY_SIZE(floods); i++) regs[floods[i]] = OLD_FLOOD(i);
    for (int i=0; i<ARRAY_SIZE(misses); i++) regs[misses[i]] = OLD_MISS(i);
    regs[RTL8373_VLAN_CTRL_ADDR] = RTL8373_VLAN_CTRL_CVLAN_FILTER_MASK;
    for (int p=3; p<=8; ++p) {
        ports[p] = (struct dsa_port){.ds=&ds,.index=p,.conduit=3,.user=p>3};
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
    struct sk_buff skb = {.dev=&ports[8]};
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

static void check_mxl_bridge(void)
{
    struct dsa_bridge br = {1};
    int before = steps;

    /* Even a matching peer must not cause an isolation register write. */
    ports[4].bridge = ports[8].bridge = br.id;
    assert(rtl8372n_port_bridge_join(&ds,8,br,NULL,NULL) == -EOPNOTSUPP);
    assert(steps==before);
    ports[4].bridge = ports[8].bridge = 0;
    for (int p=4; p<=8; ++p) {
        struct sk_buff skb = {.dev=&ports[p], .offload_fwd_mark=true};
        bool tx_offload = false;
        u32 member = vlans[0xc00 | p].member;

        /* Only the CPU is a common member, even for ports on the same bridge. */
        for (int q=4; q<=8; ++q)
            if (p!=q) assert((member & vlans[0xc00 | q].member) == BIT(3));
        for (int i=0; i<ARRAY_SIZE(floods); ++i) {
            u32 permitted = member & regs[floods[i]];
            assert((permitted & regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(p)]) == BIT(3));
            assert((permitted & regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(3)]) == BIT(p));
        }

        /* dsa_port_bridge_join installs dp->bridge before notifying the
         * driver and destroys it again on -EOPNOTSUPP.
         */
        ports[p].bridge = br.id;
        assert(rtl8372n_port_bridge_join(&ds,p,br,&tx_offload,NULL) == -EOPNOTSUPP);
        assert(!tx_offload && steps==before);
        ports[p].bridge = 0;
        dsa_default_offload_fwd_mark(&skb);
        assert(!skb.offload_fwd_mark);
    }
    /* Software bridge VLAN 100 is absent from the switch's table. */
    assert(!vlans[100].member);
    for (int p=3; p<=8; ++p) {
        assert(regs[RTL8373_PORT_ISO_PORT_PMSK_ADDR(p)] == (p==3 ? GENMASK(8,4) : BIT(3)));
        assert((regs[RTL8373_VLAN_PORT_EGR_TAG_ADDR(p)] & RTL8373_VLAN_PORT_EGR_TAG_MODE_MASK(p)) ==
               FIELD_PREP(RTL8373_VLAN_PORT_EGR_TAG_MODE_MASK(p), RTL8372N_EGRESS_KEEP_FORMAT));
    }
    check_tags(true);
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
        reserved.vid = i;
        assert(rtl8372n_vlan_add(&ds,4,&reserved,NULL)==-EINVAL);
        assert(rtl8372n_vlan_del(&ds,3,&reserved)==-EINVAL);
    }
    assert(steps==count);
    check_mxl_bridge();
    ports[8].user = false;
    rtl8372n_teardown(&ds);
    check_tags(false);
    /* An unused port inside the range must not be included by a fixed mask. */
    reset();
    ports[6].user = false;
    users &= ~BIT(6);
    assert(!rtl8372n_change_tag_protocol(&ds,DSA_TAG_PROTO_MXL862_8021Q));
    check_flood(BIT(3)|users);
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
    printf("PASS: five service VLANs, C-VLAN/PVID and flood rollback, MXL software and RTL8_4 hardware bridges, %d setup faults\n",count);
}
"""

with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "rtl837x_vlan"
    for enabled in (0, 1):
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-O2", "-I", driver,
                        f"-DCONFIG_NET_DSA_TAG_MXL862_8021Q={enabled}", "-x", "c", "-", "-o", exe],
                       input=code, text=True, check=True)
        subprocess.run([exe], check=True)
