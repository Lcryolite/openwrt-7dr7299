"""Exercise the RTL8372N indirect FDB reader and Linux DSA dump callbacks."""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

driver = Path(__file__).resolve().parents[1] / "package/kernel/rtl837x-dsa/src"
kernel = Path(sys.argv[1])
chip = (driver / "rtl8372n.c").read_text()
header = (driver / "rtl837x.h").read_text()
common = (driver / "rtl837x_common.c").read_text()
dsa = (kernel / "include/net/dsa.h").read_text()
port = (kernel / "net/dsa/port.c").read_text()
user = (kernel / "net/dsa/user.c").read_text()

if not re.search(
    r"^\s*\.port_fdb_dump\s*=\s*rtl8372n_port_fdb_dump,", chip, re.MULTILINE
):
    raise SystemExit("Missing RTL8372N .port_fdb_dump (-EOPNOTSUPP)")


def function(source, name):
    start = re.search(
        rf"^[\w *]+\s+{name}\([^;{{}}]*\)\n{{", source, re.MULTILINE
    ).start()
    return source[start : source.index("\n}", start) + 2] + "\n"


code = r"""
#include <assert.h>
#include <errno.h>
#include <linux/if_ether.h>
#include <linux/rtnetlink.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include "rtl8373_reg_definition.h"

typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;
#define BIT(n) (1u << (n))
#define GENMASK(h,l) ((UINT32_MAX >> (31-(h))) & (UINT32_MAX << (l)))
#define FIELD_PREP(m,v) (((u32)(v) << __builtin_ctz(m)) & (m))
#define FIELD_GET(m,v) (((v) & (u32)(m)) >> __builtin_ctz(m))
#define FIELD_MAX(m) FIELD_GET(m,m)
#define __aligned(n) __attribute__((aligned(n)))
#define dev_err_ratelimited(...) ((void)0)
#define READ_ONCE(v) (v)
static void put_unaligned_be16(u16 n, u8 *p) { p[0] = n >> 8; p[1] = n; }
static void put_unaligned_be32(u32 n, u8 *p)
{
    put_unaligned_be16(n >> 16, p);
    put_unaligned_be16(n, p + 2);
}
static bool is_valid_ether_addr(const u8 *p)
{
    return !(p[0] & 1) && memcmp(p, (u8[6]){0}, ETH_ALEN);
}
"""
code += header[
    header.index("enum _rtk_tb_op") : header.index("typedef enum switch_chip_e")
]
code += dsa[
    dsa.index("typedef int dsa_fdb_dump_cb_t") : dsa.index("struct dsa_switch_ops {")
]
code += (
    "\n".join(
        line
        for line in chip.replace("\\\n", "").splitlines()
        if line.startswith("#define RTL8372N_")
    )
    + "\n"
)
code += chip[chip.index("struct rtl8372n_vlan {") : chip.index("struct rtl8372n {")]
code += r"""
struct mutex { bool held; };
struct rtl8372n {
    struct mutex table_lock;
    u16 switched, mxl_faults;
    bool mxl_failed, mxl_filtering;
    struct rtl8372n_vlan vlan[RTL8372N_VLAN_MAX + 1];
};
enum dsa_tag_protocol { DSA_TAG_PROTO_RTL8_4, DSA_TAG_PROTO_MXL862_8021Q };
struct rtl837x_priv { struct rtl8372n *chip_data; int tag_proto; u32 *map; };
struct dsa_switch {
    struct rtl837x_priv *priv;
    struct dsa_switch_ops {
        int (*port_fdb_dump)(struct dsa_switch *, int, dsa_fdb_dump_cb_t *, void *);
    } *ops;
};
struct dsa_port { struct dsa_switch *ds; int index; };
static struct rtl8372n chip;
static u32 regs[0x6000];
static struct rtl837x_priv priv = {&chip, DSA_TAG_PROTO_MXL862_8021Q, regs};

static struct mutex *acquire(struct mutex *m)
{
    assert(m == &chip.table_lock && !m->held);
    m->held = true;
    return m;
}
static void release(struct mutex **m) { assert((*m)->held); (*m)->held = false; }
#define guard(type) lock_##type
#define lock_mutex(m) struct mutex *lock __attribute__((cleanup(release))) = acquire(m)

/* Script raw three-word replies, including malformed hits and wraps.
 * Check command bits independently of the driver's bitfield definitions.
 */
struct row { u32 addr, lo, mid, hi; };
static struct row rows[4096];
static int used, target, requests, steps, fault, busy;
static bool keyed, hit, writing;
static bool resched_due;
static int key_word;
static const u32 key[] = {0x33445566, 0x0211, 0x10019};
static u32 cursor;
static int io(void)
{
    assert(chip.table_lock.held && !resched_due);
    return ++steps == fault ? -EIO : 0;
}
static void cond_resched(void)
{
    assert(!chip.table_lock.held && resched_due);
    resched_due = false;
}
static int regmap_update_bits(u32 *map, u32 reg, u32 mask, u32 value)
{
    if (io()) return -EIO;
    assert(reg == RTL8373_ITA_L2_CTRL_ADDR);
    map[reg] = (map[reg] & ~mask) | (value & mask);
    return 0;
}
static int rtl837x_reg_write(struct rtl837x_priv *p, u32 reg, u32 cmd)
{
    if (io()) return -EIO;
    u32 *ctrl = &p->map[RTL8373_ITA_L2_CTRL_ADDR];
    if (keyed) {
        assert(!(*ctrl & 0x7fc000)); /* clear port, method and ENTRY_CLR */
        if (reg == RTL8373_ITA_CTRL0_ADDR) {
            assert(cmd == (writing ? 0x403 : 0x401) && key_word == 3);
            key_word = 0;
            *ctrl = hit ? 0x1000 : 0;
        } else {
            assert(key_word < 3 && reg == RTL8373_ITA_WRITE_DATA0_ADDR(key_word));
            assert(cmd == key[key_word++]);
        }
        return 0;
    }
    assert(reg == RTL8373_ITA_CTRL0_ADDR && (cmd & 0xffff) == 0x401);
    assert((*ctrl >> 19 & 15) == target && (*ctrl >> 14 & 31) == 7);
    assert(cursor <= 4095 && cmd >> 16 == cursor);
    *ctrl &= ~0x3fffu;
    assert(requests <= used);
    if (requests++ == used) return 0;
    const struct row *row = &rows[requests-1];
    /* TBL_TYPE (bit 13) is separate from both ACT_STS and the returned address. */
    *ctrl |= (requests & 1 ? 0x3000 : 0x1000) | row->addr;
    cursor = row->addr + 1;
    p->map[RTL8373_ITA_READ_DATA0_ADDR(0)] = row->lo;
    p->map[RTL8373_ITA_READ_DATA0_ADDR(1)] = row->mid;
    p->map[RTL8373_ITA_READ_DATA0_ADDR(2)] = row->hi;
    return 0;
}
static int rtl837x_reg_read(struct rtl837x_priv *p, u32 reg, u32 *value)
{
    if (io()) return -EIO;
    assert(reg == RTL8373_ITA_L2_CTRL_ADDR ||
           (reg >= RTL8373_ITA_READ_DATA0_ADDR(0) && reg <= RTL8373_ITA_READ_DATA0_ADDR(2)));
    *value = p->map[reg];
    /* Each completed three-word read allows a reschedule outside the lock. */
    resched_due = reg == RTL8373_ITA_READ_DATA0_ADDR(2);
    return 0;
}
#define regmap_read_poll_timeout(map,reg,val,done,delay,timeout) ({                     \
    bool flush = (reg) == RTL8373_L2_TBL_FLUSH_CMD_ADDR;                                \
    assert((flush || (reg) == RTL8373_ITA_CTRL0_ADDR) && (timeout) > 0);               \
    (val) = (busy == (flush ? 1 : 2 + requests)) ? UINT32_MAX : 0;                     \
    io() ? -EIO : (done) ? 0 : -ETIMEDOUT;                                            \
})
"""
code += function(common, "rtl837x_ita_wait")
for name in (
    "wait_flush",
    "lut_start",
    "lut_execute",
    "lut_access",
    "lut_next",
    "port_fdb_dump",
):
    code += function(chip, "rtl8372n_" + name)
