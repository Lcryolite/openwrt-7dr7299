// SPDX-License-Identifier: <SPDX License Expression>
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
    warp_mtk.c
*/

#include <warp.h>
#ifdef CONFIG_WARP_DBG_SUPPORT
#include <net/ip.h>
#include <linux/tcp.h>
#include <linux/udp.h>
#include <linux/skbuff.h>
#endif

const struct of_device_id warp_of_ids[][2] = {
	{
		{	.compatible = WED0_DEV_NODE, },
		{ },
	},
	{
		{	.compatible = WED1_DEV_NODE, },
		{ },
	},
	{
		{	.compatible = WED2_DEV_NODE, },
		{ },
	},
};

#ifdef CONFIG_WARP_DBG_SUPPORT
static void wifi_dump_skb(
	u8 idx,
	struct wlan_tx_info *info,
	struct sk_buff *skb)
{
	struct iphdr hdr;
	const struct iphdr *iph;
	const __be16 *ports;
	__be16 buf[2];
	int offset = skb_network_offset(skb);

	warp_dbg(WARP_DBG_WAR, "%s(): wdma=%d,ringId=%d,wcid=%d,bssid=%d\n",
		 __func__, idx, info->ringidx, info->wcid, info->bssidx);
	if (offset < 0 || skb->protocol != htons(ETH_P_IP))
		return;
	iph = skb_header_pointer(skb, offset, sizeof(hdr), &hdr);
	if (!iph || iph->version != 4 || iph->ihl < 5)
		return;

	warp_dbg(WARP_DBG_WAR, "%s(): src=%pI4, dst=%pI4\n", __func__, &iph->saddr, &iph->daddr);
	if (ip_is_fragment(iph) || (iph->protocol != IPPROTO_TCP && iph->protocol != IPPROTO_UDP))
		return;
	ports = skb_header_pointer(skb, offset + iph->ihl * 4, sizeof(buf), buf);
	if (ports)
		warp_dbg(WARP_DBG_WAR, "%s(): protocol=%u, src_port=%u, dst_port=%u\n",
			 __func__, iph->protocol, ntohs(ports[0]), ntohs(ports[1]));
}
#endif /*CONFIG_WARP_DBG_SUPPORT*/

void
wifi_rx_tuple_add(struct wifi_entry *wifi, u8 idx, unsigned char *rx_info)
{
	struct wlan_rx_info r, *info =  &r;
	struct sk_buff *skb = NULL;

	memset(info, 0, sizeof(*info));
	wifi->ops->rxinfo_wrapper(rx_info, info);
	warp_dbg(WARP_DBG_INF, "%s(): WED IDX: %d,PPE Entry: %d, CSRN: %d\n",
		__func__,
		 idx, info->ppe_entry, info->csrn);

	skb = (struct sk_buff *)info->pkt;

	if (idx <= 2 && skb && IS_SPACE_AVAILABLE_HEAD(skb) && !skb_shared(skb) && !skb_cloned(skb)) {
		memset(skb->head, 0, FOE_INFO_LEN);
		if (idx == 2)
			FOE_MAGIC_TAG(skb) = FOE_MAGIC_WED2;
		else if (idx == 1)
			FOE_MAGIC_TAG(skb) = FOE_MAGIC_WED1;
		else
			FOE_MAGIC_TAG(skb) = FOE_MAGIC_WED0;

		FOE_ENTRY_NUM(skb) = info->ppe_entry;
		FOE_AI(skb) = info->csrn;
	}
}

int
wifi_tx_tuple_add(struct wifi_entry *wifi, u8 idx, u8 *tx_info, u32 wdma_rx_port)
{
	struct wlan_tx_info info = {};
	struct sk_buff *skb;
	int (*hook)(struct sk_buff *, int);

	wifi->ops->txinfo_wrapper(tx_info, &info);
	skb = (struct sk_buff *)info.pkt;

	/* This HNAT ABI consumes head metadata only. The TX buffer has
	 * already been DMA mapped, so never unshare or relocate it here.
	 */
	if (idx > 2 || !skb || !IS_SPACE_AVAILABLE_HEAD(skb) ||
	    FOE_TAG_PROTECT(skb) != TAG_PROTECT || FOE_ALG(skb) ||
	    (FOE_AI(skb) != HIT_UNBIND_RATE_REACH && FOE_AI(skb) != HIT_UNBIND) ||
	    skb_cloned(skb) || skb_shared(skb))
		return 0;

#ifdef CONFIG_MEDIATEK_NETSYS_V3
	/* NETSYS v3 names hnat_desc.filled as rsv0 in the WARP ABI.
	 * Only HNAT packets with a staged tuple need WDMA metadata.
	 */
	BUILD_BUG_ON(sizeof(struct dmad_rx_descinfo4) != FOE_INFO_LEN);
	if (((struct dmad_rx_descinfo4 *)skb->head)->rsv0 != 0x7)
		return 0;
#endif
	rcu_read_lock();
	hook = READ_ONCE(ra_sw_nat_hook_tx);
	if (!hook)
		goto out;

	FOE_WDMA_ID(skb) = idx;
	FOE_RX_ID(skb) = info.ringidx;
	FOE_WC_ID(skb) = info.wcid;
	FOE_BSS_ID(skb) = info.bssidx;
#ifdef WED_PAO_SUPPORT
	FOE_USR_INFO(skb) = info.usr_info;
	FOE_TID(skb) = info.tid;
	FOE_IS_FIXEDRATE(skb) = info.is_fixedrate;
	FOE_IS_PRIOR(skb) = info.is_prior;
	FOE_IS_SP(skb) = info.is_sp;
	FOE_HF(skb) = info.hf;
	FOE_AMSDU(skb) = info.amsdu_en;
#endif
	if (hook(skb, wdma_rx_port) != 1)
		wifi->ops->txinfo_set_drop(tx_info);
#ifdef CONFIG_WARP_DBG_SUPPORT
	if (unlikely(warp_log_get() >= WARP_DBG_WAR))
		wifi_dump_skb(idx, &info, skb);
#endif
out:
	rcu_read_unlock();
	return 0;
}

int
wdma_pse_port_config_state(u8 wdma_idx, bool up_state)
{
	typeof(hnat_set_wdma_pse_port_state) hook;
	int ret = -EOPNOTSUPP;

	rcu_read_lock();
	hook = READ_ONCE(hnat_set_wdma_pse_port_state);
	if (hook)
		ret = hook(wdma_idx, up_state);
	rcu_read_unlock();
	if (ret)
		warp_dbg(WARP_DBG_ERR, "%s(): WDMA %u PSE state %u failed (%d)\n",
			 __func__, wdma_idx, up_state, ret);
	return ret;
}

