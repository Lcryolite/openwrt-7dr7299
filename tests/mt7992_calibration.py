#!/usr/bin/env python3
"""Run the MT7992 Factory, group, per-channel DPD and FTM paths on synthetic images."""

import re
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
src = root / 'package/mtk/drivers/mt_wifi7/src/mt_wifi'
flash = (src / 'hw_ctrl/ee_flash.c').read_text()
eeprom = (src / 'hw_ctrl/eeprom.c').read_text()
ftm = (src / 'os/linux/cfg80211/cfg80211_vndr_ftm.c').read_text()
chip = (src / 'chip/mt7992/mt7992.c').read_text()
header = (src / 'include/chip/mt7992.h').read_text()
bias = (src / 'include/feature/ftm/ftm_cmm.h').read_text()
info = (src / 'include/hw_ctrl/cmm_chip.h').read_text()
seed = (root / 'configs/tl-7dr7299-v1.25.12.config').read_text()
size = re.search(r'^CONFIG_first_card_EEPROM_size="(0x[0-9a-f]+)"$', seed, re.M)[1]


def between(text, start, stop):
    i = text.index(start)
    return text[i:text.index(stop, i)] + '\n'


def function(text, name):
    return between(text, name + '(', '\n}') + '}\n'


code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define IN
#define TRUE true
#define FALSE false
#define MT7992
#define RTMP_FLASH_SUPPORT
#define PRE_CAL_MT7992_SUPPORT
#define MT_MAC
#define MTWF_DBG(...) ((void)0)
#define MTWF_PRINT(...) ((void)0)
#define BIT(n) (1U << (n))
typedef uint8_t UINT8, UINT_8, UCHAR, *PUCHAR;
typedef uint16_t UINT16, USHORT;
typedef uint32_t UINT32, UINT_32;
typedef uint64_t UINT64;
typedef int INT, INT32, NDIS_STATUS;
typedef bool BOOLEAN;
typedef void VOID;
enum { NDIS_STATUS_SUCCESS, NDIS_STATUS_FAILURE, NDIS_STATUS_INVALID_DATA, NDIS_STATUS_RESOURCES };
enum { BAND_SELECT_2G, BAND_SELECT_5G, BAND_SELECT_5GLOW, BAND_SELECT_5GHIGH,
       BAND_SELECT_6G, BAND_SELECT_6GLOW, BAND_SELECT_6GHIGH };
enum { BW_20, BW_40, BW_80, BW_160 };
enum { TX_DPD_FLATNESS_CAL, TX_DPD_FLATNESS_CAL_A5, TX_DPD_FLATNESS_CAL_A6,
       TX_DPD_FLATNESS_CAL_A5_MEM, TX_DPD_FLATNESS_CAL_A6_MEM };
enum { E2P_FLASH_MODE = 2, E2P_BIN_MODE = 4, E2P_SRC_FROM_FLASH = 2 };
typedef struct { int CentralChannel, Bw, Channel_Band, bScan, BandIdx; } MT_SWITCH_CHANNEL_CFG;
typedef struct { int e2pCurMode, e2pSource; } EEPROM_CONTROL;
"""
code += f'#define IMAGE_SIZE {size}\n'
code += between(bias, '#if defined(MT7990)\n#define FTM_BIAS_OFFSET', '#endif /* __FTM_CMM_H__')
code += between(header, '#define MT7992_EEPROM_SIZE ', '#define MT7992_EEPROM_7200_7975_7979_FILE_PATH')
code += between(header, '#define TSSI_CAL_2G_EEPROM_OFST', '/* RF LOCKDOWN */')
code += between(header, 'enum {\n    GBAND', 'extern UINT16 MT7992_PER_CH_A5_BW20_BW80_BW160_FREQ')
code += between(info, 'struct _prek_ee_info {', 'struct rro_rss_map')
code += between(chip, 'UINT16 MT7992_PER_CH_A5_BW20_FREQ[]', '#endif /* PRE_CAL_MT7992_SUPPORT */')
code += r"""
typedef struct _RTMP_ADAPTER RTMP_ADAPTER, *PRTMP_ADAPTER;
typedef struct _RTMP_CHIP_OP {
    int (*eeinit)(PRTMP_ADAPTER);
    void (*prek_preinit)(PRTMP_ADAPTER);
    bool (*eeread)(PRTMP_ADAPTER, UINT32, UINT16 *);
    bool (*eeread_range)(PRTMP_ADAPTER, UINT32, UINT32, PUCHAR);
} RTMP_CHIP_OP;
typedef struct _RTMP_CHIP_CAP {
    struct _prek_ee_info prek_ee_info;
    int ee_inited, channelbw, uni_cmd_support;
    UINT32 EFUSE_BUFFER_CONTENT_SIZE;
} RTMP_CHIP_CAP;
struct physical_device {
    RTMP_CHIP_OP *chip_op;
    EEPROM_CONTROL ctrl;
    struct _RTMP_CHIP_CAP cap;
    int E2pAccessMode;
    PUCHAR EEPROMImage, PreCalImageInfo, PreCalImage, TxDPDImage, TssiCal2G, TssiCal5G, TxDnlCal, RXGainCal;
};
struct _RTMP_ADAPTER {
    struct physical_device *physical_dev, *hdev_ctrl;
    int ChipID, bRandomMac, BandSel;
    struct { int Channel; } LatchRfRegs;
    struct loc_bias_table ftm_bias_tbl;
};

