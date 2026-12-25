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
	warp_woctrl.c
*/

#include "warp.h"
#include "warp_hw.h"
#include "warp_woif.h"
#include <linux/device.h>
#include <linux/iopoll.h>
#include <linux/reset.h>

#define WOCPU_DLM_DEV_NODE "mediatek,wocpu_dlm"

static char *warp_woctrl_state_to_string(u8 state)
{
	switch (state) {
	case WO_STATE_DISABLE:
		return "DISABLE";

	case WO_STATE_ENABLE:
		return "ENABLE";

	case WO_STATE_GATING:
		return "GATING";

	case WO_STATE_HALT:
		return "HALT";

	case WO_STATE_SER_RESET:
		return "PAUSE";

	case WO_STATE_UNDEFINED:
		return "UNDEFINED";

	default:
		warp_dbg(WARP_DBG_OFF, "%s(), state: %d\n", __func__, state);
		return "UNKNOWN";
	}
}

static int warp_woctrl_get_trigger_cr_value(u8 state)
{
	switch (state) {
	case WO_STATE_ENABLE:
		return WOIF_TRIGGER_ENABLE;

	case WO_STATE_GATING:
		return WOIF_TRIGGER_GATING;

	case WO_STATE_HALT:
		return WOIF_TRIGGER_HALT;

	default:
		warp_dbg(WARP_DBG_OFF,
			"%s(), state: %d, %s, unfinded trigger value\n",
			__func__, state, warp_woctrl_state_to_string(state));

		return WOIF_UNDEFINED;
	}
}

static int warp_woctrl_get_done_cr_value(u8 state)
{
	switch (state) {
	case WO_STATE_ENABLE:
		return WOIF_ENABLE_DONE;

	case WO_STATE_DISABLE:
		return WOIF_DISABLE_DONE;

	case WO_STATE_GATING:
		return WOIF_GATING_DONE;

	case WO_STATE_HALT:
		return WOIF_HALT_DONE;

	default:
		warp_dbg(WARP_DBG_OFF,
			"%s(), wrong state: %d, %s, , unfinded done value\n",
			__func__, state, warp_woctrl_state_to_string(state));

		return WOIF_UNDEFINED;
	}
}


static int warp_woctrl_wait_cr(struct warp_entry *warp, u8 state)
{
	int done = warp_woctrl_get_done_cr_value(state);
	int ret, err;
	u32 value;

	if (done == WOIF_UNDEFINED)
		return -EINVAL;

	/* Radio shutdown runs in process context. Stop on I/O errors and
	 * do not report a transition when firmware never acknowledged it.
	 */
	ret = read_poll_timeout(warp_dummy_cr_get, err, err || value == done,
				100, jiffies_to_usecs(WOCPU_TIMEOUT), false,
				&warp->wed, WED_DUMMY_CR_WO_STATUS, &value);
	return err ?: ret;
}

static int warp_woctrl_send_msg_and_wait_cr(struct warp_entry *warp, u8 state)
{
	struct warp_msg_cmd cmd = {};
	int ret;

	cmd.param.cmd_id = WO_CMD_CHANGE_STATE;
	cmd.param.to_id = MODULE_ID_WO;
	cmd.param.wait_type = WARP_MSG_WAIT_TYPE_NONE;
	cmd.msg = &state;
	cmd.msg_len = sizeof(state);

	ret = warp_msg_send_cmd(warp->idx, &cmd);
	return ret ?: warp_woctrl_wait_cr(warp, state);
}

static int warp_woctrl_kickout(struct warp_entry *warp, u8 state)
{
	struct woif_bus *bus = &warp->woif.bus;
	int trigger, ret;

	/* A gated WO returning to DISABLE only needs the doorbell. */
	if (state != WO_STATE_DISABLE) {
		trigger = warp_woctrl_get_trigger_cr_value(state);
		if (trigger == WOIF_UNDEFINED)
			return -EINVAL;
		ret = warp_dummy_cr_set(&warp->wed, WED_DUMMY_CR_WO_STATUS, trigger);
		if (ret)
			return ret;
	}
	bus->kickout(bus);
	return warp_woctrl_wait_cr(warp, state);
}

static int warp_woctrl_send_msg_and_wait_rsp(struct warp_entry *warp, u8 state)
{
	struct warp_msg_cmd cmd = {0};
	u8 wo_state = state;

	warp_dbg(WARP_DBG_OFF, "%s(), idx: %d, state:%s\n",
		__func__, warp->idx, warp_woctrl_state_to_string(state));

	/* send wo ENABLED cmd */
	cmd.param.cmd_id = WO_CMD_CHANGE_STATE;
	cmd.param.to_id = MODULE_ID_WO;
	cmd.param.wait_type = WARP_MSG_WAIT_TYPE_RSP_STATUS;
	cmd.param.timeout = 3000;
	cmd.msg = &wo_state;
	cmd.msg_len = sizeof(u8);

	return warp_msg_send_cmd(warp->idx, &cmd);
}

