/*
 ***************************************************************************
 * MediaTek Inc.
 *
 * All rights reserved. source code is an unpublished work and the
 * use of a copyright notice does not imply otherwise. This source code
 * contains confidential trade secret material of MediaTek. Any attempt
 * or participation in deciphering, decoding, reverse engineering or in any
 * way altering the source code is stricitly prohibited, unless the prior
 * written consent of MediaTek, Inc. is obtained.
 ***************************************************************************

	Module Name: wifi_offload
	warp_fwdl.c
*/
#include "warp.h"
#include "warp_hw.h"
#include <linux/firmware.h>
#include <linux/unaligned.h>

#define WOCPU_DATA_DEV_NODE "mediatek,wocpu_data"
#define WOCPU_BOOT_DEV_NODE "mediatek,wocpu_boot"
#define FW_DL_TIMEOUT		(3 * HZ)

struct wo_fwdl_host_mode_ctrl *wo_host_exist = NULL;
EXPORT_SYMBOL(wo_host_exist);

static int get_region_info(struct fwdl_region *region, const char *compat, u8 dts_idx)
{
	struct device_node *node;
	struct resource res;
	int ret;

	node = of_find_compatible_node(NULL, NULL, compat);
	if (!node)
		return -ENODEV;
	ret = of_address_to_resource(node, dts_idx, &res);
	of_property_read_u32_index(node, "shared", 0, &region->shared);
	of_node_put(node);
	if (ret)
		return ret;

	region->base_addr = ioremap(res.start, resource_size(&res));
	if (!region->base_addr)
		return -ENOMEM;
	region->base_addr_pa = res.start;
	region->size = resource_size(&res);
	return 0;
}

static int warp_fwdl_ctrl_init_mcu_mode(struct warp_fwdl_ctrl *ctrl, u8 wed_idx)
{
	int ret;
	u8 dts_idx = wed_idx;

	/* for backward compatible */
	warp_get_dts_idx(&dts_idx);

	ret = get_region_info(&ctrl->region[0], warp_get_wo_emi_node(wed_idx), 0);
	if (ret) {
		warp_dbg(WARP_DBG_OFF, "warp_get_wo_emi_node fail\n");
		return ret;
	}

	ret = get_region_info(&ctrl->region[1], warp_get_wo_ilm_node(wed_idx), dts_idx);
	if (ret) {
		warp_dbg(WARP_DBG_OFF, "warp_get_wo_ilm_node fail\n");
		return ret;
	}

	ret = get_region_info(&ctrl->region[2], WOCPU_DATA_DEV_NODE, 0);
	if (ret) {
		warp_dbg(WARP_DBG_OFF, "WOCPU_DATA_DEV_NODE fail\n");
		return ret;
	}

	ret = get_region_info(&ctrl->boot_setting, WOCPU_BOOT_DEV_NODE, wed_idx);
#ifdef CONFIG_WARP_V3
	/* Each MT7988 WO has its own 4 KiB boot window. Never drive a
	 * neighbouring CPU's reset if the DT ranges are out of order.
	 */
	if (!ret && (wed_idx >= WARP_WED_NUM ||
		     ctrl->boot_setting.base_addr_pa != 0x15194000 + wed_idx * 0x100000 ||
		     ctrl->boot_setting.size < 0x1000))
		return -EINVAL;
#endif
	if (ret)
		warp_dbg(WARP_DBG_OFF, "WOCPU_BOOT_DEV_NODE fail\n");

	return ret;
}

static int warp_fwdl_ctrl_init_host_mode(struct warp_fwdl_ctrl *ctrl, u8 wed_idx)
{
	ctrl->wo_host_exist = &wo_host_exist;
	return 0;
}

static int warp_fwdl_write_wed_idx_mcu_mode(struct warp_fwdl_ctrl *ctrl,
		struct wed_entry *wed, u8 wed_idx)
{
	return warp_dummy_cr_set(wed, WED_DUMMY_CR_FWDL, wed_idx + 1);
}