static UINT8 image[IMAGE_SIZE], factory[IMAGE_SIZE];
static UINT32 image_size = IMAGE_SIZE, group_bytes, first, chunks;
static int read_failure, group_failure, dpd_failure, fw_failure, uploads;
#define PD_GET_E2P_CTRL_PTR(dev) (&(dev)->ctrl)
#define PD_GET_CHIP_CAP_PTR(dev) (&(dev)->cap)
#define PD_GET_E2P_ACCESS_MODE(dev) ((dev)->E2pAccessMode)
#define hc_get_chip_cap(dev) (&(dev)->cap)
#define hc_get_chip_ops(dev) ((dev)->chip_op)
#define IS_MT7992(ad) ((ad)->ChipID == 0x7992)
#define IS_EE_INIT(ad) ((ad)->physical_dev->cap.ee_inited)
#define get_dev_eeprom_size(dev) (image_size)
#define os_alloc_vmem(...) 1
#define RtmpFlashRead(dev, buf, off, len) (memcpy(buf, factory, len), read_failure)
#define RT28xx_EEPROM_READ16(ad, off, value) rtmp_ee_flash_read(ad, off, &(value))
#define MtCmdEfusBufferModeSet(ad, type) (uploads++, fw_failure)
#define ChannelFreqToGroup(freq) ((freq) / 1000)
static bool memchr_inv(const void *buf, int c, size_t len) {
    const UINT8 *p = buf;
    while (len--) if (*p++ != c) return true;
    return false;
}
static int MtCmdSetGroupPreCal_7992(PRTMP_ADAPTER ad, UINT16 idx, UINT32 len) {
    assert(idx * PRE_CAL_SET_MAX_LENGTH == group_bytes && len <= PRE_CAL_SET_MAX_LENGTH);
    group_bytes += len;
    return group_failure;
}
static int MtCmdSetDpdFlatnessCal_7992(PRTMP_ADAPTER ad, UINT16 idx, UINT32 len, UINT32 offset, UINT32 id) {
    if (!chunks) first = idx * PRE_CAL_SET_MAX_LENGTH + offset;
    assert(idx * len + offset == first + chunks * PRE_CAL_SET_MAX_LENGTH);
    assert(len == PRE_CAL_SET_MAX_LENGTH);
    chunks++;
    return dpd_failure;
}
"""
code += function(eeprom, 'BOOLEAN rtmp_ee_image_read_with_range')
code += function(flash, 'BOOLEAN rtmp_ee_flash_read')
code += function(flash, 'BOOLEAN rtmp_ee_flash_read_with_range')
code += function(flash, 'NDIS_STATUS rtmp_nv_init')
code += function(eeprom, 'INT rtmp_read_eeprom_for_cal')
code += function(ftm, 'VOID FtmInitBiasTable')
code += function(chip, 'static void mt7992_dpd_layout')
code += function(chip, 'void mt7992_prek_preinit')
code += function(chip, 'static INT32 mt7992_apply_dpd_flatness_data')
code += r"""
#define WIFI_UNIFIED_COMMAND
#define RecordTimeNode(...) ((void)0)
static struct Channel_Ops_Time { int unused; } timing;
#define hc_get_channel_op_time(ctrl) (&timing)
static int channel_ret, path_ret, channels, paths, edcca;
#define UniCmdChannelSwitch(ad, cfg) (assert((ad)->hdev_ctrl->cap.uni_cmd_support), channels++, channel_ret)
#define UniCmdSetTxRxPath(ad, cfg) (assert((ad)->hdev_ctrl->cap.uni_cmd_support), paths++, path_ret)
#define MtCmdChannelSwitch(ad, cfg) (assert(!(ad)->hdev_ctrl->cap.uni_cmd_support), channels++, channel_ret)
#define MtCmdSetTxRxPath(ad, cfg) (assert(!(ad)->hdev_ctrl->cap.uni_cmd_support), paths++, path_ret)
#define EDCCAInit(ad, band) edcca++
"""
code += function(chip, 'static INT32 switch_channel')
code += 'static void init_cap(struct _RTMP_CHIP_CAP *chip_cap) {\n'
code += between(chip, 'chip_cap->EFUSE_BUFFER_CONTENT_SIZE = ', 'chip_cap->efuse_free_block_ver')
code += between(chip, 'chip_cap->prek_ee_info.info_size = 0x10;', '#endif')
code += r"""
}
int main(void) {
    RTMP_CHIP_OP ops = {rtmp_nv_init, mt7992_prek_preinit, rtmp_ee_flash_read, rtmp_ee_flash_read_with_range};
    struct physical_device dev = {.EEPROMImage=image, .chip_op=&ops, .E2pAccessMode=E2P_FLASH_MODE};
    RTMP_ADAPTER ad = {.physical_dev=&dev, .hdev_ctrl=&dev, .ChipID=0x7992};
    struct _prek_ee_info *info = &dev.cap.prek_ee_info;
    init_cap(&dev.cap);
    assert(dev.cap.EFUSE_BUFFER_CONTENT_SIZE == CAL_PRE_CAL_SIZE_OFFSET);
    factory[0] = 0x92; factory[1] = 0x79;
    factory[PRECAL_INDICATION_BYTE] = 0x19;
    read_failure = -1;
    assert(rtmp_read_eeprom_for_cal(&ad) && !dev.cap.ee_inited && !uploads && !group_bytes);
    read_failure = 0;
    factory[1] = 0xff;
    assert(rtmp_read_eeprom_for_cal(&ad) && !dev.cap.ee_inited && !uploads && !group_bytes);
    factory[1] = 0x79;
    image_size = 0x1e00;
    assert(rtmp_read_eeprom_for_cal(&ad) && !uploads && !group_bytes);
    image_size = IMAGE_SIZE;
    group_failure = 1;
    assert(rtmp_read_eeprom_for_cal(&ad) && !uploads && group_bytes == 1024);
    group_failure = 0; group_bytes = 0; fw_failure = 1;
    assert(rtmp_read_eeprom_for_cal(&ad) && uploads == 1 && group_bytes == 159 * 1024 + 56);
    fw_failure = 0;
    for (int ext = 1; ext >= 0; --ext) {
        group_bytes = 0;
        factory[PRECAL_EXT_INDICATION] = ext;
        assert(!rtmp_read_eeprom_for_cal(&ad) && dev.cap.ee_inited);
        assert(dev.TxDPDImage == image + 0x29a48);
        assert(info->dpd_flash_offset_a5_begin == (ext ? 91 : 21) * 1024);
        ad.BandSel = BAND_SELECT_2G;
        chunks = 0;
        assert(!mt7992_apply_dpd_flatness_data(&ad, (MT_SWITCH_CHANNEL_CFG){13, BW_20, 0}));
        assert(chunks == 7 && first == (ext ? 12 : 2) * 7168);
        ad.BandSel = BAND_SELECT_5G;
        chunks = 0;
        assert(!mt7992_apply_dpd_flatness_data(&ad, (MT_SWITCH_CHANNEL_CFG){163, BW_160, 1}));
        assert(chunks == 18 && first + 18 * 1024 == info->dpd_flash_offset_a6_begin);
        chunks = 0; image_size = info->dpd_flash_offset + info->dpd_flash_offset_a6_begin - 1;
        assert(mt7992_apply_dpd_flatness_data(&ad, (MT_SWITCH_CHANNEL_CFG){163, BW_160, 1}) == NDIS_STATUS_INVALID_DATA);
        assert(!chunks);
        image_size = IMAGE_SIZE;
    }
    dpd_failure = -5;
    assert(switch_channel(&ad, (MT_SWITCH_CHANNEL_CFG){36, BW_20, 1}) == dpd_failure);
    assert(chunks == 1 && !channels && !paths && !edcca);

    ad.BandSel = BAND_SELECT_2G;
    assert(switch_channel(&ad, (MT_SWITCH_CHANNEL_CFG){0}) == NDIS_STATUS_INVALID_DATA);
    assert(chunks == 1 && !channels && !paths && !edcca);

    /* Channel 14 requires no DPD transfer, even when a transfer would fail. */
    for (int uni = 0; uni <= 1; ++uni) {
        MT_SWITCH_CHANNEL_CFG cfg = {14, BW_20, 0, 1};
        dev.cap.uni_cmd_support = uni;
        ad.LatchRfRegs.Channel = 6;
        dev.cap.channelbw = BW_40;
        channels = paths = edcca = chunks = 0;
        channel_ret = NDIS_STATUS_RESOURCES;
        assert(switch_channel(&ad, cfg) == channel_ret);
        assert(channels == 1 && !paths && !edcca);
        assert(ad.LatchRfRegs.Channel == 6 && dev.cap.channelbw == BW_40);
        channel_ret = 0;
        path_ret = -5;
        assert(switch_channel(&ad, cfg) == path_ret);
        assert(channels == 2 && paths == 1 && !edcca);
        assert(ad.LatchRfRegs.Channel == 6 && dev.cap.channelbw == BW_40);
        path_ret = 0;
        assert(!switch_channel(&ad, cfg));
        assert(channels == 3 && paths == 2 && !edcca && !chunks);
        assert(ad.LatchRfRegs.Channel == 14 && dev.cap.channelbw == BW_20);
        cfg.bScan = 0;
        assert(!switch_channel(&ad, cfg) && edcca == 1 && !chunks);
    }
    UINT8 *p = image + FTM_BIAS_OFFSET;
    struct loc_bias_table *table = &ad.ftm_bias_tbl;
    assert(sizeof(*table) == 336 && FTM_BIAS_OFFSET + sizeof(*table) <= IMAGE_SIZE);
    memset(p, 0, sizeof(*table));
    p[2] = 1; p[8] = 0x55; p[9] = 0xaa; p[335] = 0xfe;
    image_size = FTM_BIAS_OFFSET + sizeof(*table);
    FtmInitBiasTable(&ad);
    assert(!memcmp(p, table, sizeof(*table)));
    image_size--;
    FtmInitBiasTable(&ad);
    assert(!memchr_inv(table, 0, sizeof(*table)));
    image_size = IMAGE_SIZE;
    p[2] = 0;
    FtmInitBiasTable(&ad);
    assert(!memchr_inv(table, 0, sizeof(*table)));
    memset(p, 0xff, sizeof(*table));
    FtmInitBiasTable(&ad);
    assert(!memchr_inv(table, 0, sizeof(*table)));
    UINT8 pair[2];
    assert(ops.eeread_range(&ad, UINT32_MAX, 2, pair) && pair[0] == 255 && pair[1] == 255);
    assert(!ops.eeread_range(&ad, 0, 2, pair));
    puts("MT7992 Factory, calibration uploads, both DPD layouts, channel failures and FTM bounds passed.");
}
"""
with tempfile.TemporaryDirectory() as tmp:
    binary = Path(tmp) / 'mt7992'
    subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-x', 'c', '-', '-o', binary],
                   input=code, text=True, check=True)
    subprocess.run([binary], check=True)