static int warp_woctrl_wakeup_wo(struct warp_entry *warp, u8 state)
{
#if (WED_HWRRO_MODE == WED_HWRRO_MODE_WOCPU)
	return warp_woctrl_kickout(warp, state);
#else /* (WED_HWRRO_MODE == WED_HWRRO_MODE_WOCPU) */
	return warp_woctrl_send_msg_and_wait_rsp(warp, state);
#endif /* (WED_HWRRO_MODE == WED_HWRRO_MODE_WOCPU) */
}

#ifndef CONFIG_WARP_V3
static int warp_woctrl_reset_wocpu(struct warp_entry *warp)
{
	struct device_node *node;
	struct reset_control *rst;
	int ret, status, deassert;

	node = of_find_compatible_node(NULL, NULL, WOCPU_DLM_DEV_NODE);
	if (!node)
		return -ENODEV;
	rst = of_reset_control_get(node, "wocpu_rst");
	of_node_put(node);
	if (IS_ERR(rst))
		return PTR_ERR(rst);

	ret = reset_control_assert(rst);
	if (ret)
		goto put;

	/* A controller error is terminal. Always release the asserted line,
	 * even when the status bit never changes.
	 */
	ret = read_poll_timeout(reset_control_status, status, status != 0,
				10, jiffies_to_usecs(WOCPU_TIMEOUT), false, rst);
	if (status < 0)
		ret = status;
	deassert = reset_control_deassert(rst);
	if (!ret)
		ret = deassert;
	if (!ret)
		warp_fwdl_clear(warp);
put:
	reset_control_put(rst);
	return ret;
}
#endif

static int warp_woctrl_enter_disable_state(struct warp_entry *warp)
{
	struct warp_wo_ctrl *ctrl = &warp->woif.wo_ctrl;
	int ret;

	if (ctrl->cur_state == WO_STATE_GATING) {
		if (ctrl->prev_state == WO_STATE_DISABLE)
			return warp_woctrl_wakeup_wo(warp, WO_STATE_DISABLE);
		if (ctrl->prev_state != WO_STATE_ENABLE)
			return -EINVAL;
		ret = warp_woctrl_enter_state(warp, WO_STATE_ENABLE);
		if (ret)
			return ret;
	}
	if (ctrl->cur_state != WO_STATE_ENABLE && ctrl->cur_state != WO_STATE_WF_RESET)
		return -EINVAL;

	return warp_woctrl_send_msg_and_wait_cr(warp, WO_STATE_DISABLE);
}

static int warp_woctrl_enter_enable_state(struct warp_entry *warp)
{
	struct warp_wo_ctrl *ctrl = &warp->woif.wo_ctrl;

	if (ctrl->cur_state == WO_STATE_DISABLE ||
	    (ctrl->cur_state == WO_STATE_GATING && ctrl->prev_state == WO_STATE_DISABLE))
		return warp_woctrl_wakeup_wo(warp, WO_STATE_ENABLE);
	if (ctrl->cur_state == WO_STATE_SER_RESET ||
	    (ctrl->cur_state == WO_STATE_GATING && ctrl->prev_state == WO_STATE_ENABLE))
		return warp_woctrl_send_msg_and_wait_rsp(warp, WO_STATE_ENABLE);

	return -EINVAL;
}

static int warp_woctrl_enter_halt_state(struct warp_entry *warp)
{
	struct warp_wo_ctrl *ctrl = &warp->woif.wo_ctrl;
	int ret;

	if (ctrl->cur_state == WO_STATE_GATING && ctrl->prev_state == WO_STATE_ENABLE) {
		ret = warp_woctrl_enter_state(warp, WO_STATE_ENABLE);
		if (ret)
			return ret;
	}
	if (ctrl->cur_state == WO_STATE_ENABLE)
		ret = warp_woctrl_send_msg_and_wait_cr(warp, WO_STATE_HALT);
	else if (ctrl->cur_state == WO_STATE_DISABLE || ctrl->cur_state == WO_STATE_GATING)
		ret = warp_woctrl_wakeup_wo(warp, WO_STATE_HALT);
	else
		return -EINVAL;

#ifdef CONFIG_WARP_V3
	/* MT7988 has one shared DLM reset. reset_interface() uses CPU_RSTB
	 * in this WO's boot window after the final heartbeat check.
	 */
	return ret;
#else
	return ret ?: warp_woctrl_reset_wocpu(warp);
#endif
}