code += function(port, "dsa_port_fdb_dump")
code += r"""
/* Keep the last record on each page. Reject an attribute after nlmsg_put
 * to exercise cancellation as well as the header-out-of-space path.
 */
static int records_per_page = 1;
struct net_device { int ifindex; struct dsa_port *dp; };
struct sk_buff {
    struct nlmsghdr nlh;
    struct ndmsg ndm;
    int count, fail_attr, cancelled;
    u32 portid;
    u16 vid;
    u8 mac[ETH_ALEN];
};
struct netlink_callback { struct sk_buff *skb; struct nlmsghdr *nlh; long args[3]; };
#define dsa_user_to_port(d) ((d)->dp)
#define NETLINK_CB(s) (*(s))
#define nlmsg_data(n) (&((struct sk_buff *)(n))->ndm)
static struct nlmsghdr *nlmsg_put(struct sk_buff *skb, u32 id, u32 seq, int type,
                                  int len, int flags)
{
    assert(!chip.table_lock.held && !resched_due && type == RTM_NEWNEIGH && flags == NLM_F_MULTI);
    return skb->count >= records_per_page ? NULL : &skb->nlh;
}
static int nla_put(struct sk_buff *skb, int attr, int len, const void *mac)
{
    assert(attr == NDA_LLADDR && len == ETH_ALEN);
    if (skb->fail_attr == attr) return -EMSGSIZE;
    memcpy(skb->mac, mac, len);
    return 0;
}
static int nla_put_u16(struct sk_buff *skb, int attr, u16 vid)
{
    assert(attr == NDA_VLAN && vid);
    if (skb->fail_attr == attr) return -EMSGSIZE;
    skb->vid = vid;
    return 0;
}
#define nlmsg_end(s,n) ((s)->count++)
#define nlmsg_cancel(s,n) ((s)->cancelled++)
"""
code += user[
    user.index("struct dsa_user_dump_ctx {") : user.index("static int dsa_user_ioctl(")
]
code += r"""
static struct dsa_switch_ops ops = { .port_fdb_dump = rtl8372n_port_fdb_dump };
static struct dsa_switch ds = { &priv, &ops };
static struct dsa_port dp = { &ds, 4 };
static struct net_device dev = { 17, &dp };
static int seen, stop;
static bool interleave;
static struct { u8 mac[ETH_ALEN]; u16 vid; bool fixed; } result[4096];

static int collect(const u8 *mac, u16 vid, bool fixed, void *data)
{
    assert(!chip.table_lock.held && !resched_due && data == &dp && seen < 4096);
    if (interleave) {
        /* Another FDB worker can use the shared window between dump hits. */
        guard(mutex)(&chip.table_lock);
        keyed = writing = hit = true;
        assert(!rtl8372n_lut_access(&priv, key, true));
        writing = false;
        assert(!rtl8372n_lut_access(&priv, key, false));
        hit = false;
        assert(rtl8372n_lut_access(&priv, key, false) == -ENOENT);
        writing = true;
        assert(rtl8372n_lut_access(&priv, key, true) == -ENOSPC);
        keyed = false;
    }
    memcpy(result[seen].mac, mac, ETH_ALEN);
    result[seen].vid = vid;
    result[seen++].fixed = fixed;
    return stop;
}
static void begin(void)
{
    assert(!chip.table_lock.held);
    seen = steps = requests = cursor = 0;
    target = dp.index;
    regs[RTL8373_ITA_L2_CTRL_ADDR] = 0x7fffff; /* includes a stale ENTRY_CLR */
}
static int dump(void)
{
    begin();
    int ret = dsa_port_fdb_dump(&dp, collect, &dp);
    assert(!chip.table_lock.held && !resched_due);
    return ret;
}
static void add(u32 index, u32 lo, u32 mid, u32 hi)
{
    assert(used < 4096);
    rows[used++] = (struct row){index, lo, mid, hi};
}

static void membership(void)
{
    assert(!dump() && !seen && requests == 1);
    add(0,  0xabcddcba, 0x02fe, 0x05);     /* dynamic */
    add(3,  0xabcddcbb, 0x02fe, 0x01);     /* expired */
    add(5,  0xabcddcbc, 0x02fe, 0x21);     /* AUTH only */
    add(9,  0xabcddcbd, 0x02fe, 0x10001);  /* static, age zero */
    add(11, 0xabcddcbe, 0x400002fe, 0x05); /* LAN4 */
    add(13, 0xabcddcbf, 0x02fe, 0x06);     /* SFP */
    add(14, 0xabcddcc0, 0xc00002fe, 0x04); /* CPU */
    add(15, 0xabcddcc1, 0x100002fe, 0x05); /* L3 */
    add(16, 0xabcddcc2, 0x03fe, 0x05);     /* multicast */
    add(17, 0, 0, 0x05);                    /* zero MAC */
    add(18, 0xabcddcc3, 0x000f02fe, 0x05); /* CPU FID */
    add(19, 0xabcddcc4, 0x000102fe, 0x05); /* other SVL FID */
    add(20, 0xabcddcc5, 0x200002fe, 0x05); /* IVL VID 0 */
    add(21, 0xabcddcc6, 0x2fff02fe, 0x05); /* IVL VID 4095 */
    add(77, 0xabcddcc7, 0x2c0402fe, 0x05); /* IVL VID 3076 */
    add(97, 0xabcddcc8, 0x2c0a02fe, 0x05); /* IVL VID 3082 */
    add(99, 0xabcddcc9, 0x2ffe02fe, 0x10019);
    assert(!dump() && seen == 3 && requests == used + 1);
    assert(!memcmp(result[0].mac, (u8[]){2,0xfe,0xab,0xcd,0xdc,0xba}, ETH_ALEN));
    assert(!result[0].fixed && !result[0].vid);
    assert(result[1].mac[5] == 0xbc && !result[1].fixed && !result[1].vid);
    assert(result[2].mac[5] == 0xbd && result[2].fixed && !result[2].vid);
    chip.switched &= ~BIT(4);
    assert(!dump() && !seen && !steps);
    chip.mxl_faults = BIT(4);
    chip.mxl_failed = true;
    assert(dump() == -EIO && !steps && !seen);
    chip.mxl_failed = false;
    chip.mxl_faults = 0;
    chip.switched |= BIT(4);
    dp.index = 8;
    assert(!dump() && seen == 1 && result[0].mac[5] == 0xbf);
    dp.index = 4;
    priv.tag_proto = DSA_TAG_PROTO_RTL8_4;
    assert(!dump() && seen == 6);
    assert(result[3].vid == 3076 && result[4].vid == 3082);
    assert(result[5].vid == 4094 && result[5].fixed);

    /* The same MAC may be static on a trunk and learned on an access VLAN.
     * Hide FID 0, service tags and stale hits after membership changes.
     */
    priv.tag_proto = DSA_TAG_PROTO_MXL862_8021Q;
    add(100, 0xabcddcc9, 0x206402fe, 0x05); /* IVL VID 100 */
    chip.vlan[4094].member = BIT(4) | BIT(8);
    chip.vlan[100].member = BIT(8);
    assert(!dump() && seen == 3 && !result[0].vid && !result[1].vid && !result[2].vid);
    chip.mxl_filtering = true;
    assert(!dump() && seen == 1 && result[0].vid == 4094 && result[0].fixed);
    chip.vlan[100].member |= BIT(4);
    chip.vlan[100].untag = BIT(4);
    assert(!dump() && seen == 2 && requests == used + 1);
    assert(result[0].vid == 4094 && result[0].fixed);
    assert(result[1].vid == 100 && !result[1].fixed);
    assert(!memcmp(result[0].mac, result[1].mac, ETH_ALEN));
    chip.vlan[4094].member &= ~BIT(4);
    assert(!dump() && seen == 1 && result[0].vid == 100);
    chip.mxl_filtering = false;
    assert(!dump() && seen == 3 && !result[0].vid && !result[1].vid && !result[2].vid);
    memset(chip.vlan, 0, sizeof(chip.vlan));
    priv.tag_proto = DSA_TAG_PROTO_RTL8_4;
    used = 0;
}

static void full_table_pages(int capacity)
{
    struct nlmsghdr nlh = {0};
    struct sk_buff skb;
    struct netlink_callback cb = { .nlh = &nlh, .skb = &skb };
    int total = 0, pages = 0, searches = 0;
    records_per_page = capacity;
    while (total < used) {
        int index = 0;
        begin();
        skb = (struct sk_buff){0};
        int ret = dsa_user_fdb_dump(&skb, &cb, &dev, NULL, &index);
        assert(skb.count == (used-total < capacity ? used-total : capacity));
        total += skb.count;
        assert(index == total && ret == (total == used ? 0 : -EMSGSIZE));
        assert((skb.mac[4] << 8 | skb.mac[5]) == total-1);
        /* DSA revisits the prefix and probes one record beyond a full page. */
        assert(requests == total + (total < used));
        cb.args[2] = index;
        searches += requests;
        pages++;
    }
    printf("PASS: %d records, capacity %d, %d pages, %d LUT searches\n",
           total, capacity, pages, searches);
    records_per_page = 1;
}

static void boundaries(void)
{
    dp.index = 7;
    add(1234, 1, 0xc0000242, 5);
    add(1234, 2, 0xc0000242, 5);
    assert(!dump() && seen == 1 && requests == 2);
    rows[1].addr = 0;
    assert(!dump() && seen == 1 && requests == 2);
    rows[1].addr = 4095;
    interleave = true;
    assert(!dump() && seen == 2 && requests == 2);
    interleave = false;
    used = 0;
    for (int i = 0; i < 4096; i++) add(i, i, 0xc0000242, 5);
    assert(!dump() && seen == 4096 && requests == 4096);
    assert(result[0].mac[5] == 0 && result[4095].mac[4] == 15 && result[4095].mac[5] == 255);
    full_table_pages(127);
    full_table_pages(512);
    dp.index = 4;
    used = 0;
}

static void errors(void)
{
    add(5, 1, 0x0211, 5);
    add(6, 2, 0x0211, 5);
    stop = -ECANCELED;
    assert(dump() == stop && seen == 1 && requests == 1);
    stop = 0;
    assert(!dump() && seen == 2);
    int length = steps;
    for (fault = 1; fault <= length; fault++)
        assert(dump() == -EIO && steps == fault);
    fault = 0;
    /* Flush, pre-command busy and command completion busy. */
    for (busy = 1; busy <= 3; busy++)
        assert(dump() == -ETIMEDOUT && !seen);
    busy = 0;
    assert(!dump() && seen == 2);
    printf("PASS: %d injected MDIO errors, busy timeouts and callback cancellation\n", length);
    used = 0;
}

static void pagination(void)
{
    struct nlmsghdr nlh = {0};
    struct sk_buff skb;
    struct netlink_callback cb = { .nlh = &nlh, .skb = &skb };
    int index;
    priv.tag_proto = DSA_TAG_PROTO_RTL8_4;
    add(0, 1, 0x0211, 5);
    add(7, 2, 0x000f0211, 5); /* hidden, no page index */
    add(8, 3, 0x20640211, 0x10001);
    add(9, 4, 0x0211, 5);
    int failures[] = { NDA_LLADDR, 0, NDA_VLAN, 0, 0 };
    for (int page = 0; page < 5; page++) {
        begin();
        skb = (struct sk_buff){ .fail_attr = failures[page] };
        index = 2; /* bridge master entries already counted for this port */
        int ret = dsa_user_fdb_dump(&skb, &cb, &dev, NULL, &index);
        assert(!chip.table_lock.held && !resched_due && ret == (page == 4 ? 0 : -EMSGSIZE));
        if (failures[page]) {
            assert(skb.cancelled == 1 && !skb.count);
            assert(index == (page ? 3 : 2));
        } else {
            assert(skb.count == 1 && !skb.cancelled);
            assert(skb.ndm.ndm_ifindex == dev.ifindex && skb.ndm.ndm_flags == NTF_SELF);
            assert(skb.ndm.ndm_state == (page == 3 ? NUD_NOARP : NUD_REACHABLE));
            assert(skb.vid == (page == 3 ? 100 : 0));
            assert(skb.mac[5] == page && index == (page == 1 ? 3 : page + 1));
        }
        cb.args[2] = index;
    }

    /* RTNL can drop between pages. Fail a resumed MXL dump without
     * reading an uncertain table or exposing stale entries on a peer.
     */
    priv.tag_proto = DSA_TAG_PROTO_MXL862_8021Q;
    cb.args[2] = index = 0;
    begin();
    skb = (struct sk_buff){0};
    assert(dsa_user_fdb_dump(&skb, &cb, &dev, NULL, &index) == -EMSGSIZE);
    assert(index == 1 && skb.count == 1 && skb.mac[5] == 1);
    cb.args[2] = index;
    chip.switched = 0;
    chip.mxl_faults = BIT(4);
    begin();
    index = 0;
    skb = (struct sk_buff){0};
    assert(dsa_user_fdb_dump(&skb, &cb, &dev, NULL, &index) == -EIO);
    assert(!index && !skb.count && !steps && !chip.table_lock.held);
    dp.index = 5;
    assert(!dump() && !steps && !seen);
    dp.index = 4;
    chip.mxl_faults = 0;
    chip.switched = GENMASK(8,4);
    used = 0;
    add(4095, 5, 0x0211, 5);
    cb.args[2] = 0;
    begin();
    assert(!dsa_user_fdb_dump(&skb, &cb, &dev, NULL, &index));
    assert(index == 1 && skb.count == 1 && skb.mac[5] == 5 && !skb.vid);
    puts("PASS: MXL failure between pages, CPU-only peer and fresh dump after reprobe");
}

int main(void)
{
    chip.switched = GENMASK(8,4);
    membership();
    boundaries();
    errors();
    pagination();
    puts("PASS: RTL8372N FDB port and domain filters, 4096 return addresses, wrap and DSA pagination");
}
"""

with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "rtl837x_fdb"
    subprocess.run(
        [
            "cc",
            "-std=gnu11",
            "-Wall",
            "-Werror",
            "-O2",
            "-I",
            driver,
            "-fsanitize=undefined",
            "-fno-sanitize-recover=all",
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
    subprocess.run([exe], check=True, timeout=10)