static int warp_fwdl_write_wed_idx_host_mode(struct warp_fwdl_ctrl *ctrl,
		struct wed_entry *wed, u8 wed_idx)
{
	int ret = 0;
	struct wo_fwdl_host_mode_ctrl *wo_host_exist = NULL;;

	if (ctrl == NULL) {
		ret = -1;
		warp_dbg(WARP_DBG_OFF, "%s(): invalid ctrl pointer [%p]\n", __func__,
			 ctrl);
		goto err_out;
	}

	if (*ctrl->wo_host_exist == NULL) {
		ret = -1;
		warp_dbg(WARP_DBG_OFF, "%s(): invalid host pointer [%p]\n", __func__,
			 *ctrl->wo_host_exist);
		goto err_out;
	}

	wo_host_exist = *ctrl->wo_host_exist;
	wo_host_exist->wed_idx = wed_idx;
	warp_dbg(WARP_DBG_OFF, "%s(): wed_idx = %d\n", __func__,
		 wo_host_exist->wed_idx);

err_out:
	return ret;
}

/* Validate every v3 region before copying anything to the WO CPU. */
static int warp_load_regions(struct warp_fwdl_ctrl *ctrl, const u8 *image, size_t size)
{
	static DEFINE_MUTEX(shared_lock);
	static unsigned long shared_loaded;
	struct fw_info_t *info = &ctrl->fw_info;
	struct fwdl_region *target[MAX_REGION_SIZE];
	u32 length[MAX_REGION_SIZE];
	const u8 *tail, *desc;
	unsigned long used = 0;
	size_t remaining;
	int i, j;

	if (!image || size < FW_V3_COMMON_TAILER_SIZE || size > MAX_FWDL_SIZE)
		return -EINVAL;
	tail = image + size - FW_V3_COMMON_TAILER_SIZE;
	info->chip_id = tail[0];
	info->eco_ver = tail[1];
	info->num_of_region = tail[2];
	info->format_ver = tail[3];
	info->format_flag = tail[4];
	memcpy(info->ram_ver, tail + 7, sizeof(info->ram_ver));
	memcpy(info->ram_built_date, tail + 17, sizeof(info->ram_built_date));
	info->crc = get_unaligned_le32(tail + 32);

	if (!info->num_of_region || info->num_of_region > MAX_REGION_SIZE ||
	    size < FW_V3_COMMON_TAILER_SIZE + info->num_of_region * FW_V3_REGION_TAILER_SIZE)
		return -EINVAL;

	desc = tail - info->num_of_region * FW_V3_REGION_TAILER_SIZE;
	remaining = desc - image;
	for (i = 0; i < info->num_of_region; i++, desc += FW_V3_REGION_TAILER_SIZE) {
		u32 addr = get_unaligned_le32(desc + 16);
		u32 len = get_unaligned_le32(desc + 20);

		for (j = 0; j < MAX_REGION_SIZE; j++)
			if (ctrl->region[j].base_addr && ctrl->region[j].base_addr_pa == addr)
				break;
		if (j == MAX_REGION_SIZE || (used & BIT(j)) ||
		    !len || len > ctrl->region[j].size || len > remaining)
			return -EINVAL;
		used |= BIT(j);
		target[i] = &ctrl->region[j];
		length[i] = len;
		remaining -= len;
	}
	if (!(used & BIT(0)))
		return -EINVAL;

	warp_dbg(WARP_DBG_INF, "WO firmware %.*s built %.*s\n",
		 (int)sizeof(info->ram_ver), info->ram_ver,
		 (int)sizeof(info->ram_built_date), info->ram_built_date);
	mutex_lock(&shared_lock);
	for (i = 0; i < info->num_of_region; i++) {
		struct fwdl_region *region = target[i];

		j = region - ctrl->region;
		if (!region->shared || !(shared_loaded & BIT(j))) {
			memcpy_toio(region->base_addr, image, length[i]);
			if (region->shared)
				shared_loaded |= BIT(j);
		}
		image += length[i];
	}
	mutex_unlock(&shared_lock);
	return 0;
}

