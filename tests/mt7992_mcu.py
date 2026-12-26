#!/usr/bin/env python3
"""Verify MT7992 EEPROM paging and calibration ACKs through the real driver routines."""

import subprocess
import tempfile
from pathlib import Path

drivers = Path(__file__).resolve().parents[1] / 'package/mtk/drivers'
src = drivers / 'mt_wifi7/src/mt_wifi'
hw = drivers / 'mt_hwifi/src/wlan_hwifi/mcu'


def part(file, begin, end):
    text = file.read_text()
    start = text.index(begin)
    return text[start:text.index(end, start)] + '\n'


code = r"""
#include <assert.h>
#include <stdbool.h>
#include <endian.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t UINT8, UCHAR, u8;
typedef uint16_t UINT16, u16, __le16;
typedef uint32_t UINT32, u32;
typedef int32_t INT32, INT, NDIS_STATUS;
typedef void VOID;
#define GNU_PACKED __attribute__((packed))
#define WIFI_UNIFIED_COMMAND
#define TRUE true
#define FALSE false
#define fallthrough __attribute__((fallthrough))
#define DIV_ROUND_UP(n, d) (((n) + (d) - 1) / (d))
#define le2cpu16 le16toh
#define le2cpu32 le32toh
#define le16_to_cpu le16toh
#define cpu2le16 htole16
#define MTWF_DBG(...) ((void)0)
#define mtk_dbg(...) ((void)0)
#define UniCmdResultToRsp NULL
#define BIT(n) (1u << (n))
enum { NDIS_STATUS_SUCCESS, NDIS_STATUS_FAILURE, NDIS_STATUS_INVALID_DATA, NDIS_STATUS_RESOURCES };
enum { HOST2N9, EEPROM_EFUSE, EEPROM_FLASH, MCU_ACT_SET };
struct cmd_msg;
typedef void (*MSG_RSP_HANDLER)(struct cmd_msg *, char *, UINT16);
typedef void (*MSG_TO_HANDLER)(struct cmd_msg *);
"""
chip = src / 'chip/mt7992/mt7992.c'
cmd = src / 'include/mcu/mt_cmd.h'
uni = src / 'include/hw_ctrl/cmm_fw_uni_cmd.h'
code += part(cmd, 'enum CONTROL_FLAG_INIT_COMBINATION {', '/* CMD MSG initlize related Marco */')
code += part(cmd, 'typedef struct _CTRL_PARAM {', '/**')
code += part(cmd, 'struct _EXT_CMD_EFUSE_BUFFER_MODE_V2_T {', 'typedef struct _EXT_CMD_HWCFG_READ_T')
code += part(cmd, 'union _EXT_CMD_EFUSE_BUFFER_MODE_T {', 'typedef struct GNU_PACKED _EXT_CMD_EVENT_DUMP_MEM_T')
code += part(cmd, '#define BITS(m, n)', '/* Station role */')
code += part(cmd, '#define BUFFER_BIN_TOTAL_PAGE_MASK', '#ifdef AIR_MONITOR')
code += part(cmd, 'enum {\n\tEEPROM_MODE_EFUSE', 'struct EEPROM_ACCESS_DATA_T')
code += part(src / 'include/eeprom.h', 'typedef enum _TYPE_CONTENT_FORMAT {', 'typedef enum _ENUM_EFUSE_INFO_GETSET')
code += part(src / 'include/chip/mt7992.h', '#define MT7992_EEPROM_SIZE ', '#define MT7992_EEPROM_7200')
code += (src / 'include/hw_ctrl/eeprom/mt7992_e2p_iPAiLNA.h').read_text()
code += part(src / 'include/hw_ctrl/cmm_fw_uni_event.h', 'struct GNU_PACKED UNI_EVENT_CMD_RESULT_T {', 'typedef enum')
code += part(uni, 'struct GNU_PACKED UNI_CMD_EFUSE_CONTROL {', 'struct GNU_PACKED UNI_CMD_EFUSE_FREE_BLOCK {')
code += 'enum {\n'
for name in ('EFUSE_CONTROL', 'HANDLE_PRECAL_RESULT', 'BF', 'TESTMODE_CTRL', 'EEPROM_CONTROL'):
    code += part(uni, f'UNI_CMD_ID_{name} ', '\n')