static int warp_woctrl_enter_gating_state(struct warp_entry *warp)
{
	struct warp_wo_ctrl *ctrl = &warp->woif.wo_ctrl;

	if (ctrl->cur_state == WO_STATE_ENABLE)
		return warp_woctrl_send_msg_and_wait_cr(warp, WO_STATE_GATING);
	if (ctrl->cur_state == WO_STATE_DISABLE)
		return warp_woctrl_wakeup_wo(warp, WO_STATE_GATING);

	return -EINVAL;
}

static int warp_woctrl_enter_ser_reset_state(struct warp_entry *warp)
{
	struct warp_wo_ctrl *wo_ctrl = &warp->woif.wo_ctrl;

	if (wo_ctrl->cur_state != WO_STATE_ENABLE)
		return -EINVAL;

	return warp_woctrl_send_msg_and_wait_rsp(warp, WO_STATE_SER_RESET);
}

int warp_woctrl_enter_state(struct warp_entry *warp, u8 state)
{
	struct warp_wo_ctrl *wo_ctrl = &warp->woif.wo_ctrl;
	int ret;

	if (state == wo_ctrl->cur_state)
		return 0;
#if (WED_HWRRO_MODE != WED_HWRRO_MODE_WOCPU)
	if (state == WO_STATE_GATING)
		return -EOPNOTSUPP;
#endif

	warp_dbg(WARP_DBG_INF, "%s(), wo_state:%d, prev:%s, cur:%s, req: %s\n",
		__func__, state,
		warp_woctrl_state_to_string(wo_ctrl->prev_state),
		warp_woctrl_state_to_string(wo_ctrl->cur_state),
		warp_woctrl_state_to_string(state));

	switch (state) {
	case WO_STATE_DISABLE:
		ret = warp_woctrl_enter_disable_state(warp);
		break;

	case WO_STATE_ENABLE:
		ret = warp_woctrl_enter_enable_state(warp);
		break;

	case WO_STATE_GATING:
		ret = warp_woctrl_enter_gating_state(warp);
		break;

	case WO_STATE_SER_RESET:
		ret = warp_woctrl_enter_ser_reset_state(warp);
		break;

	case WO_STATE_HALT:
		ret = warp_woctrl_enter_halt_state(warp);
		break;

	default:
		warp_dbg(WARP_DBG_ERR, "%s(), wrong state:%s\n", __func__,
			warp_woctrl_state_to_string(wo_ctrl->cur_state));
		ret = WARP_FAIL_STATUS;
		break;
	}

	if (ret == WARP_OK_STATUS) {
		wo_ctrl->prev_state = wo_ctrl->cur_state;
		wo_ctrl->cur_state = state;
	} else {
		dev_err(&warp->pdev->dev, "WO transition to %u failed (%d)\n", state, ret);
	}
	return ret > 0 ? -EIO : ret;
}

void warp_woctrl_init_state(struct warp_entry *warp)
{
	struct warp_wo_ctrl *wo_ctrl = &warp->woif.wo_ctrl;

	warp_dbg(WARP_DBG_OFF, "%s(), wo_state: WO_STATE_ENABLE\n", __func__);

	wo_ctrl->cur_state = WO_STATE_ENABLE;
	wo_ctrl->prev_state = WO_STATE_UNDEFINED;
}

void warp_woctrl_exit_state(struct warp_entry *warp, u8 state)
{
	struct warp_wo_ctrl *wo_ctrl = &warp->woif.wo_ctrl;

	warp_dbg(WARP_DBG_OFF, "%s(), wo_state:%d, prev:%s, cur:%s, req: %s\n",
		__func__, state,
		warp_woctrl_state_to_string(wo_ctrl->prev_state),
		warp_woctrl_state_to_string(wo_ctrl->cur_state),
		warp_woctrl_state_to_string(state));

	if (wo_ctrl->cur_state != state) {
		warp_dbg(WARP_DBG_OFF, "%s(), current state is wrong. prev:%s, cur:%s\n",
			__func__,
			warp_woctrl_state_to_string(wo_ctrl->prev_state),
			warp_woctrl_state_to_string(wo_ctrl->cur_state));

		return;
	}

	if (state == WO_STATE_HALT) {
		if (warp_fwdl(warp)) {
			dev_err(&warp->pdev->dev, "WO restart failed\n");
			return;
		}
		warp_woctrl_init_state(warp);
		/* ToDo: set rro */
	} else
		warp_woctrl_enter_state(warp, wo_ctrl->prev_state);
}