static int warp_fwdl_mcu_mode(struct warp_fwdl_ctrl *ctrl, struct wed_entry *wed, u8 wed_idx)
{
	const struct firmware *fw;
	const char *chip = WARP_CHIP_SET;
	char name[64];
	int ret;

	if (wed->ver != 2 || wed->sub_ver != 0)
		chip += 2;
	snprintf(name, sizeof(name), "%s_WOCPU%u_RAM_CODE_release.bin", chip, wed_idx);
	ret = request_firmware_direct(&fw, name, &wed->pdev->dev);
	if (!ret) {
		ret = warp_load_regions(ctrl, fw->data, fw->size);
		release_firmware(fw);
	}
#ifdef CONFIG_WARP_WO_EMBEDDED_LOAD
	else {
		ret = warp_load_regions(ctrl, warp_get_wo_bin_ptr(wed_idx),
					warp_get_wo_bin_size(wed_idx));
	}
#endif
	if (ret) {
		dev_err(&wed->pdev->dev, "cannot load %s: %d\n", name, ret);
		return ret;
	}

	warp_fwdl_write_start_address(ctrl, ctrl->region[0].base_addr_pa, wed_idx);
	warp_fwdl_reset(ctrl, 1, wed_idx);
	return 0;
}

static int warp_fwdl_host_mode(struct warp_fwdl_ctrl *ctrl, struct wed_entry *wed, u8 wed_idx)
{
	warp_dbg(WARP_DBG_OFF, "%s(): ko mode, don't need fwdl\n", __func__);
	return 0;
}

static int warp_fwdl_ready_check_mcu_mode(struct warp_fwdl_ctrl *ctrl,
		struct wed_entry *wed)
{
	unsigned long timeout = jiffies + FW_DL_TIMEOUT;
	u32 v;
	int ret;

	do {
		ret = warp_dummy_cr_get(wed, WED_DUMMY_CR_FWDL, &v);
		if (ret)
			return ret;
		if (!v)
			return 0;
		usleep_range(100, 200);
	} while (time_before(jiffies, timeout));

	return -ETIMEDOUT;
}

static int warp_fwdl_ready_check_host_mode(struct warp_fwdl_ctrl *ctrl,
		struct wed_entry *wed)
{
	struct wo_fwdl_host_mode_ctrl *wo_host_exist = *ctrl->wo_host_exist;
	complete(&wo_host_exist->fwdl_warp_notify_wo);
	wait_for_completion(&wo_host_exist->fwdl_wo_notify_warp);
	if (wo_host_exist->wed_idx != UNDEFINE_WED_IDX) {
		warp_dbg(WARP_DBG_OFF, "%s(): wed_idx should be 0xff instead of %d\n", __func__,
			 wo_host_exist->wed_idx);
		return -1;
	}
	warp_dbg(WARP_DBG_OFF, "%s(): wo get wed_idx, fwdl ready\n", __func__);

	return 0;
}

static int warp_fwdl_ctrl_deinit_mcu_mode(struct warp_fwdl_ctrl *ctrl) {

	memset(ctrl, 0, sizeof(struct warp_fwdl_ctrl));
	return 0;
}


static int warp_fwdl_ctrl_deinit_host_mode(struct warp_fwdl_ctrl *ctrl) {

	ctrl->wo_host_exist = NULL;
	return 0;
}

static int warp_fwdl_done_check_mcu_mode(struct warp_fwdl_ctrl *ctrl) {

	return (ctrl->boot_setting.base_addr != NULL) ? WARP_ALREADY_DONE_STATUS : 0;
}


static int warp_fwdl_done_check_host_mode(struct warp_fwdl_ctrl *ctrl) {

	return (ctrl->wo_host_exist != NULL) ? WARP_ALREADY_DONE_STATUS : 0;
}

static int warp_fwdl_clear_mcu_mode(struct warp_fwdl_ctrl *ctrl) {
	if (ctrl->boot_setting.base_addr) {
		iounmap(ctrl->boot_setting.base_addr);
	}
	ctrl->boot_setting.base_addr = NULL;
	return 0;
}