code += '};\n'
code += part(src / 'include/os/hwifi_mac.h', '#define MCU_CMD_EEPROM_TIMEOUT', 'struct wifi_dev;')
code += part(src / 'hw_ctrl/hwifi_main.c', 'static int hwifi_mcu_timeout(', '#endif /* WIFI_UNIFIED_COMMAND */')
for name in ('enum mtk_mcu_type', 'enum mtk_mcu_state', 'struct mtk_mcu_rx_data'):
    code += part(hw / 'mcu.h', name + ' {', '};') + '};\n'
for name in ('struct mcu_rxd', 'enum mcu_uni_event_opt', 'enum mcu_event_id', 'enum mcu_ext_event_id'):
    code += part(hw / 'mcu_wm.h', name + ' {', '};') + '};\n'
code += part(hw / 'mcu.h', 'struct uni_event_cmd_result {', ' * struct mtk_mcu_entry -').rsplit('/**', 1)[0]
code += '#define MAC_SIZE (' + part(hw.parent / 'chips/mt7992/mt7992.c', '.mac_rxd_grp_0_sz = ', ',').split('=')[1].strip() + ')\n'
code += r"""
struct cmd_msg { CMD_ATTRIBUTE attr; int seq; char *data; };
struct sk_buff { u8 *data, *linear; u32 len; bool no_mem, freed; };
struct mtk_hw_dev;
struct mtk_mcu_entry;
struct mock_ops {
    int (*rx)(struct mtk_hw_dev *, struct mtk_mcu_entry *, struct mtk_mcu_rx_data *);
    int (*rx_prepare)(struct mtk_hw_dev *, struct mtk_mcu_entry *, struct sk_buff *, struct mtk_mcu_resp *);
};
struct mtk_mcu_entry {
    struct mock_ops *ops;
    u32 state, rx_ignore_sz, mcu_rxd_sz;
    struct sk_buff *res_q;
    int wait;
};
struct mtk_mcu_ctrl { struct mtk_mcu_entry entries[MCU_MAX]; };
struct mtk_hw_dev { struct mtk_mcu_ctrl mcu_ctrl; };
static int skb_linearize(struct sk_buff *skb) {
    if (skb->no_mem) return -ENOMEM;
    if (skb->linear) skb->data = skb->linear;
    skb->linear = NULL;
    return 0;
}
static void skb_pull(struct sk_buff *skb, u32 len) {
    assert(!skb->linear && !skb->freed && skb->len >= len);
    skb->data += len;
    skb->len -= len;
}
static void dev_kfree_skb(struct sk_buff *skb) {
    assert(!skb->freed);
    skb->freed = true;
}
static void skb_queue_tail(struct sk_buff **queue, struct sk_buff *skb) {
    assert(!*queue && !skb->freed && !skb->linear);
    *queue = skb;
}
#define wake_up(wait) (++*(wait))
static int unsolicited;
#define mtk_interface_rx_event(dev, skb) (++unsolicited)
"""
code += part(hw / 'mcu.h', 'static inline struct mtk_mcu_entry *\nmcu_get_entry_by_type(', '/**')
code += part(hw / 'mcu_wm.c', 'static int\nmcu_wm_rx_unsolicited_event(', 'static int\nmcu_wm_fwdl_patch(')
for cpu in ('wm', 'wa'):
    code += part(hw / f'mcu_{cpu}.c', f'static int\nmcu_{cpu}_rx(', f'static int\nmcu_{cpu}_init(')
code += part(hw / 'mcu.c', 'static void\n_mcu_rx_event(', 'static int\nmcu_get_mcu_path(')
code += part(hw / 'mcu.c', 'static int\nmcu_write_back_resp(', 'static int\nmcu_wait_response(')
code += r"""
enum { jiffies = 123, HZ = 250 };
static unsigned long deadline;
static struct sk_buff *mcu_get_response(struct mtk_hw_dev *dev, struct mtk_mcu_entry *entry,
                                        unsigned long expires) {
    deadline = expires;
    return NULL;
}
"""
code += part(hw / 'mcu.c', 'static int\nmcu_wait_response(', 'static struct sk_buff *\n_mcu_msg_alloc(')
code += r"""
typedef struct { UINT16 EFUSE_BUFFER_CONTENT_SIZE, EEPROM_DEFAULT_BIN_SIZE; } RTMP_CHIP_CAP;
struct physical_device { UINT8 *EEPROMImage; };
typedef struct _RTMP_ADAPTER { struct physical_device *physical_dev; } RTMP_ADAPTER;
struct _RTMP_CHIP_OP {
    int (*ee_gen_cmd)(RTMP_ADAPTER *, void *, UINT8, UINT8);
    void (*bufferModeCmdFill)(RTMP_ADAPTER *, union _EXT_CMD_EFUSE_BUFFER_MODE_T *, uint16_t);
};
static RTMP_CHIP_CAP device_cap;
static struct _RTMP_CHIP_OP mock_chip;
#define hc_get_chip_cap(dev) (&device_cap)
#define hc_get_chip_ops(dev) (&mock_chip)
#define os_alloc_mem(ad, ptr, n) (*(ptr) = malloc(n))
#define os_free_mem free
#define os_zero_mem(dest, len) memset(dest, 0, len)
#define os_move_mem memcpy
#define AndesAllocUniCmdMsg(ad, n) calloc(1, sizeof(struct cmd_msg))
#define AndesInitCmdMsg(m, a) ((m)->attr = (a))
#define AndesGetCmdMsgSeq(ad) 1
#define AndesAppendCmdMsg(m, buf, len) ((m)->data = (buf))
"""
code += part(chip, 'static inline VOID bufferModeDataFill(', '/* both offsets are WRITEABLE range')
code += part(src / 'hw_ctrl/eeprom.c', 'static NDIS_STATUS rtmp_ee_fr_host(', '#ifdef RTMP_EFUSE_SUPPORT')
code += 'static void init_cap(RTMP_CHIP_CAP *chip_cap) {\n'
code += part(chip, 'chip_cap->EEPROM_DEFAULT_BIN = mt7992_get_default_bin_image', 'chip_cap->efuse_free_block_ver').split('\n', 1)[1]
code += r"""
}
enum mode { OK, REJECT, WRONG_CID, EMPTY, SHORT, MISSING, TIMEOUT, PADDED, TOO_LONG, WRONG_SEQ, SPLIT, NO_MEM };
static enum mode fault;
static int packets, fault_at;
static struct mock_ops wm = { mcu_wm_rx, mcu_wm_rx_prepare }, wa = { mcu_wa_rx, mcu_wa_rx_prepare };
static struct mtk_hw_dev radio(void) {
    return (struct mtk_hw_dev){ .mcu_ctrl.entries = {
        [MCU_WM] = { &wm, MCU_STATE_INIT, MAC_SIZE, sizeof(struct mcu_rxd) },
        [MCU_WA] = { &wa, MCU_STATE_START, MAC_SIZE, sizeof(struct mcu_rxd) },
    }};
}
struct frame {
    u8 mac[MAC_SIZE];
    struct mcu_rxd rxd;
    struct uni_event_cmd_result payload[257];
};
enum { HEAD = MAC_SIZE + sizeof(struct mcu_rxd) };
static void check_rx(void) {
    struct mtk_hw_dev dev = radio();
    struct mtk_mcu_entry *entry = &dev.mcu_ctrl.entries[MCU_WM];
    struct frame f = { .rxd = { .seq=1, .eid=MCU_EVENT_MT_PATCH_SEM, .ext_eid=2 }};
    for (u32 len = 0; len < HEAD; len++) {
        struct sk_buff skb = { .data=(u8 *)&f, .len=len };
        assert(mtk_mcu_rx_event(&dev, &skb, MCU_WM) == -EMSGSIZE && skb.freed);
    }
    for (u32 type = MCU_WO; type <= MCU_MAX; type++) {
        struct sk_buff skb = { .data=(u8 *)&f, .len=HEAD };
        assert(mtk_mcu_rx_event(&dev, &skb, type) == -EINVAL && skb.freed);
    }
    assert(!entry->res_q && !entry->wait && !unsolicited);
    struct sk_buff patch = { .data=(u8 *)&f, .len=HEAD };
    assert(!mtk_mcu_rx_event(&dev, &patch, MCU_WM));
    assert(entry->res_q == &patch && entry->wait == 1 && !patch.freed);
    u8 status = 0;
    struct mtk_mcu_resp resp = { .rx_data=&status, .rx_len=1 };
    struct mtk_mcu_txblk tx = { .seq=1, .resp=&resp };
    assert(!mcu_parse_response(&dev, entry, &tx, &patch) && status == 2);
    dev_kfree_skb(&patch);
    f.rxd.option = MCU_UNI_CMD_OPT_BIT_1_UNI_EVENT | MCU_UNI_CMD_OPT_BIT_2_UNSOLICITED_EVENT;
    struct sk_buff event = { .linear=(u8 *)&f, .len=HEAD };
    assert(!mtk_mcu_rx_event(&dev, &event, MCU_WA));
    assert(unsolicited == 1 && event.freed && !dev.mcu_ctrl.entries[MCU_WA].res_q);
}
static int chip_cmd_tx(RTMP_ADAPTER *ad, struct cmd_msg *msg) {
    enum mode mode = ++packets == fault_at ? fault : OK;
    UINT8 cid = msg->attr.type;
    int timeout = hwifi_mcu_timeout(&msg->attr);
    assert(msg->attr.ctrl.flags == 0x6f && msg->attr.ctrl.expect_size == 8);
    if (cid == 0x2d) {
        assert(msg->attr.ctrl.wait_ms_time == 60000 && timeout == 60);
        struct UNI_CMD_EFUSE_BUFFER_MODE *page = (void *)(msg->data + sizeof(struct UNI_CMD_EFUSE_CONTROL));
        assert(page->ucContentFormat >> 5 == 7);
        assert(((page->ucContentFormat >> 2) & 7) == packets - 1);
        int valid = packets == 8 ? 512 : 1024;
        assert(le16toh(page->u2Count) == valid);
        assert(!memcmp(page->BinContent, ad->physical_dev->EEPROMImage + (packets - 1) * 1024, valid));
        for (int i = valid; i < 1024; ++i) assert(!page->BinContent[i]);
    } else {
        assert(cid == 0x47 && msg->attr.ctrl.wait_ms_time == 0 && timeout == 3);
    }
    struct mtk_hw_dev dev = radio();
    struct mtk_mcu_entry *entry = &dev.mcu_ctrl.entries[MCU_WM];
    UINT8 response[2048];
    struct mtk_mcu_resp resp = { .rx_data = response, .rx_len = sizeof(response) };
    struct mtk_mcu_txblk tx = { .seq=1, .cmd=cid, .action=MCU_ACT_SET, .uni_cmd=true, .ack=true, .resp=&resp };
    if (mode == TIMEOUT) {
        tx.timeout = timeout;
        int ret = mcu_wait_response(&dev, entry, &tx);
        assert(deadline == jiffies + (cid == 0x2d ? 60 : 3) * HZ);
        free(msg);
        return ret;
    }
    struct frame f = {
        .rxd = { .seq=mode == WRONG_SEQ ? 2 : 1, .option=MCU_UNI_CMD_OPT_BIT_1_UNI_EVENT },
        .payload = {{ .cid=htole16(mode == WRONG_CID ? 0x147 : cid),
                      .status=htole32(mode == REJECT ? 0x10000 : 0) }}
    };
    struct sk_buff skb = { .data=(u8 *)&f, .len=HEAD + (mode == EMPTY ? 0 : mode == SHORT ? 7 :
        mode == PADDED ? 2048 : mode == TOO_LONG ? 2049 : 8) };
    u8 first[HEAD + 1];
    if (mode == SPLIT || mode == NO_MEM) {
        memcpy(first, &f, sizeof(first));
        skb.linear = skb.data;
        skb.data = first;
        skb.no_mem = mode == NO_MEM;
    }
    int ret = mtk_mcu_rx_event(&dev, &skb, MCU_WM);
    if (!ret) {
        assert(entry->wait == 1 && entry->res_q == &skb && !skb.freed);
        ret = mcu_parse_response(&dev, entry, &tx, &skb);
        dev_kfree_skb(&skb);
    } else {
        assert(mode == NO_MEM && skb.freed && !entry->res_q && !entry->wait);
    }
    if (!ret && mode != MISSING) msg->attr.rsp.handler(msg, resp.rx_data, resp.rx_len);
    free(msg);
    return ret;
}
"""
code += part(src / 'chip/mcu/cmm_fw_uni_cmd.c', 'static VOID UniCmdSetStatusRsp(', 'INT32 UniCmdEfusBufferModeGet(')
code += r"""
int main(void) {
    CMD_ATTRIBUTE attr = { .type=UNI_CMD_ID_EFUSE_CONTROL, .ctrl.flags=INIT_LEN_VAR_UNI_CMD_QUERY_AND_WAIT_RETRY_RSP };
    assert(hwifi_mcu_timeout(&attr) == 20);
    attr.ctrl.wait_ms_time = 20001;
    assert(hwifi_mcu_timeout(&attr) == 21);
    attr.type = UNI_CMD_ID_EEPROM_CONTROL;
    assert(hwifi_mcu_timeout(&attr) == 30);
    check_rx();
    init_cap(&device_cap);
    mock_chip.ee_gen_cmd = rtmp_ee_fr_host;
    mock_chip.bufferModeCmdFill = bufferModeCmdFill;
    UINT8 data[sizeof(MT7992_E2PImage_iPAiLNA)];
    for (int i = 0; i < sizeof(data); ++i) data[i] = 1 + (i / 1024);
    struct physical_device dev = {data};
    RTMP_ADAPTER ad = {&dev};
    assert(device_cap.EFUSE_BUFFER_CONTENT_SIZE == 0x1e00);
    assert(device_cap.EEPROM_DEFAULT_BIN_SIZE == sizeof(data));
    for (fault = OK; fault <= NO_MEM; fault++) {
        bool success = fault == OK || fault == PADDED || fault == SPLIT;
        packets = 0;
        fault_at = 1;
        int ret = UniCmdSendCalData(&ad, UNI_CMD_ID_HANDLE_PRECAL_RESULT, 0, data, sizeof(data));
        assert((ret == 0) == success);
        if (fault == TIMEOUT) assert(ret == -ETIMEDOUT);
        if (fault == TOO_LONG) assert(ret == -EMSGSIZE);
        if (fault == NO_MEM) assert(ret == -ENOMEM);
        if (fault == WRONG_CID || fault == WRONG_SEQ) assert(ret == -EAGAIN);
        packets = 0;
        fault_at = 2;
        ret = UniCmdEfuseBufferModeSet(&ad, EEPROM_FLASH);
        assert((ret == 0) == success && packets == (success ? 8 : 2));
        if (fault == TIMEOUT) assert(ret == -ETIMEDOUT);
    }
    packets = 0;
    device_cap.EFUSE_BUFFER_CONTENT_SIZE = 9 * EEPROM_BUFFER_MODE_DATA_LIMIT;
    assert(UniCmdEfuseBufferModeSet(&ad, EEPROM_FLASH) && !packets);
    puts("MT7992 RX ownership, split replies, calibration ACKs and EEPROM paging passed.");
}
"""
with tempfile.TemporaryDirectory() as tmp:
    binary = Path(tmp) / 'mt7992_mcu'
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Werror', '-x', 'c', '-', '-o', binary],
                   input=code, text=True, check=True)
    subprocess.run([binary], check=True)