static int warp_fwdl_clear_host_mode(struct warp_fwdl_ctrl *ctrl) {

	ctrl->wo_host_exist = NULL;
	return 0;
}





struct warp_fwdl_ops host_mode_fwdl_ops = {
	.init = warp_fwdl_ctrl_init_host_mode,
	.write_wed_idx = warp_fwdl_write_wed_idx_host_mode,
	.do_fwdl = warp_fwdl_host_mode,
	.fwdl_ready_check = warp_fwdl_ready_check_host_mode,
	.deinit = warp_fwdl_ctrl_deinit_host_mode,
	.fwdl_done_check = warp_fwdl_done_check_host_mode,
	.fwdl_clear = warp_fwdl_clear_host_mode,
};

struct warp_fwdl_ops mcu_mode_fwdl_ops = {
	.init = warp_fwdl_ctrl_init_mcu_mode,
	.write_wed_idx = warp_fwdl_write_wed_idx_mcu_mode,
	.do_fwdl = warp_fwdl_mcu_mode,
	.fwdl_ready_check = warp_fwdl_ready_check_mcu_mode,
	.deinit = warp_fwdl_ctrl_deinit_mcu_mode,
	.fwdl_done_check = warp_fwdl_done_check_mcu_mode,
	.fwdl_clear = warp_fwdl_clear_mcu_mode,
};

int warp_fwdl(struct warp_entry *warp)
{
	struct woif_entry *woif = &warp->woif;
	struct warp_fwdl_ctrl *ctrl = &woif->fwdl_ctrl;
	const struct warp_fwdl_ops *fwdl_ops = IS_WO_HOST_MODE ?
		&host_mode_fwdl_ops : &mcu_mode_fwdl_ops;
	int ret, i;

	ret = fwdl_ops->fwdl_done_check(ctrl);
	if (ret != 0) {
		warp_dbg(WARP_DBG_ERR, "%s(): fwdl ctrl done check, no need to do again\n", __func__);
		goto end;
	}

	ret = fwdl_ops->init(ctrl, warp->idx);
	if (ret != 0) {
		warp_dbg(WARP_DBG_ERR, "%s(): fwdl ctrl init fail\n", __func__);
		goto end;
	}

	ret = fwdl_ops->write_wed_idx(ctrl, &warp->wed, warp->idx);
	if (ret != 0) {
		warp_dbg(WARP_DBG_ERR, "%s(): write wed_idx fail\n", __func__);
		goto end;
	}

	ret = fwdl_ops->do_fwdl(ctrl, &warp->wed, warp->idx);
	if (ret != 0) {
		warp_dbg(WARP_DBG_ERR, "%s(): fwdl fail\n", __func__);
		goto end;
	}

	ret = fwdl_ops->fwdl_ready_check(ctrl, &warp->wed);
	if (ret != 0) {
		warp_dbg(WARP_DBG_ERR, "%s(): fwdl_ready_check fail\n", __func__);
#ifdef CONFIG_WARP_V3
		if (fwdl_ops == &mcu_mode_fwdl_ops && warp_wo_reset(warp)) {
			warp->dma_unsafe = true;
			ret = -EIO;
		}
#endif
		goto end;
	}
end:
	if (fwdl_ops == &mcu_mode_fwdl_ops) {
		for (i = 0; i < MAX_REGION_SIZE; i++) {
			if (ctrl->region[i].base_addr)
				iounmap(ctrl->region[i].base_addr);
			ctrl->region[i].base_addr = NULL;
		}
		/* A failed download must not look like a running WO on retry. */
		if (ret < 0)
			warp_fwdl_clear_mcu_mode(ctrl);
	}
	return ret;
}

int warp_fwdl_clear(struct warp_entry *warp)
{
	struct woif_entry *woif = &warp->woif;
	struct warp_fwdl_ctrl *ctrl = &woif->fwdl_ctrl;

	if (ctrl->wo_host_exist)
		return warp_fwdl_clear_host_mode(ctrl);
	return warp_fwdl_clear_mcu_mode(ctrl);
}

