/*   This program is free software; you can redistribute it and/or modify
 *   it under the terms of the GNU General Public License as published by
 *   the Free Software Foundation; version 2 of the License
 *
 *   This program is distributed in the hope that it will be useful,
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 *   GNU General Public License for more details.
 *
 *   Copyright (C) 2014-2016 Sean Wang <sean.wang@mediatek.com>
 *   Copyright (C) 2016-2017 John Crispin <blogic@openwrt.org>
 */

#include <linux/bitfield.h>
#include <linux/dsa/8021q.h>
#include <linux/netfilter_bridge.h>
#include <linux/netfilter_ipv6.h>
#include <linux/if_bridge.h>
#include <linux/if_vlan.h>

#include <net/arp.h>
#include <net/dsfield.h>
#include <net/inet_dscp.h>
#include <net/neighbour.h>
#include <net/netfilter/nf_conntrack_helper.h>
#include <net/netfilter/nf_flow_table.h>
#include <net/ipv6.h>
#include <net/ip6_route.h>
#include <net/ip.h>
#include <net/tcp.h>
#include <net/udp.h>
#include <net/switchdev.h>
#include <net/netfilter/nf_conntrack.h>
#include <net/netfilter/nf_conntrack_acct.h>

#include "nf_hnat_mtk.h"
#include "hnat_api.h"
#include "hnat.h"

#include "../mtk_eth_soc.h"
#include "../mtk_eth_reset.h"

#define do_ge2ext_fast(dev, skb)                                               \
	((IS_LAN_GRP(dev) || IS_WAN(dev) || IS_PPD(dev) || IS_RX_PPD(dev)) && \
	 skb_hnat_is_hashed(skb) && \
	 skb_hnat_reason(skb) == HIT_BIND_FORCE_TO_CPU)
#define do_ext2ge_fast_learn(dev, skb)                                         \
	((IS_PPD(dev) || IS_RX_PPD(dev)) &&                                                        \
	 (skb_hnat_sport(skb) == NR_PDMA_PORT ||                           \
	  skb_hnat_sport(skb) == NR_QDMA_PORT) &&                       \
	  ((get_dev_from_index(skb->vlan_tci & VLAN_VID_MASK)) ||   \
		 get_wandev_from_index(skb->vlan_tci & VLAN_VID_MASK)))
#define do_mape_w2l_fast(dev, skb)                                          \
		(mape_toggle && IS_WAN(dev) && (!is_from_mape(skb)))

static struct ipv6hdr mape_l2w_v6h;
static struct ipv6hdr mape_w2l_v6h;

static bool hnat_chk_dev_is_external_device(struct net_device *dev)
{
	struct device *parent;

	if (!dev)
		return false;

	/* Virtual devices (bridge, vlan, bond) */
	parent = dev->dev.parent;
	if (!parent || !parent->driver)
		return false;

	/* Exclude all MTK internal devices */
	if ((strcmp(parent->driver->name, "mtk_soc_eth") == 0) ||
		   (strcmp(parent->driver->name, "mt7530-mmio") == 0) ||
		   (strncmp(parent->driver->name, "mt79", 4) == 0))
		return false;

	return true;
}

static void hnat_handle_ext_eth_link_change(struct net_device *dev)
{
	bool up;

	if (!dev)
		return;

	/* Only handle external physical devices */
	if (!hnat_chk_dev_is_external_device(dev))
		return;

	up = netif_carrier_ok(dev);

	if (hnat_mcast_eth_ext_link_handle) {
		pr_info("ext link handler, up=%d\n", up);
		hnat_mcast_eth_ext_link_handle(up);
	}
}

uint8_t get_wifi_hook_if_index_from_dev(const struct net_device *dev)
{
	int i;

	for (i = 1; i < MAX_IF_NUM; i++) {
		struct net_device *wifi = READ_ONCE(hnat_priv->wifi_hook_if[i]);

		if (!wifi)
			break;
		if (wifi == dev)
			return i;
	}

	return 0;
}

static inline int get_ext_device_number(void)
{
	int i, number = 0;

	for (i = 0; i < MAX_EXT_DEVS && hnat_priv->ext_if[i]; i++)
		number += 1;
	return number;
}

static inline int find_extif_from_devname(const char *name)
{
	int i;
	struct extdev_entry *ext_entry;

	for (i = 0; i < MAX_EXT_DEVS; i++) {
		ext_entry = smp_load_acquire(&hnat_priv->ext_if[i]);
		if (!ext_entry)
			break;
		if (!strcmp(name, ext_entry->name))
			return 1;
	}
	return 0;
}

static inline int get_index_from_dev(const struct net_device *dev)
{
	int i;
	struct extdev_entry *ext_entry;

	for (i = 0; i < MAX_EXT_DEVS; i++) {
		ext_entry = smp_load_acquire(&hnat_priv->ext_if[i]);
		if (!ext_entry)
			break;
		if (dev == READ_ONCE(ext_entry->dev))
			return dev->ifindex;
	}
	return 0;
}

static inline struct net_device *get_dev_from_index(int index)
{
	int i;
	struct extdev_entry *ext_entry;
	struct net_device *dev = 0;

	for (i = 0; i < MAX_EXT_DEVS; i++) {
		ext_entry = smp_load_acquire(&hnat_priv->ext_if[i]);
		if (!ext_entry)
			break;
		dev = READ_ONCE(ext_entry->dev);
		if (dev && index == dev->ifindex)
			return dev;
	}
	return NULL;
}

static inline struct net_device *get_wandev_from_index(int index)
{
	struct net_device *wan = READ_ONCE(hnat_priv->g_wandev);

	return wan && wan->ifindex == index ? wan : NULL;
}

static inline bool extif_prefix_match(const char *name)
{
	int i;
	int len;

	for (i = 0; i < MAX_EXT_PREFIX_NUM && hnat_priv->ext_if_prefix[i]; i++) {
		len = strlen(hnat_priv->ext_if_prefix[i]);
		if (len && !strncmp(name, hnat_priv->ext_if_prefix[i], len))
			return true;
	}

	return false;
}

static inline int extif_set_dev(struct net_device *dev)
{
	int i;
	struct extdev_entry *ext_entry;

	/* find from existing ext_if first */
	for (i = 0; i < MAX_EXT_DEVS; i++) {
		ext_entry = smp_load_acquire(&hnat_priv->ext_if[i]);
		if (!ext_entry)
			break;
		if (!strcmp(dev->name, ext_entry->name)) {
			if (ext_entry->dev)
				return ext_entry->dev == dev ? dev->ifindex : -EBUSY;

			dev_hold(dev);
			WRITE_ONCE(ext_entry->dev, dev);
			pr_info("%s(%s)\n", __func__, dev->name);

			return ext_entry->dev->ifindex;
		}
	}

	/* fallback to match rules */
	if (extif_prefix_match(dev->name)) {
		struct net_device *lower = is_vlan_dev(dev) ? vlan_dev_real_dev(dev) : dev;
		struct device_node *np = dev_of_node(&lower->dev);

		/* The "eth" prefix also matches e.g. eth1.35. Recirculating a
		 * native VLAN as an external NIC destroys its PPE descriptor.
		 */
		if (dsa_user_dev_check(lower) || netif_is_bridge_master(lower) ||
		    netif_is_bond_master(lower) ||
		    (np && of_device_is_compatible(np, "mediatek,eth-mac")))
			return -1;

		ext_entry = kzalloc(sizeof(*ext_entry), GFP_KERNEL);
		if (!ext_entry)
			return -1;

		strscpy(ext_entry->name, dev->name, IFNAMSIZ);
		dev_hold(dev);
		ext_entry->dev = dev;
		if (ext_if_add(ext_entry)) {
			dev_put(dev);
			kfree(ext_entry);
			return -ENOSPC;
		}

		pr_info("%s: prefix match (%s)\n", __func__, dev->name);
		return dev->ifindex;
	}

	return -1;
}

static inline int extif_put_dev(struct net_device *dev)
{
	int i;
	struct extdev_entry *ext_entry;

	for (i = 0; i < MAX_EXT_DEVS; i++) {
		ext_entry = smp_load_acquire(&hnat_priv->ext_if[i]);
		if (!ext_entry)
			break;
		if (ext_entry->dev == dev) {
			WRITE_ONCE(ext_entry->dev, NULL);
			dev_put(dev);
			pr_info("%s(%s)\n", __func__, dev->name);

			return 0;
		}
	}

	return -1;
}

int ext_if_add(struct extdev_entry *ext_entry)
{
	int len = get_ext_device_number();

	if (len >= MAX_EXT_DEVS)
		return -ENOSPC;
	smp_store_release(&hnat_priv->ext_if[len], ext_entry);
	return 0;
}

/* A slot can be recycled while a packet is still crossing the stack.
 * Never bind a wired packet to a key from a different ingress.
 */
static bool hnat_ingress_matches(const struct sk_buff *skb, const struct foe_entry *key)
{
#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
	u8 sp = key->udib1.sp, sport = skb_hnat_sport(skb);

	if (sp == NR_GMAC1_PORT || sp == NR_GMAC2_PORT || sp == NR_GMAC3_PORT ||
	    sport == NR_GMAC1_PORT || sport == NR_GMAC2_PORT || sport == NR_GMAC3_PORT)
		return sp == sport;
#endif
	return true;
}

static bool hnat_flow_entry_match(const struct foe_entry *entry,
				  const struct foe_entry *data)
{
	size_t len;

	/* NAT66 changes the output format but retains the original 5-tuple. */
	if (entry->udib1.pkt_type != data->udib1.pkt_type &&
	    !(IS_IPV6_HNAPT(entry) && IS_IPV6_5T_ROUTE(data)))
		return false;
#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
	if (entry->udib1.sp != data->udib1.sp)
		return false;
	/* Includes the late half of a WDMA bind queued before a VLAN change. */
	if (entry->udib1.sp == NR_GMAC1_PORT && hnat_priv->eth->mac[MTK_GMAC1_ID] &&
	    READ_ONCE(hnat_priv->eth->mac[MTK_GMAC1_ID]->dsa_ppe_bypass))
		return false;
	if (entry->udib1.sp == NR_GMAC3_PORT && hnat_priv->eth->mac[MTK_GMAC3_ID] &&
	    READ_ONCE(hnat_priv->eth->mac[MTK_GMAC3_ID]->dsa_ppe_bypass))
		return false;
#endif
	if (IS_L2_BRIDGE(entry))
		return !memcmp(&entry->l2_bridge, &data->l2_bridge,
			       offsetof(struct hnat_l2_bridge, resv1));

	if (entry->udib1.udp != data->udib1.udp)
		return false;

	switch (entry->udib1.pkt_type) {
	case IPV4_HNAPT:
	case IPV4_HNAT:
	case IPV4_DSLITE:
	case IPV4_MAP_T:
	case IPV4_MAP_E:
		len = offsetof(struct hnat_ipv4_hnapt, info_blk2);
		break;
	case IPV6_3T_ROUTE:
	case IPV6_5T_ROUTE:
	case IPV6_6RD:
	case IPV6_HNAPT:
	case IPV6_HNAT:
		len = offsetof(struct hnat_ipv6_5t_route, resv1);
		break;
	default:
		return false;
	}

	/* These offsets already exclude info_blk1. Include both ports. */
	return !memcmp(&entry->ipv4_hnapt, &data->ipv4_hnapt, len);
}

void hnat_flow_entry_delete(struct hnat_flow_entry *flow_entry)
{
	hlist_del_init(&flow_entry->list);
	kfree(flow_entry);
}

/* At most one pending bind per hardware slot, four per bucket. */
static struct hnat_flow_entry *hnat_pending_slot(u16 ppe, u16 hash)
{
	struct hlist_head *head = &hnat_priv->foe_flow[ppe][hash / 4];
	struct hnat_flow_entry *pending;

	lockdep_assert_held(&hnat_priv->flow_entry_lock);
	hlist_for_each_entry(pending, head, list)
		if (pending->hash == hash)
			return pending;
	return NULL;
}

/* Interface names can also match VLANs, bonds and other virtual devices. */
static struct mtk_mac *hnat_get_mac(const struct net_device *dev)
{
	struct mtk_eth *eth = hnat_priv->eth;
	int i;

	for (i = 0; i < MTK_MAX_DEVS; i++)
		if (dev == eth->netdev[i] && !mtk_rtl8_4_conduit(dev) &&
		    !READ_ONCE(eth->mac[i]->dsa_ppe_bypass))
			return eth->mac[i];

	return NULL;
}

static bool hnat_matches_egress(struct foe_entry *entry, int gmac,
				const struct dsa_port *dp)
{
	u16 *vlan1, *vlan2, *sp_tag;

	if (hnat_entry_output(entry) != gmac)
		return false;
	if (!dp)
		return true;
	if (!entry->bfib1.vlan_layer ||
	    hnat_entry_vlan_fields(entry, &vlan1, &vlan2, &sp_tag))
		return false;
	if (IS_DSA_TAG_PROTO_8021Q(dp))
		return *sp_tag == ETH_P_8021Q &&
		       (*vlan1 & VLAN_VID_MASK) == dsa_tag_8021q_standalone_vid(dp);

	return IS_DSA_TAG_PROTO_MTK(dp) && dp->index < 8 && (*sp_tag & BIT(dp->index));
}

static void foe_clear_gmac_bind_entries(int gmac, const struct dsa_port *dp)
{
	struct foe_entry *entry;
	u32 i, hash_index;
	bool changed;

	/* Only the egress action identifies a DSA user. Retire the shared
	 * ingress on either switch, including flows sent to WDMA.
	 */
	hnat_flush_begin();
	for (i = 0; i < CFG_PPE_NUM; i++) {
		changed = false;
		for (hash_index = 0; hash_index < hnat_priv->foe_etry_num; hash_index++) {
			bool from_gmac = false;

			if (READ_ONCE(xlat_pending[i][hash_index]) == gmac + 1)
				WRITE_ONCE(xlat_pending[i][hash_index], 0);
			entry = hnat_priv->foe_table_cpu[i] + hash_index;
			if (!entry_hnat_is_bound(entry))
				continue;

			guard(spinlock_bh)(&hnat_priv->entry_lock);
			if (!entry_hnat_is_bound(entry))
				continue;
#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
			from_gmac = entry->bfib1.sp == gmac;
#endif
			if (from_gmac || hnat_matches_egress(entry, gmac, dp)) {
				__entry_delete(entry);
				changed = true;
			}
		}
		if (changed)
			hnat_cache_clr(i);
	}
	hnat_flush_end();
}

static void foe_clear_ethdev_bind_entries(struct net_device *dev)
{
	struct net_device *master_dev = dev;
	const struct dsa_port *dp = NULL;
	struct mtk_mac *mac;
	int port_id, gmac;

	port_id = hnat_dsa_get_port(&master_dev);
	mac = hnat_get_mac(master_dev);
	if (!mac)
		return;
	gmac = HNAT_GMAC_FP(mac->id);
	if (gmac < 0)
		return;

	if (port_id >= 0) {
		dp = dsa_port_from_netdev(dev);
		if (IS_ERR(dp))
			return;
	}

	foe_clear_gmac_bind_entries(gmac, dp);
}

void foe_clear_all_bind_entries(void)
{
	struct foe_entry *entry;
	int i, hash_index;
	bool changed;

	hnat_flush_begin();
	spin_lock_bh(&hnat_priv->entry_lock);
	if (READ_ONCE(hook_toggle))
		mod_timer(&hnat_priv->hnat_sma_build_entry_timer, jiffies + 3 * HZ);
	for (i = 0; i < CFG_PPE_NUM; i++)
		cr_set_field(hnat_priv->ppe_base[i] + PPE_TB_CFG,
			     SMA, SMA_ONLY_FWD_CPU);
	spin_unlock_bh(&hnat_priv->entry_lock);

	for (i = 0; i < CFG_PPE_NUM; i++) {
		changed = false;
		for (hash_index = 0; hash_index < hnat_priv->foe_etry_num; hash_index++) {
			WRITE_ONCE(xlat_pending[i][hash_index], 0);
			entry = hnat_priv->foe_table_cpu[i] + hash_index;
			if (!entry_hnat_is_bound(entry))
				continue;

			guard(spinlock_bh)(&hnat_priv->entry_lock);
			if (entry_hnat_is_bound(entry)) {
				__entry_delete(entry);
				changed = true;
			}
		}
		if (changed)
			hnat_cache_clr(i);
	}
	hnat_flush_end();
}

static void gmac_ppe_fwd_enable(struct net_device *dev)
{
	struct mtk_eth *eth = hnat_priv->eth;
	struct net_device *master_dev = dev;
	struct mtk_mac *mac;
	int i;

	if (dsa_user_dev_check(master_dev))
		hnat_dsa_get_port(&master_dev);

	for (i = 0; i < MTK_MAX_DEVS; i++) {
		if (eth->netdev[i] == master_dev)
			break;
	}

	if (i >= MTK_MAX_DEVS)
		return;

	mac = netdev_priv(master_dev);

	if (mac->id == MTK_GMAC1_ID)
		set_gmac_ppe_fwd(NR_GMAC1_PORT, 1);
	else if (mac->id == MTK_GMAC2_ID)
		set_gmac_ppe_fwd(NR_GMAC2_PORT, 1);
	else if (mac->id == MTK_GMAC3_ID)
		set_gmac_ppe_fwd(NR_GMAC3_PORT, 1);
}

#if IS_ENABLED(CONFIG_NET_DSA)
/* Each shared ingress identifies a GMAC, not a DSA user or bridge VID.
 * Evaluate the two switch trees independently under RTNL.
 */
static bool hnat_dsa_bridge_ok(struct net_device *conduit)
{
	struct net_device *bridge = NULL, *port, *master, *upper;
	struct list_head *iter;

	ASSERT_RTNL();
	if (!net_eq(dev_net(conduit), &init_net))
		return false;
	guard(rcu)();
	netdev_for_each_upper_dev_rcu(conduit, port, iter) {
		struct list_head *pos;

		if (!dsa_user_dev_check(port) || !netif_device_present(port) ||
		    !net_eq(dev_net(port), &init_net))
			return false;
		if (!(port->flags & IFF_UP))
			continue;
		master = netdev_master_upper_dev_get_rcu(port);
		if (!master || !netif_is_bridge_master(master) ||
		    (bridge && bridge != master) || br_vlan_enabled(master) ||
		    netdev_has_any_upper_dev(master) ||
		    (netif_carrier_ok(port) &&
		     br_port_get_stp_state(port) != BR_STATE_FORWARDING) ||
		    br_port_flag_is_set(port, BR_ISOLATED | BR_PORT_LOCKED))
			return false;
		netdev_for_each_upper_dev_rcu(port, upper, pos)
			if (upper != master)
				return false;
		bridge = master;
	}
	return bridge != NULL;
}

static void hnat_refresh_conduit(int id, int gmac, enum dsa_tag_protocol proto)
{
	struct net_device *dev = hnat_priv->eth->netdev[id];
	struct mtk_mac *mac = hnat_priv->eth->mac[id];
	bool bypass;

	if (!dev || !netdev_uses_dsa(dev) || dev->dsa_ptr->tag_ops->proto != proto)
		return;

	bypass = !hnat_dsa_bridge_ok(dev);
	/* The low-priority callback can still be followed by a rollback. */
	if (!bypass && hnat_priv->dsa_filter_pending)
		return;
	if (bypass == READ_ONCE(mac->dsa_ppe_bypass))
		return;

	/* Quiesce both directions before retiring entries. Leave unrelated
	 * bound flows and the global three-second learning timer alone.
	 */
	hnat_flush_begin();
	WRITE_ONCE(mac->dsa_ppe_bypass, true);
	set_gmac_ppe_fwd(gmac, 0);
	foe_clear_gmac_bind_entries(gmac, NULL);
	if (!bypass) {
		WRITE_ONCE(mac->dsa_ppe_bypass, false);
		set_gmac_ppe_fwd(gmac, 1);
	}
	hnat_flush_end();
	netdev_info(dev, "DSA forwarding via %s\n", bypass ? "PDMA" : "PPE");
}
#endif

static void hnat_refresh_dsa(void)
{
#if IS_ENABLED(CONFIG_NET_DSA)
	ASSERT_RTNL();
	if (!hnat_priv->dual_dsa)
		return;

	hnat_refresh_conduit(MTK_GMAC1_ID, NR_GMAC1_PORT, DSA_TAG_PROTO_MTK);
	hnat_refresh_conduit(MTK_GMAC3_ID, NR_GMAC3_PORT, DSA_TAG_PROTO_MXL862_8021Q);
#endif
}

/* Follow the MXL tree, including VLAN interfaces on its bridge. Events
 * on an independent switch or software bridge do not retire downloads.
 */
bool hnat_mxl_device(struct net_device *dev)
{
	struct net_device *conduit = hnat_priv->eth->netdev[MTK_GMAC3_ID];
	struct net_device *port;
	struct list_head *iter;

	ASSERT_RTNL();
	if (!dev)
		return false;
	if (is_vlan_dev(dev))
		dev = vlan_dev_real_dev(dev);
	if (dev == hnat_priv->eth->netdev[MTK_GMAC2_ID] || dev == conduit)
		return true;
	if (!conduit)
		return false;

	guard(rcu)();
	netdev_for_each_upper_dev_rcu(conduit, port, iter)
		if (dsa_user_dev_check(port) &&
		    (port == dev || netdev_master_upper_dev_get_rcu(port) == dev))
			return true;
	return false;
}

/* VLAN switchdev notifications precede the bridge commit and may abort
 * without a matching completion. Defer rearming until the RTNL writer has
 * finished, including its rollback. Never reopen a shared VLAN ingress.
 */
static void hnat_mxl_resume(struct work_struct *work)
{
	guard(rtnl)();
	hnat_priv->dsa_filter_pending = false;
	hnat_refresh_dsa();
	if (READ_ONCE(hnat_priv->mxl_blocked)) {
		hnat_flush_begin();
		WRITE_ONCE(hnat_priv->mxl_blocked, false);
		hnat_flush_end();
	}
}

static DECLARE_WORK(hnat_mxl_work, hnat_mxl_resume);

void hnat_mxl_quiesce(void)
{
	bool bound;

	ASSERT_RTNL();
	if (!hnat_priv->dual_dsa || READ_ONCE(hnat_priv->mxl_blocked))
		return;

	/* Serialize with the final commit, including packets that have
	 * already passed the bridge and FDB eligibility checks.
	 */
	scoped_guard(spinlock_bh, &hnat_priv->entry_lock) {
		WRITE_ONCE(hnat_priv->mxl_blocked, true);
		bound = hnat_priv->mxl_bound;
		hnat_priv->mxl_bound = false;
	}
	if (bound)
		foe_clear_gmac_bind_entries(NR_GMAC3_PORT, NULL);
	schedule_work(&hnat_mxl_work);
}

void hnat_mxl_stop(void)
{
	cancel_work_sync(&hnat_mxl_work);
}

static int hnat_vlan_event(struct notifier_block *nb, unsigned long event, void *ptr)
{
	const struct switchdev_notifier_port_attr_info *info = ptr;
	const struct switchdev_notifier_port_obj_info *obj = ptr;
	const struct switchdev_attr *attr;
	struct net_device *orig;
	bool filtering = false;

	if (!hnat_priv->dual_dsa)
		return NOTIFY_DONE;
	switch (event) {
	case SWITCHDEV_PORT_OBJ_ADD:
	case SWITCHDEV_PORT_OBJ_DEL:
		if (obj->obj->id != SWITCHDEV_OBJ_ID_PORT_VLAN)
			return NOTIFY_DONE;
		orig = obj->obj->orig_dev;
		break;
	case SWITCHDEV_PORT_ATTR_SET:
		attr = info->attr;
		orig = attr->orig_dev;
		switch (attr->id) {
		case SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING:
			/* The proposed flag is already visible. Shut down ingress
			 * before DSA opens any new VLAN, even on a later error.
			 */
			filtering = true;
			hnat_priv->dsa_filter_pending = true;
			if (attr->u.vlan_filtering)
				hnat_refresh_dsa();
			break;
		case SWITCHDEV_ATTR_ID_PORT_BRIDGE_FLAGS:
			if (!(attr->u.brport_flags.mask & (BR_LEARNING | BR_ISOLATED | BR_PORT_LOCKED)))
				return NOTIFY_DONE;
			break;
		case SWITCHDEV_ATTR_ID_BRIDGE_VLAN_PROTOCOL:
		case SWITCHDEV_ATTR_ID_PORT_VLAN_STATE:
		case SWITCHDEV_ATTR_ID_PORT_STP_STATE:
			break;
		default:
			return NOTIFY_DONE;
		}
		break;
	default:
		return NOTIFY_DONE;
	}
	if (hnat_mxl_device(orig) || hnat_mxl_device(switchdev_notifier_info_to_dev(ptr)))
		hnat_mxl_quiesce();
	else if (filtering)
		schedule_work(&hnat_mxl_work);
	return NOTIFY_DONE;
}

struct notifier_block hnat_vlan_nb = {
	.notifier_call = hnat_vlan_event,
	.priority = INT_MAX,
};

static bool hnat_board_dsa_user(struct net_device *dev)
{
	if (!hnat_priv->dual_dsa || hnat_dsa_get_port(&dev) < 0)
		return false;

	return dev == hnat_priv->eth->netdev[MTK_GMAC1_ID] ||
	       dev == hnat_priv->eth->netdev[MTK_GMAC3_ID];
}

static int hnat_dsa_event(struct notifier_block *nb, unsigned long event, void *ptr)
{
	struct switchdev_notifier_port_attr_info *info = ptr;
	const struct switchdev_attr *attr;

	if (event != SWITCHDEV_PORT_ATTR_SET)
		return NOTIFY_DONE;
	attr = info->attr;
	if (attr->id == SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING ||
	    attr->id == SWITCHDEV_ATTR_ID_PORT_STP_STATE ||
	    attr->id == SWITCHDEV_ATTR_ID_PORT_BRIDGE_FLAGS)
		hnat_refresh_dsa();

	/* Disabling learning need not remove existing dynamic addresses
	 * immediately. Retire both directions before the next keepalive.
	 */
	if (attr->id == SWITCHDEV_ATTR_ID_PORT_BRIDGE_FLAGS &&
	    (attr->u.brport_flags.mask & ~attr->u.brport_flags.val & BR_LEARNING) &&
	    hnat_board_dsa_user(attr->orig_dev))
		foe_clear_ethdev_bind_entries(attr->orig_dev);
	return NOTIFY_DONE;
}

struct notifier_block hnat_dsa_nb = {
	.notifier_call = hnat_dsa_event,
	.priority = INT_MIN,
};

int nf_hnat_netdevice_event(struct notifier_block *unused, unsigned long event,
			    void *ptr)
{
	struct net_device *dev;

	dev = netdev_notifier_info_to_dev(ptr);
	/* Moving a DSA upper replays REGISTER after dev_net_set(). Its
	 * conduit can still serve ports in the original namespace.
	 */
	if (event == NETDEV_REGISTER && (dsa_user_dev_check(dev) || netdev_uses_dsa(dev)))
		hnat_refresh_dsa();
	if (!net_eq(dev_net(dev), &init_net))
		return NOTIFY_DONE;

	switch (event) {
	case NETDEV_UP:
		hnat_refresh_dsa();
		gmac_ppe_fwd_enable(dev);

		scoped_guard(mutex, &hnat_priv->if_lock)
			extif_set_dev(dev);

		break;
	case NETDEV_DOWN:
		hnat_refresh_dsa();
		/* netif_running() is now false, so the tagger cannot rebind
		 * the port after the table walk.
		 */
		if (hnat_board_dsa_user(dev))
			foe_clear_ethdev_bind_entries(dev);
		break;
	case NETDEV_CHANGE:
		hnat_refresh_dsa();
		hnat_handle_ext_eth_link_change(dev);

		/* A standalone DSA user port can lose carrier without going down. */
		if (!netif_carrier_ok(dev) &&
		    (dsa_user_dev_check(dev) || netif_is_bond_slave(dev) ||
		     hnat_get_mac(dev)))
			foe_clear_ethdev_bind_entries(dev);
		break;
	case NETDEV_CHANGEUPPER: {
		struct netdev_notifier_changeupper_info *info = ptr;

		hnat_refresh_dsa();
		/* A live DSA port leaving its bridge already blocked its
		 * conduit above. Stopped ports were drained at NETDEV_DOWN.
		 */
		if (hnat_board_dsa_user(dev))
			break;
		/* A live port may move between bridges without losing carrier. */
		if (!info->linking && (netif_is_bridge_master(info->upper_dev) ||
				       netif_is_bond_master(info->upper_dev)) &&
		    (dsa_user_dev_check(dev) || hnat_get_mac(dev) || IS_WHNAT(dev) ||
		     dev->netdev_ops->ndo_flow_offload_check))
			foe_clear_all_bind_entries();
		break;
	}
	case NETDEV_GOING_DOWN:
		scoped_guard(mutex, &hnat_priv->if_lock) {
			if (!get_wifi_hook_if_index_from_dev(dev))
				extif_put_dev(dev);
		}

		if (mcast_hook_toggle)
			hnat_mcast_ifdown_handle(dev->ifindex);

		if (hnat_board_dsa_user(dev))
			break;
		if (!IS_LAN_GRP(dev) && !IS_WAN(dev) && dev->type != ARPHRD_PPP &&
		    !IS_WHNAT(dev) && !find_extif_from_devname(dev->name) &&
		    !dev->netdev_ops->ndo_flow_offload_check)
			break;

		foe_clear_all_bind_entries();

		break;
	case NETDEV_UNREGISTER:
		mtk_ppe_dev_unregister_hook(dev);
		if (hnat_priv->g_ppdev == dev) {
			WRITE_ONCE(hnat_priv->g_ppdev, NULL);
			dev_put(dev);
		}
		if (hnat_priv->g_wandev == dev) {
			WRITE_ONCE(hnat_priv->g_wandev, NULL);
			dev_put(dev);
		}

		if (g_rx_ppdev == dev) {
			WRITE_ONCE(g_rx_ppdev, NULL);
			dev_put(dev);
		}

		break;
	case NETDEV_REGISTER:
		if (IS_PPD(dev) && !hnat_priv->g_ppdev) {
			dev_hold(dev);
			WRITE_ONCE(hnat_priv->g_ppdev, dev);
		}
		if (!strcmp(dev->name, hnat_priv->wan) && !hnat_priv->g_wandev) {
			dev_hold(dev);
			WRITE_ONCE(hnat_priv->g_wandev, dev);
		}
		if (IS_RX_PPD(dev) && !g_rx_ppdev) {
			dev_hold(dev);
			WRITE_ONCE(g_rx_ppdev, dev);
		}
		break;
	case MTK_FE_RESET_NAT_DONE:
		pr_info("[%s] HNAT driver starts to do warm init !\n", __func__);
		hnat_warm_init();
		break;
	default:
		break;
	}

	return NOTIFY_DONE;
}

void foe_clear_crypto_entry(u32 cdrt_idx)
{
#if defined(CONFIG_MEDIATEK_NETSYS_V3)
	struct foe_entry *entry;
	int i, hash_index;
	int cnt;

	hnat_flush_begin();
	for (i = 0; i < CFG_PPE_NUM; i++) {
		if (!hnat_priv->foe_table_cpu[i])
			continue;
		cnt = 0;
		for (hash_index = 0; hash_index < hnat_priv->foe_etry_num; hash_index++) {
			entry = hnat_priv->foe_table_cpu[i] + hash_index;

			if (entry->bfib1.state == BIND && IS_IPV4_HNAPT(entry) &&
			    entry->ipv4_hnapt.cdrt_id == cdrt_idx) {
				spin_lock_bh(&hnat_priv->entry_lock);
				if (!entry_hnat_is_bound(entry)) {
					spin_unlock_bh(&hnat_priv->entry_lock);
					continue;
				}
				__entry_delete(entry);
				spin_unlock_bh(&hnat_priv->entry_lock);
				if (debug_level >= 2)
					pr_info("[%s]: delete entry idx = %d_%d\n",
						__func__, i, hash_index);
				cnt++;
			}
		}
		/* clear HWNAT cache */
		if (cnt > 0)
			hnat_cache_clr(i);
	}
	hnat_flush_end();
#endif /* defined(CONFIG_MEDIATEK_NETSYS_V3) */
}
EXPORT_SYMBOL(foe_clear_crypto_entry);

static void foe_clear_entry(struct list_head *head)
{
	struct hnat_neigh_update_event *neigh;
	struct foe_entry *entry;
	int i, hash_index;
	int cnt;
	bool is_ipv4, dip_match, dmac_match;

	hnat_flush_begin();
	for (i = 0; i < CFG_PPE_NUM; i++) {
		if (!hnat_priv->foe_table_cpu[i])
			continue;
		cnt = 0;
		for (hash_index = 0; hash_index < hnat_priv->foe_etry_num; hash_index++) {
			entry = hnat_priv->foe_table_cpu[i] + hash_index;
			if (entry->bfib1.state != BIND)
				continue;

			list_for_each_entry(neigh, head, list) {
				is_ipv4 = (neigh->tbl_family == AF_INET);
				dip_match = entry_ip_cmp(entry, is_ipv4, &neigh->dip,
							 ENTRY_CMP_DST);
				if (!dip_match)
					continue;
				dmac_match = entry_mac_cmp(entry, neigh->ha, ENTRY_CMP_DST);
				/* Delete entry if nud_state is NUD_FAILED or DMAC not match */
				if (!((neigh->nud_state & NUD_FAILED) || !dmac_match))
					continue;

				spin_lock_bh(&hnat_priv->entry_lock);
				if (!entry_hnat_is_bound(entry)) {
					spin_unlock_bh(&hnat_priv->entry_lock);
					continue;
				}
				__entry_delete(entry);
				spin_unlock_bh(&hnat_priv->entry_lock);

				if (debug_level >= 7) {
					pr_info("%s: state=%d, New mac= %pM\n",
						__func__, neigh->nud_state, neigh->ha);
					if (is_ipv4)
						pr_info("Delete old entry: dip =%pI4\n",
							&neigh->dip);
					else
						pr_info("Delete old entry: dip =%pI6\n",
							&neigh->dip6);
				}
				cnt++;
				break;
			}
		}
		/* clear HWNAT cache */
		if (cnt > 0)
			hnat_cache_clr(i);
	}
	hnat_flush_end();
}

void hnat_neigh_update_init(void)
{
	INIT_DELAYED_WORK(&hnat_priv->neigh_update.work, hnat_neigh_update_work_handler);
	INIT_LIST_HEAD(&hnat_priv->neigh_update.head);
	spin_lock_init(&hnat_priv->neigh_update.lock);

	spin_lock_bh(&hnat_priv->neigh_update.lock);
	hnat_priv->neigh_update.pending_cnt = 0;
	spin_unlock_bh(&hnat_priv->neigh_update.lock);
}

void hnat_neigh_update_cleanup(void)
{
	struct hnat_neigh_update_event *entry, *tmp;

	/* The notifier is unregistered. A running worker may own a local batch. */
	cancel_delayed_work_sync(&hnat_priv->neigh_update.work);
	spin_lock_bh(&hnat_priv->neigh_update.lock);
	/* Clear the list */
	list_for_each_entry_safe(entry, tmp, &hnat_priv->neigh_update.head, list) {
		list_del(&entry->list);
		kfree(entry);
	}
	hnat_priv->neigh_update.pending_cnt = 0;
	spin_unlock_bh(&hnat_priv->neigh_update.lock);
}

void hnat_neigh_update_work_handler(struct work_struct *work)
{
	struct hnat_neigh_update_event *entry, *tmp;
	LIST_HEAD(local_list);
	int processed = 0;

	spin_lock_bh(&hnat_priv->neigh_update.lock);
	/* move the list to local_list */
	/* Process only a limited number of entries at once */
	list_for_each_entry_safe(entry, tmp, &hnat_priv->neigh_update.head, list) {
		/* Batch processing budget, default 128 */
		if (processed >= NEIGH_PROCESS_BUDGET)
			break;
		list_move_tail(&entry->list, &local_list);
		processed++;
	}
	hnat_priv->neigh_update.pending_cnt -= processed;
	spin_unlock_bh(&hnat_priv->neigh_update.lock);

	if (!list_empty(&local_list))
		foe_clear_entry(&local_list);

	list_for_each_entry_safe(entry, tmp, &local_list, list) {
		list_del(&entry->list);
		kfree(entry);
	}

	/* reschedule if new update event added during handling */
	spin_lock_bh(&hnat_priv->neigh_update.lock);
	if (!list_empty(&hnat_priv->neigh_update.head))
		schedule_delayed_work(&hnat_priv->neigh_update.work,
				      msecs_to_jiffies(NEIGH_UPDATE_WORK_DELAY_MS));
	spin_unlock_bh(&hnat_priv->neigh_update.lock);
}

int nf_hnat_netevent_handler(struct notifier_block *unused, unsigned long event,
			     void *ptr)
{
	struct net_device *dev = NULL;
	struct neighbour *neigh = NULL;
	struct hnat_neigh_update_event *entry;
	u32 pending_max;

	switch (event) {
	case NETEVENT_NEIGH_UPDATE:
		neigh = ptr;
		dev = neigh->dev;
		if (!dev || !(neigh->nud_state & (NUD_CONNECTED | NUD_FAILED)))
			return NOTIFY_DONE;

		/* gc_thresh3 is the hard limit for the number of ARP/ND entries
		 * (default is 1024). We multiply it by 2 to provide a safety buffer
		 * for handling event bursts.
		 */
		pending_max = max(4096, (arp_tbl.gc_thresh3 + nd_tbl.gc_thresh3) * 2);

		spin_lock_bh(&hnat_priv->neigh_update.lock);

		if (hnat_priv->neigh_update.pending_cnt >= pending_max)
			goto unlock_out;

		entry = kzalloc(sizeof(*entry), GFP_ATOMIC);
		if (!entry)
			goto unlock_out;

		memcpy(entry->ha, neigh->ha, ETH_ALEN);
		if (neigh->tbl->family == AF_INET)
			memcpy(&entry->dip, neigh->primary_key, neigh->tbl->key_len);
		else
			memcpy(&entry->dip6, neigh->primary_key, neigh->tbl->key_len);
		entry->nud_state = neigh->nud_state;
		entry->tbl_family = neigh->tbl->family;

		list_add_tail(&entry->list, &hnat_priv->neigh_update.head);
		hnat_priv->neigh_update.pending_cnt++;

		if (!delayed_work_pending(&hnat_priv->neigh_update.work))
			schedule_delayed_work(&hnat_priv->neigh_update.work,
					      msecs_to_jiffies(NEIGH_UPDATE_WORK_DELAY_MS));

		goto unlock_out;
	}

	return NOTIFY_DONE;
unlock_out:
	spin_unlock_bh(&hnat_priv->neigh_update.lock);
	return NOTIFY_DONE;
}

static unsigned int mape_add_ipv6_hdr(struct sk_buff *skb, struct ipv6hdr mape_ip6h)
{
	struct ethhdr *eth = NULL;
	struct ipv6hdr *ip6h = NULL;
	struct iphdr *iph = NULL;

	/* Keep the PPE descriptor and original Ethernet header intact. */
	if (skb_shared(skb) || skb_cloned(skb) ||
	    skb_headroom(skb) < FOE_INFO_LEN + IPV6_HDR_LEN + ETH_HLEN ||
	    skb_headlen(skb) < sizeof(*iph))
		return -1;

	memcpy(skb->data - IPV6_HDR_LEN - ETH_HLEN, skb->data - ETH_HLEN, ETH_HLEN);
	memcpy(skb_push(skb, IPV6_HDR_LEN), &mape_ip6h, IPV6_HDR_LEN);

	eth = (struct ethhdr *)(skb->data - ETH_HLEN);
	eth->h_proto = htons(ETH_P_IPV6);
	skb->protocol = htons(ETH_P_IPV6);

	iph = (struct iphdr *)(skb->data + IPV6_HDR_LEN);
	ip6h = (struct ipv6hdr *)(skb->data);
	ip6h->payload_len = iph->tot_len; /* maybe different with ipv4 */

	skb_set_network_header(skb, 0);
	skb_set_transport_header(skb, iph->ihl * 4 + IPV6_HDR_LEN);
	return 0;
}

static void fix_skb_packet_type(struct sk_buff *skb, struct net_device *dev,
				struct ethhdr *eth)
{
	skb->pkt_type = PACKET_HOST;
	if (unlikely(is_multicast_ether_addr(eth->h_dest))) {
		if (ether_addr_equal_64bits(eth->h_dest, dev->broadcast))
			skb->pkt_type = PACKET_BROADCAST;
		else
			skb->pkt_type = PACKET_MULTICAST;
	}
}

static int hnat_ppd_xmit(struct sk_buff *skb, struct net_device *dev)
{
	struct sk_buff *orig_skb = skb;
	struct netdev_queue *txq;
	bool again = false;
	u16 queue;
	int ret;

	if (unlikely(!dev || !netif_running(dev) || !dev->real_num_tx_queues)) {
		kfree_skb(skb);
		return -ENETDOWN;
	}

	queue = min_t(u16, HNAT_QDMA_NUM_QUEUES - 1,
		      dev->real_num_tx_queues - 1);
	skb->dev = dev;
	skb_set_queue_mapping(skb, queue);

	skb = validate_xmit_skb_list(skb, dev, &again);
	if (unlikely(skb != orig_skb || again)) {
		kfree_skb_list(skb);
		return -ENOMEM;
	}

	if (unlikely(dev_xmit_recursion())) {
		kfree_skb(skb);
		return -ENETDOWN;
	}

	txq = netdev_get_tx_queue(dev, queue);

	local_bh_disable();
	dev_xmit_recursion_inc();
	HARD_TX_LOCK(dev, txq, smp_processor_id());
	if (unlikely(netif_xmit_frozen_or_drv_stopped(txq)))
		ret = NETDEV_TX_BUSY;
	else
		ret = netdev_start_xmit(skb, dev, txq, false);
	HARD_TX_UNLOCK(dev, txq);
	dev_xmit_recursion_dec();
	local_bh_enable();

	if (unlikely(!dev_xmit_complete(ret))) {
		kfree_skb(skb);
		return -ENETDOWN;
	}

	return 0;
}

static unsigned int do_hnat_ext_to_ge(struct sk_buff *skb, const struct net_device *in,
				      const char *func)
{
	struct net_device *ppd = READ_ONCE(hnat_priv->g_ppdev);

	if (ppd && netif_running(ppd) && in->ifindex <= VLAN_VID_MASK) {
		u16 vlan_proto;
		u16 vlan_tci;

		skb_set_network_header(skb, 0);
		skb_push(skb, ETH_HLEN);
		set_to_ppe(skb);

		/* Preserve priority-only tags too. A failed insert consumes skb. */
		if (skb_vlan_tag_present(skb)) {
			skb = vlan_insert_tag(skb, skb->vlan_proto, skb->vlan_tci);
			if (!skb)
				return 0;
		}

		/*set where we come from*/
		skb->vlan_proto = htons(ETH_P_8021Q);
		skb->vlan_tci =
			(VLAN_CFI_MASK | (in->ifindex & VLAN_VID_MASK));
		vlan_proto = ntohs(skb->vlan_proto);
		vlan_tci = skb->vlan_tci;
		hnat_ppd_xmit(skb, ppd);
		if (debug_level >= 7) {
			trace_printk("%s: vlan_prot=0x%x, vlan_tci=%x, in->name=%s, skb->dev->name=%s\n",
				     __func__, vlan_proto, vlan_tci,
				     in->name, ppd->name);
			trace_printk("%s: called from %s successfully\n", __func__, func);
		}
		return 0;
	}

	if (debug_level >= 7)
		trace_printk("%s: called from %s fail\n", __func__, func);
	return -1;
}

static unsigned int do_hnat_ext_to_ge2(struct sk_buff *skb, const char *func)
{
	struct ethhdr *eth = eth_hdr(skb);
	struct mtk_hnat *h = hnat_priv;
	struct net_device *dev;
	struct foe_entry *entry;

	if (debug_level >= 7)
		trace_printk("%s: vlan_prot=0x%x, vlan_tci=%x\n", __func__,
			     ntohs(skb->vlan_proto), skb->vlan_tci);

	if (skb_hnat_entry(skb) >= h->foe_etry_num ||
	    skb_hnat_ppe(skb) >= CFG_PPE_NUM)
		return -1;

	dev = get_dev_from_index(skb->vlan_tci & VLAN_VID_MASK);

	if (dev) {
		/*set where we to go*/
		skb->dev = dev;
		skb->vlan_proto = 0;
		skb->vlan_tci = 0;

		if (eth_type_vlan(eth->h_proto)) {
			/* skb_vlan_untag consumes the old skb, even on error. */
			skb = skb_vlan_untag(skb);
			if (unlikely(!skb))
				return 0;
			eth = eth_hdr(skb);
		}

		if (IS_BOND(dev) &&
		    (((h->data->version == MTK_HNAT_V2 ||
		       h->data->version == MTK_HNAT_V3) &&
				(skb_hnat_entry(skb) != 0x7fff)) ||
		     ((h->data->version != MTK_HNAT_V2 &&
		       h->data->version != MTK_HNAT_V3) &&
				(skb_hnat_entry(skb) != 0x3fff))))
			skb_set_hash(skb, skb_hnat_entry(skb) >> 1, PKT_HASH_TYPE_L4);

		set_from_extge(skb);
		fix_skb_packet_type(skb, skb->dev, eth);
		netif_rx(skb);
		if (debug_level >= 7)
			trace_printk("%s: called from %s successfully\n", __func__,
				     func);
	} else {
		/* MapE WAN --> LAN/WLAN PingPong. */
		dev = get_wandev_from_index(skb->vlan_tci & VLAN_VID_MASK);
		if (mape_toggle && dev) {
			if (!mape_add_ipv6_hdr(skb, mape_w2l_v6h)) {
				skb_set_mac_header(skb, -ETH_HLEN);
				skb->dev = dev;
				set_from_mape(skb);
				skb->vlan_proto = 0;
				skb->vlan_tci = 0;
				fix_skb_packet_type(skb, skb->dev, eth_hdr(skb));
				entry = &h->foe_table_cpu[skb_hnat_ppe(skb)][skb_hnat_entry(skb)];
				entry->bfib1.pkt_type = IPV4_HNAPT;
				netif_rx(skb);
				return 0;
			}
		}
		if (debug_level >= 7)
			trace_printk("%s: called from %s fail\n", __func__, func);
		return -1;
	}

	return 0;
}

static u8 hnat_return_index(const struct foe_entry *entry)
{
	if (IS_L2_BRIDGE(entry))
		return entry->l2_bridge.act_dp & UDF_PINGPONG_IFIDX;
	if (IS_IPV4_GRP(entry))
		return entry->ipv4_hnapt.act_dp & UDF_PINGPONG_IFIDX;
	return entry->ipv6_5t_route.act_dp & UDF_PINGPONG_IFIDX;
}

static int do_hnat_ge_to_ext(struct sk_buff *skb, const char *func)
{
	struct net_device *dev;
	struct foe_entry *entry;
	u32 ppe = skb_hnat_ppe(skb);
	bool mape = false;
	u8 index;

	if (!skb_hnat_is_hashed(skb) || ppe >= CFG_PPE_NUM)
		return -EINVAL;

	entry = &hnat_priv->foe_table_cpu[ppe][skb_hnat_entry(skb)];
	if (!entry_hnat_is_bound(entry) ||
	    !hnat_matches_egress(entry, NR_PDMA_PORT, NULL))
		return -ENOENT;

	index = hnat_return_index(entry);
	dev = get_dev_from_index(index);
	if (!dev && mape_toggle && IS_IPV4_HNAPT(entry)) {
		dev = get_wandev_from_index(index);
		mape = !!dev;
	}

	if (unlikely(!dev || !netif_running(dev))) {
		/* Recheck the destination under the bind lock. An old CPU
		 * packet must not invalidate a slot reused by another port.
		 */
		spin_lock_bh(&hnat_priv->entry_lock);
		if (entry_hnat_is_bound(entry) && hnat_return_index(entry) == index &&
		    hnat_matches_egress(entry, NR_PDMA_PORT, NULL)) {
			__entry_delete(entry);
			spin_unlock_bh(&hnat_priv->entry_lock);
			hnat_cache_clr(ppe);
		} else {
			spin_unlock_bh(&hnat_priv->entry_lock);
		}
		return -ENODEV;
	}

	if (unlikely(skb_shared(skb) || skb_headroom(skb) < ETH_HLEN))
		return -EINVAL;
	if (IS_HQOS_MODE && eth_hdr(skb)->h_proto == HQOS_MAGIC_TAG) {
		if (unlikely(!pskb_may_pull(skb, VLAN_HLEN) || skb_cow(skb, ETH_HLEN)))
			return -ENOMEM;
		skb_pull_rcsum(skb, VLAN_HLEN);
		memmove(skb->data - ETH_HLEN, skb->data - ETH_HLEN - VLAN_HLEN,
			2 * ETH_ALEN);
	}

	if (mape && mape_add_ipv6_hdr(skb, mape_l2w_v6h))
		return -EINVAL;
	skb->dev = dev;
	skb_reset_network_header(skb);
	skb_push(skb, ETH_HLEN);
	skb_reset_mac_header(skb);
	dev_queue_xmit(skb);
	if (debug_level >= 7)
		trace_printk("%s: called from %s successfully\n", __func__, func);
	return 0;
}

static void pre_routing_print(struct sk_buff *skb, const struct net_device *in,
			      const struct net_device *out, const char *func)
{
	if (debug_level >= 7)
		trace_printk(
			"[%s]: %s(iif=0x%x CB2=0x%x)-->%s (ppe_hash=0x%x) sport=0x%x reason=0x%x alg=0x%x from %s\n",
			__func__, in->name, skb_hnat_iface(skb),
			HNAT_SKB_CB2(skb)->magic, out->name, skb_hnat_entry(skb),
			skb_hnat_sport(skb), skb_hnat_reason(skb), skb_hnat_alg(skb),
			func);
}

static void post_routing_print(struct sk_buff *skb, const struct net_device *in,
			       const struct net_device *out, const char *func)
{
	if (debug_level >= 7)
		trace_printk(
			"[%s]: %s(iif=0x%x, CB2=0x%x)-->%s (ppe_hash=0x%x) sport=0x%x reason=0x%x alg=0x%x from %s\n",
			__func__, in->name, skb_hnat_iface(skb),
			HNAT_SKB_CB2(skb)->magic, out->name, skb_hnat_entry(skb),
			skb_hnat_sport(skb), skb_hnat_reason(skb), skb_hnat_alg(skb),
			func);
}

static inline void hnat_set_iif(const struct nf_hook_state *state,
				struct sk_buff *skb, int val)
{
	if (IS_WHNAT(state->in) && FROM_WED(skb)) {
		return;
	} else if (IS_LAN(state->in)) {
		skb_hnat_iface(skb) = FOE_MAGIC_GE_LAN;
	} else if (IS_LAN2(state->in)) {
		skb_hnat_iface(skb) = FOE_MAGIC_GE_LAN2;
	} else if (IS_PPD(state->in) || IS_RX_PPD(state->in)) {
		skb_hnat_iface(skb) = FOE_MAGIC_GE_PPD;
	} else if (IS_EXT(state->in)) {
		skb_hnat_iface(skb) = FOE_MAGIC_EXT;
	} else if (IS_WAN(state->in)) {
		skb_hnat_iface(skb) = FOE_MAGIC_GE_WAN;
	} else if (!IS_BR(state->in)) {
		if (state->in->netdev_ops->ndo_flow_offload_check) {
			skb_hnat_iface(skb) = FOE_MAGIC_GE_VIRTUAL;
		} else {
			skb_hnat_iface(skb) = FOE_INVALID;

			if (is_magic_tag_valid(skb) &&
			    IS_SPACE_AVAILABLE_HEAD(skb))
				memset(skb_hnat_info(skb), 0, FOE_INFO_LEN);
		}
	}
}

static inline void hnat_set_alg(const struct nf_hook_state *state,
				struct sk_buff *skb, int val)
{
	skb_hnat_alg(skb) = val;
}

static inline void hnat_set_head_frags(const struct nf_hook_state *state,
				       struct sk_buff *head_skb, int val,
				       void (*fn)(const struct nf_hook_state *state,
						  struct sk_buff *skb, int val))
{
	struct sk_buff *segs = skb_shinfo(head_skb)->frag_list;

	fn(state, head_skb, val);
	while (segs) {
		if (is_magic_tag_valid(segs) && !skb_shared(segs) && !skb_cloned(segs))
			fn(state, segs, val);
		segs = segs->next;
	}
}

static void ppe_fill_flow_lbl(struct foe_entry *entry, struct ipv6hdr *ip6h)
{
	entry->ipv4_dslite.flow_lbl[0] = ip6h->flow_lbl[2];
	entry->ipv4_dslite.flow_lbl[1] = ip6h->flow_lbl[1];
	entry->ipv4_dslite.flow_lbl[2] = ip6h->flow_lbl[0];
}

#if !(defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3))
static unsigned int do_hnat_mape_w2l_fast(struct sk_buff *skb, const struct net_device *in,
					  const char *func)
{
	struct ipv6hdr *ip6h = ipv6_hdr(skb);
	struct iphdr _iphdr;
	struct iphdr *iph;
	struct ethhdr *eth;

	/* WAN -> LAN/WLAN MapE. */
	if (mape_toggle && (ip6h->nexthdr == NEXTHDR_IPIP)) {
		iph = skb_header_pointer(skb, skb_network_offset(skb) + IPV6_HDR_LEN, sizeof(_iphdr), &_iphdr);
		if (unlikely(!iph))
			return -1;

		switch (iph->protocol) {
		case IPPROTO_UDP:
		case IPPROTO_TCP:
			break;
		default:
			return -1;
		}
		mape_w2l_v6h = *ip6h;

		/* Remove ipv6 header. */
		memcpy(skb->data + IPV6_HDR_LEN - ETH_HLEN,
		       skb->data - ETH_HLEN, ETH_HLEN);
		skb_pull(skb, IPV6_HDR_LEN - ETH_HLEN);
		skb_set_mac_header(skb, 0);
		skb_set_network_header(skb, ETH_HLEN);
		skb_set_transport_header(skb, ETH_HLEN + sizeof(_iphdr));

		eth = eth_hdr(skb);
		eth->h_proto = htons(ETH_P_IP);
		set_to_ppe(skb);

		skb->vlan_proto = htons(ETH_P_8021Q);
		skb->vlan_tci =
		(VLAN_CFI_MASK | (in->ifindex & VLAN_VID_MASK));

		skb->protocol = htons(ETH_P_IP);

		hnat_ppd_xmit(skb, READ_ONCE(hnat_priv->g_ppdev));

		return 0;
	}
	return -1;
}
#endif

/* A translation may replace the skb. Keep the originating port for
 * each PPE way, with zero reserved for an ineligible slot.
 */
u8 xlat_pending[MAX_PPE_NUM][DEF_ETRY_NUM];

static void mtk_464xlat_pre_process(struct sk_buff *skb)
{
	u32 hash = skb_hnat_entry(skb);
	u32 ppe = skb_hnat_ppe_id(skb);
	struct foe_entry *foe;
	u32 generation = READ_ONCE(hnat_priv->bind_generation);
	u8 pending = 0;

	if (!skb_hnat_is_hashed(skb) || ppe >= CFG_PPE_NUM)
		return;

	foe = &hnat_priv->foe_table_cpu[ppe][hash];
	if (foe->udib1.state == UNBIND && !skb_hnat_alg(skb) &&
	    skb_hnat_reason_ready_bind(skb)) {
		guard(spinlock_bh)(&hnat_priv->entry_lock);
		if (hnat_can_bind(generation))
			pending = skb_hnat_sport(skb) + 1;
		WRITE_ONCE(xlat_pending[ppe][hash], pending);
		return;
	}
	WRITE_ONCE(xlat_pending[ppe][hash], pending);
}

static int hnat_ipv6_addr_equal(u32 *foe_ipv6_ptr, const struct in6_addr *target)
{
	struct in6_addr foe_in6_addr;
	int i;

	for (i = 0; i < 4; i++)
		foe_in6_addr.s6_addr32[i] = htonl(foe_ipv6_ptr[i]);

	return ipv6_addr_equal(&foe_in6_addr, target);
}

/* Append a tag to hw_path as its innermost one */
static int hnat_hw_path_add_vlan(struct flow_offload_hw_path *hw_path,
				 __be16 proto, u16 tci)
{
	if (hw_path->num_vlans >= ARRAY_SIZE(hw_path->vlan_id))
		return -EPROTO;

	hw_path->vlan_id[hw_path->num_vlans] = tci;
	hw_path->vlan_proto[hw_path->num_vlans] = proto;
	hw_path->num_vlans++;

	return 0;
}

/* Check whether br_netfilter has currently pulled the @hlen byte @proto header
 * (802.1Q or PPPoE session) behind the MAC header. orig_proto stays set after
 * the header is pushed back, so the MAC header length is checked too.
 */
static bool hnat_brnf_pulled(const struct sk_buff *skb, __be16 proto, int hlen)
{
#if IS_ENABLED(CONFIG_BRIDGE_NETFILTER)
	int brnf_proto;

	if (proto == htons(ETH_P_8021Q))
		brnf_proto = BRNF_PROTO_8021Q;
	else if (proto == htons(ETH_P_PPP_SES))
		brnf_proto = BRNF_PROTO_PPPOE;
	else
		return false;

	return nf_bridge_info_exists(skb) &&
	       nf_bridge_info_get(skb)->orig_proto == brnf_proto &&
	       skb_mac_header_len(skb) == ETH_HLEN + hlen;
#else
	return false;
#endif
}

/* Append the skb's VLAN tags, outer to inner (hw-accel tag first), to @hw_path.
 * On success or -ENOENT, @encap_proto is the ethertype behind the tags and
 * @encap_offset its offset from the end of the MAC header. All output
 * arguments may be NULL.
 *
 * Return: 0 on success, -ENOENT if the skb has no MAC header, -EPROTO if the
 * tags are malformed or don't fit in @hw_path.
 */
static int hnat_get_vlan_tags(struct sk_buff *skb,
			      struct flow_offload_hw_path *hw_path,
			      __be16 *encap_proto, int *encap_offset)
{
	int parse_depth = VLAN_MAX_DEPTH;
	__be16 proto = skb->protocol;
	int base, ret = 0;
	int offset = 0;

	/* hw-accel tag is inner to the egress device tags already in hw_path */
	if (hw_path && skb_vlan_tag_present(skb) &&
	    hnat_hw_path_add_vlan(hw_path, skb->vlan_proto,
				  skb_vlan_tag_get(skb)))
		return -EPROTO;

	if (!skb_mac_header_was_set(skb) || skb_mac_header_len(skb) < ETH_HLEN) {
		ret = -ENOENT;
		goto out;
	}

	/* end of the MAC header, relative to skb->data */
	base = skb_mac_offset(skb) + ETH_HLEN;

	/* an in-band tag pulled by br_netfilter is still behind the MAC header */
	if (hnat_brnf_pulled(skb, htons(ETH_P_8021Q), VLAN_HLEN))
		proto = htons(ETH_P_8021Q);

	/* in-band VLAN tags */
	while (eth_type_vlan(proto)) {
		struct vlan_hdr _vhdr, *vhdr;

		if (!--parse_depth)
			return -EPROTO;

		vhdr = skb_header_pointer(skb, base + offset, sizeof(_vhdr),
					  &_vhdr);
		if (!vhdr)
			return -EPROTO;

		if (hw_path &&
		    hnat_hw_path_add_vlan(hw_path, proto, ntohs(vhdr->h_vlan_TCI)))
			return -EPROTO;

		proto = vhdr->h_vlan_encapsulated_proto;
		offset += VLAN_HLEN;
	}

out:
	if (encap_proto)
		*encap_proto = proto;
	if (encap_offset)
		*encap_offset = offset;

	return ret;
}

static int hnat_get_hdr_protocol(struct sk_buff *skb, u16 *h_offset,
				 struct flow_offload_hw_path *hw_path)
{
	bool dev_pppoe = hw_path && (hw_path->flags & BIT(DEV_PATH_PPPOE));
	unsigned int available;
	int offset, ret, start;
	int pulled = 0;
	int ppp_len = -1;
	__be16 proto;

	if (dev_pppoe && (!hw_path->pppoe_sid || hw_path->pppoe_sid == 0xffff))
		return -EPROTO;

	ret = hnat_get_vlan_tags(skb, hw_path, &proto, &offset);
	if (ret == -ENOENT) {
		/* No ethernet header: skb->protocol is already the L3 protocol */
		if (proto != htons(ETH_P_IP) && proto != htons(ETH_P_IPV6))
			return -EPROTO;
		goto check_l3;
	}
	if (ret)
		return ret;

	if (proto == htons(ETH_P_PPP_DISC))
		return -EPROTO;

	/* Bytes br_netfilter pulled in front of the network header. It pulls a
	 * PPPoE session header only when no in-band tag precedes it.
	 */
	if (hnat_brnf_pulled(skb, htons(ETH_P_8021Q), VLAN_HLEN)) {
		pulled = VLAN_HLEN;
	} else if (hnat_brnf_pulled(skb, htons(ETH_P_PPP_SES), PPPOE_SES_HLEN)) {
		proto = htons(ETH_P_PPP_SES);
		pulled = PPPOE_SES_HLEN;
	}

	/* bridged PPPoE */
	if (proto == htons(ETH_P_PPP_SES)) {
		struct {
			struct pppoe_hdr hdr;
			__be16 proto;
		} _ph, *ph;

		/* A PPP netdev adds its session after the postrouting hook.
		 * A second in-band session cannot share the one PPE SID.
		 */
		if (dev_pppoe)
			return -EPROTO;

		ph = skb_header_pointer(skb, skb_mac_offset(skb) + ETH_HLEN + offset,
					sizeof(_ph), &_ph);
		if (!ph || ph->hdr.ver != 1 || ph->hdr.type != 1 || ph->hdr.code ||
		    !ph->hdr.sid || ph->hdr.sid == htons(0xffff))
			return -EPROTO;
		ppp_len = ntohs(ph->hdr.length) - (int)sizeof(ph->proto);
		if (ppp_len <= 0)
			return -EPROTO;

		/* Record PPPoE session for binding */
		if (hw_path) {
			hw_path->flags |= BIT(DEV_PATH_PPPOE);
			hw_path->pppoe_sid = ntohs(ph->hdr.sid);
		}

		proto = ph->proto;
		offset += PPPOE_SES_HLEN;

		if (proto == htons(PPP_IP))
			proto = htons(ETH_P_IP);
		else if (proto == htons(PPP_IPV6))
			proto = htons(ETH_P_IPV6);
		else
			return -EPROTO;
	}

check_l3:
	/* The bind and DSCP paths dereference the linear IP header. Leave
	 * split headers in software without moving skb data under callers.
	 */
	if (offset < pulled)
		return -EPROTO;
	*h_offset = offset - pulled;
	start = skb_network_offset(skb) + *h_offset;
	if (start < 0 || start > skb_headlen(skb))
		return -EPROTO;
	available = skb->len - start;
	if (ppp_len >= 0) {
		if (ppp_len > available)
			return -EPROTO;
		available = ppp_len;
	}

	if (proto == htons(ETH_P_IP)) {
		const struct iphdr *ip = (const void *)(skb->data + start);

		if (skb_headlen(skb) - start < sizeof(*ip) || ip->version != 4 ||
		    ip->ihl < 5 || ip->ihl * 4 > skb_headlen(skb) - start ||
		    ntohs(ip->tot_len) < ip->ihl * 4 ||
		    ntohs(ip->tot_len) > available)
			return -EPROTO;
	} else if (proto == htons(ETH_P_IPV6)) {
		const struct ipv6hdr *ip6 = (const void *)(skb->data + start);

		/* Zero length can also mean a jumbogram. Leave it in software. */
		if (skb_headlen(skb) - start < sizeof(*ip6) || ip6->version != 6 ||
		    !ip6->payload_len || sizeof(*ip6) + ntohs(ip6->payload_len) > available)
			return -EPROTO;
	}

	return ntohs(proto);
}

static bool hnat_prot_3t_support(const struct hnat_prot_3t_cfg *prot_3t,
				 u16 chk, u8 protocol)
{
	bool prot_chk = false;
	int i;

	if (!prot_3t)
		return false;

	for (i = 0; i < prot_3t->num; i++) {
		if ((chk & BIT(i)) && protocol == prot_3t->proto[i]) {
			prot_chk = true;
			break;
		}
	}

	/* whitelist: offload if matched; blacklist: offload if NOT matched */
	return prot_3t->blist != prot_chk;
}

static unsigned int is_ppe_support_type(struct sk_buff *skb)
{
	struct hnat_prot_3t_cfg *prot_3t = NULL;
	struct ethhdr *eth = NULL;
	struct iphdr *iph = NULL;
	struct ipv6hdr *ip6h = NULL;
	struct iphdr _iphdr;
	u16 h_proto, h_offset = 0;
	int ret;

	if (unlikely(!skb))
		return 0;

	if (!is_magic_tag_valid(skb))
		return 0;

	if (skb_mac_header_was_set(skb) && (skb_mac_header_len(skb) >= ETH_HLEN)) {
		eth = eth_hdr(skb);
		if (is_broadcast_ether_addr(eth->h_dest) ||
			(!mcast_hook_toggle && is_multicast_ether_addr(eth->h_dest)))
			return 0;
	}

	if (unlikely(skb_hnat_ppe(skb) >= CFG_PPE_NUM))
		return 0;
	prot_3t = &hnat_priv->prot_3t[skb_hnat_ppe(skb)];

	/* malformed or too deeply tagged packets must not hit the l2br default */
	ret = hnat_get_hdr_protocol(skb, &h_offset, NULL);
	if (ret < 0)
		return 0;
	h_proto = ret;

	switch (h_proto) {
	case ETH_P_IP:
		iph = (struct iphdr *)(skb_network_header(skb) + h_offset);

		/* check if the packet is multicast */
		if (!mcast_hook_toggle && ipv4_is_multicast(iph->daddr))
			return 0;

		if (mtk_tnl_decap_offloadable && mtk_tnl_decap_offloadable(skb)) {
			/* tunnel protocol is offloadable */
			skb_hnat_set_is_decap(skb, 1);
			return 1;
		} else if ((iph->protocol == IPPROTO_TCP) ||
			   (iph->protocol == IPPROTO_UDP) ||
			   (iph->protocol == IPPROTO_IPV6)) {
			/* do not accelerate non tcp/udp traffic */
			return 1;
		}

		/* check if protocol supported by PPE 3-tuple */
		if (hnat_prot_3t_support(prot_3t, prot_3t->ipv4_chk,
					 iph->protocol))
			return 1;

		break;
	case ETH_P_IPV6:
		ip6h = (struct ipv6hdr *)(skb_network_header(skb) + h_offset);

		/* check if the packet is multicast */
		if (!mcast_hook_toggle && ip6h->daddr.s6_addr[0] == 0xff)
			return 0;

		if ((ip6h->nexthdr == NEXTHDR_TCP) ||
		    (ip6h->nexthdr == NEXTHDR_UDP)) {
			return 1;
		} else if (ip6h->nexthdr == NEXTHDR_IPIP) {
			iph = skb_header_pointer(skb, skb_network_offset(skb) + h_offset + IPV6_HDR_LEN,
						 sizeof(_iphdr), &_iphdr);
			if (unlikely(!iph))
				return 0;

			if ((iph->protocol == IPPROTO_TCP) ||
			    (iph->protocol == IPPROTO_UDP)) {
				return 1;
			}

		}

		/* check if protocol supported by PPE 3-tuple */
		if (hnat_prot_3t_support(prot_3t, prot_3t->ipv6_chk,
					 ip6h->nexthdr))
			return 1;

		break;
	default:
		if (l2br_toggle == 1)
			return 1;
		break;
	}

	return 0;
}

static void mtk_hnat_update_acct_ifindex(struct sk_buff *skb,
					 bool is_ingress)
{
	struct hnat_accounting *acct;
	struct foe_entry *entry;

	if (!skb->dev || netif_is_bridge_master(skb->dev))
		return;

	if (!skb_hnat_is_hashed(skb) || skb_hnat_ppe(skb) >= CFG_PPE_NUM)
		return;

	entry = &hnat_priv->foe_table_cpu[skb_hnat_ppe(skb)][skb_hnat_entry(skb)];
	acct = &hnat_priv->acct[skb_hnat_ppe(skb)][skb_hnat_entry(skb)];

	/* save iface index for virtual device counter update */
	if (entry_hnat_is_bound(entry))
		cmpxchg(is_ingress ? &acct->iif : &acct->oif, 0, skb->dev->ifindex);
}

static bool hnat_prepare_ext_skb(struct sk_buff *skb)
{
	struct net_device *rx = READ_ONCE(g_rx_ppdev);

	if (!rx || !netif_running(rx) || skb_shared(skb) || skb_shinfo(skb)->frag_list)
		return false;

	/* A recirculated skb already has a valid PPE descriptor. */
	if (is_from_extge(skb))
		return is_magic_tag_valid(skb) && !skb_cloned(skb);

	if (skb_cow(skb, FOE_INFO_LEN + ETH_HLEN + VLAN_HLEN))
		return false;
	memset(skb->head, 0, FOE_INFO_LEN);
	skb_hnat_magic_tag(skb) = HNAT_MAGIC_TAG;
	return true;
}

static unsigned int
mtk_hnat_ipv6_nf_pre_routing(void *priv, struct sk_buff *skb,
			     const struct nf_hook_state *state)
{
	if (!skb)
		goto drop;

	if (unlikely(!IS_WHNAT(state->in) && IS_EXT(state->in))) {
		if (!hnat_prepare_ext_skb(skb))
			return NF_ACCEPT;
	}

	if (!is_magic_tag_valid(skb))
		return NF_ACCEPT;

	if (!is_ppe_support_type(skb)) {
		hnat_set_head_frags(state, skb, 1, hnat_set_alg);
		return NF_ACCEPT;
	}

	hnat_set_head_frags(state, skb, -1, hnat_set_iif);

	pre_routing_print(skb, state->in, state->out, __func__);

	/* packets from external devices -> xxx ,step 1 , learning stage & bound stage*/
	if (do_ext2ge_fast_try(state->in, skb)) {
		if (!do_hnat_ext_to_ge(skb, state->in, __func__))
			return NF_STOLEN;
		return NF_ACCEPT;
	}

	/* packets form ge -> external device
	 * For standalone wan interface
	 */
	if (do_ge2ext_fast(state->in, skb)) {
		if (!do_hnat_ge_to_ext(skb, __func__))
			return NF_STOLEN;
		goto drop;
	}


#if !(defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3))
	/* MapE need remove ipv6 header and pingpong. */
	if (do_mape_w2l_fast(state->in, skb)) {
		if (!do_hnat_mape_w2l_fast(skb, state->in, __func__))
			return NF_STOLEN;
		else
			return NF_ACCEPT;
	}

	if (is_from_mape(skb))
		clr_from_extge(skb);
#endif
	if (xlat_toggle)
		mtk_464xlat_pre_process(skb);

	/* save input iface index for virtual device counter update */
	if (skb_hnat_reason(skb) == HIT_BIND_KEEPALIVE_DUP_OLD_HDR &&
	    hnat_priv->data->per_flow_accounting)
		mtk_hnat_update_acct_ifindex(skb, true);

	return NF_ACCEPT;
drop:
	if (skb && (debug_level >= 7))
		printk_ratelimited(KERN_WARNING
				   "%s:drop (in_dev=%s, iif=0x%x, CB2=0x%x, ppe_hash=0x%x,\n"
				   "sport=0x%x, reason=0x%x, alg=0x%x)\n",
				   __func__, state->in->name, skb_hnat_iface(skb),
				   HNAT_SKB_CB2(skb)->magic, skb_hnat_entry(skb),
				   skb_hnat_sport(skb), skb_hnat_reason(skb),
				   skb_hnat_alg(skb));

	return NF_DROP;
}

bool is_dev_speed_under(const struct net_device *dev, u32 speed)
{
	int link_speed = mtk_dev_link_speed(hnat_priv->eth,
					   (struct net_device *)dev);

	return link_speed > 0 && link_speed <= speed;
}

static inline bool mtk_tnl_foe_valid(struct sk_buff *skb)
{
	struct foe_entry entry = { 0 };
	struct tcpudphdr *pptr, _ports;
	struct iphdr *iph;

	if (!skb_hnat_is_hashed(skb) || skb_hnat_ppe(skb) >= CFG_PPE_NUM)
		return false;

	iph = ip_hdr(skb);
	if (iph->version != IPVERSION_V4 ||
	    (iph->protocol != IPPROTO_UDP &&
	     iph->protocol != IPPROTO_TCP))
		return false;

	memcpy(&entry,
	       &hnat_priv->foe_table_cpu[skb_hnat_ppe(skb)][skb_hnat_entry(skb)],
	       sizeof(entry));

	if (!IS_IPV4_HNAPT(&entry) || entry.bfib1.state != UNBIND)
		return false;

	pptr = skb_header_pointer(skb, skb_network_offset(skb) + iph->ihl * 4, sizeof(_ports), &_ports);
	if (unlikely(!pptr))
		return false;

	return entry.ipv4_hnapt.sip == ntohl(iph->saddr) &&
	       entry.ipv4_hnapt.dip == ntohl(iph->daddr) &&
	       entry.ipv4_hnapt.sport == ntohs(pptr->src) &&
	       entry.ipv4_hnapt.dport == ntohs(pptr->dst) &&
	       entry.bfib1.udp == (iph->protocol == IPPROTO_UDP);
}

static unsigned int
mtk_hnat_ipv4_nf_pre_routing(void *priv, struct sk_buff *skb,
			     const struct nf_hook_state *state)
{
	struct flow_offload_hw_path hw_path = { 0 };

	if (!skb)
		goto drop;

	if (unlikely(!IS_WHNAT(state->in) && IS_EXT(state->in))) {
		if (!hnat_prepare_ext_skb(skb))
			return NF_ACCEPT;
	}

	if (!is_magic_tag_valid(skb))
		return NF_ACCEPT;

	if (!is_ppe_support_type(skb)) {
		hnat_set_head_frags(state, skb, 1, hnat_set_alg);
		return NF_ACCEPT;
	}

	hnat_set_head_frags(state, skb, -1, hnat_set_iif);

	hw_path.dev = skb->dev;
	hw_path.virt_dev = skb->dev;

	if (skb_hnat_tops(skb) &&
	    skb_hnat_is_decap(skb) &&
	    is_magic_tag_valid(skb) &&
	    skb_hnat_iface(skb) == FOE_MAGIC_GE_VIRTUAL &&
	    mtk_tnl_decap_offload &&
	    !mtk_tnl_decap_offload(skb) &&
	    !mtk_tnl_foe_valid(skb)) {
		hnat_set_head_frags(state, skb, 1, hnat_set_alg);
		return NF_ACCEPT;
	}

	/*
	 * Avoid mistakenly binding of outer IP, ports in SW L2TP decap flow.
	 * In pre-routing, if dev is virtual iface, TOPS module is not loaded,
	 * and it's L2TP flow, then do not bind.
	 */
	if (skb_hnat_iface(skb) == FOE_MAGIC_GE_VIRTUAL &&
	    skb->dev->netdev_ops->ndo_flow_offload_check &&
	    !mtk_tnl_decap_offload) {
		skb->dev->netdev_ops->ndo_flow_offload_check(&hw_path);

		if (hw_path.flags & BIT(DEV_PATH_TNL))
			skb_hnat_alg(skb) = 1;
	}

	pre_routing_print(skb, state->in, state->out, __func__);

	/* packets from external devices -> xxx ,step 1 , learning stage & bound stage*/
	if (do_ext2ge_fast_try(state->in, skb)) {
		if (!do_hnat_ext_to_ge(skb, state->in, __func__))
			return NF_STOLEN;
		return NF_ACCEPT;
	}

	/* packets form ge -> external device
	 * For standalone wan interface
	 */
	if (do_ge2ext_fast(state->in, skb)) {
		if (!do_hnat_ge_to_ext(skb, __func__))
			return NF_STOLEN;
		goto drop;
	}
	if (xlat_toggle)
		mtk_464xlat_pre_process(skb);

	/* save input iface index for virtual device counter update */
	if (skb_hnat_reason(skb) == HIT_BIND_KEEPALIVE_DUP_OLD_HDR &&
	    hnat_priv->data->per_flow_accounting)
		mtk_hnat_update_acct_ifindex(skb, true);

	return NF_ACCEPT;
drop:
	if (skb && (debug_level >= 7))
		printk_ratelimited(KERN_WARNING
				   "%s:drop (in_dev=%s, iif=0x%x, CB2=0x%x, ppe_hash=0x%x,\n"
				   "sport=0x%x, reason=0x%x, alg=0x%x)\n",
				   __func__, state->in->name, skb_hnat_iface(skb),
				   HNAT_SKB_CB2(skb)->magic, skb_hnat_entry(skb),
				   skb_hnat_sport(skb), skb_hnat_reason(skb),
				   skb_hnat_alg(skb));

	return NF_DROP;
}

/* In rule mode, bind a bridged PPPoE session only if it matches a rule. */
static bool hnat_pppoe_bridge_allowed(struct sk_buff *skb, u16 sid)
{
	struct pppoe_br_rule rule = { .type = ETH_P_PPP_SES, .sid = sid };
	struct net_device *in;

	if (!READ_ONCE(pppoe_br_rule_mode))
		return true;

	in = dev_get_by_index_rcu(dev_net(skb->dev), skb->skb_iif);
	if (!in)
		return false;

	if (!netif_is_bridge_port(in))
		return true;

	ether_addr_copy(rule.smac, eth_hdr(skb)->h_source);
	ether_addr_copy(rule.dmac, eth_hdr(skb)->h_dest);
	strscpy(rule.rx_dev, in->name, sizeof(rule.rx_dev));

	if (pppoe_br_rule_exist(&rule))
		return true;

	if (debug_level >= 7)
		printk_ratelimited(KERN_WARNING
				   "Skip HNAT bind, no matching rule: SMAC=%pM => DMAC=%pM | rx_dev:%s | SID=0x%04x\n",
				   rule.smac, rule.dmac, rule.rx_dev, rule.sid);

	return false;
}

static unsigned int
mtk_hnat_br_nf_local_in(void *priv, struct sk_buff *skb,
			const struct nf_hook_state *state)
{
	struct vlan_ethhdr *veth;

	if (!skb)
		goto drop;

	if (unlikely(!IS_WHNAT(state->in) && IS_EXT(state->in))) {
		if (!hnat_prepare_ext_skb(skb))
			return NF_ACCEPT;
	}

	if (!is_magic_tag_valid(skb))
		return NF_ACCEPT;

	if (IS_HQOS_MODE && hnat_priv->data->whnat) {
		veth = (struct vlan_ethhdr *)skb_mac_header(skb);

		if (eth_hdr(skb)->h_proto == HQOS_MAGIC_TAG) {
			skb_hnat_entry(skb) = ntohs(veth->h_vlan_TCI) & 0x3fff;
			skb_hnat_reason(skb) = HIT_BIND_FORCE_TO_CPU;
		}
	}

	if (!HAS_HQOS_MAGIC_TAG(skb) && !is_ppe_support_type(skb)) {
		hnat_set_head_frags(state, skb, 1, hnat_set_alg);
		return NF_ACCEPT;
	}

	hnat_set_head_frags(state, skb, -1, hnat_set_iif);

	if (skb_hnat_tops(skb) &&
	    skb_hnat_is_decap(skb) &&
	    is_magic_tag_valid(skb) &&
	    skb_hnat_iface(skb) == FOE_MAGIC_GE_VIRTUAL &&
	    mtk_tnl_decap_offload &&
	    !mtk_tnl_decap_offload(skb) &&
	    !mtk_tnl_foe_valid(skb)) {
		hnat_set_head_frags(state, skb, 1, hnat_set_alg);
		return NF_ACCEPT;
	}

	pre_routing_print(skb, state->in, state->out, __func__);

	if (unlikely(debug_level >= 7)) {
		hnat_cpu_reason_cnt(skb);
		if (skb_hnat_reason(skb) == dbg_cpu_reason)
			foe_dump_pkt(skb);
	}

	/* packets from external devices -> xxx ,step 1 , learning stage & bound stage*/
	if ((skb_hnat_iface(skb) == FOE_MAGIC_EXT) && !is_from_extge(skb) &&
	    !is_multicast_ether_addr(eth_hdr(skb)->h_dest)) {
		if (!do_hnat_ext_to_ge(skb, state->in, __func__))
			return NF_STOLEN;
		return NF_ACCEPT;
	}

	if (hnat_priv->data->whnat) {
		if (skb_hnat_iface(skb) == FOE_MAGIC_EXT)
			clr_from_extge(skb);

		/* packets from external devices -> xxx ,step 2, learning stage */
		if (do_ext2ge_fast_learn(state->in, skb) && (!qos_toggle ||
		    (qos_toggle && eth_hdr(skb)->h_proto != HQOS_MAGIC_TAG))) {
			if (!do_hnat_ext_to_ge2(skb, __func__))
				return NF_STOLEN;
			goto drop;
		}

		/* packets form ge -> external device */
		if (do_ge2ext_fast(state->in, skb)) {
			if (!do_hnat_ge_to_ext(skb, __func__))
				return NF_STOLEN;
			goto drop;
		}
	}

#if !(defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3))
	/* MapE need remove ipv6 header and pingpong. (bridge mode) */
	if (do_mape_w2l_fast(state->in, skb)) {
		if (!do_hnat_mape_w2l_fast(skb, state->in, __func__))
			return NF_STOLEN;
		else
			return NF_ACCEPT;
	}
#endif

	/* save input iface index for virtual device counter update */
	if (skb_hnat_reason(skb) == HIT_BIND_KEEPALIVE_DUP_OLD_HDR &&
	    hnat_priv->data->per_flow_accounting)
		mtk_hnat_update_acct_ifindex(skb, true);

	return NF_ACCEPT;
drop:
	if (skb && (debug_level >= 7))
		printk_ratelimited(KERN_WARNING
				   "%s:drop (in_dev=%s, iif=0x%x, CB2=0x%x, ppe_hash=0x%x,\n"
				   "sport=0x%x, reason=0x%x, alg=0x%x)\n",
				   __func__, state->in->name, skb_hnat_iface(skb),
				   HNAT_SKB_CB2(skb)->magic, skb_hnat_entry(skb),
				   skb_hnat_sport(skb), skb_hnat_reason(skb),
				   skb_hnat_alg(skb));

	return NF_DROP;
}

static int hnat_ipv6_get_nexthop(struct sk_buff *skb,
				 const struct net_device *out,
				 struct flow_offload_hw_path *hw_path)
{
	const struct in6_addr *ipv6_nexthop;
	struct neighbour *neigh = NULL;
	struct dst_entry *dst = skb_dst(skb);

	if (!dst)
		return 0;

	if (hw_path->flags & BIT(DEV_PATH_PPPOE))
		return 0;

	if (!skb_hnat_cdrt(skb) && dst && dst_xfrm(dst))
		return 0;

	rcu_read_lock_bh();
	ipv6_nexthop =
		rt6_nexthop((struct rt6_info *)dst, &ipv6_hdr(skb)->daddr);
	neigh = __ipv6_neigh_lookup_noref(dst->dev, ipv6_nexthop);
	if (unlikely(!neigh)) {
		dev_notice(hnat_priv->dev, "%s:No neigh (daddr=%pI6)\n", __func__,
			   &ipv6_hdr(skb)->daddr);
		rcu_read_unlock_bh();
		return -1;
	}

	/* why do we get all zero ethernet address ? */
	if (!is_valid_ether_addr(neigh->ha)) {
		rcu_read_unlock_bh();
		return -1;
	}

	ether_addr_copy(hw_path->eth_dest, neigh->ha);
	ether_addr_copy(hw_path->eth_src, out->dev_addr);

	rcu_read_unlock_bh();

	return 0;
}

static int hnat_ipv4_get_nexthop(struct sk_buff *skb,
				 const struct net_device *out,
				 struct flow_offload_hw_path *hw_path)
{
	u32 nexthop;
	struct neighbour *neigh;
	struct dst_entry *dst = skb_dst(skb);
	struct rtable *rt = (struct rtable *)dst;
	struct net_device *dev = (__force struct net_device *)out;

	if (hw_path->flags & BIT(DEV_PATH_PPPOE))
		return 0;

	if (!skb_hnat_cdrt(skb) && dst && dst_xfrm(dst))
		return 0;

	rcu_read_lock_bh();
	nexthop = (__force u32)rt_nexthop(rt, ip_hdr(skb)->daddr);
	neigh = __ipv4_neigh_lookup_noref(dev, nexthop);
	if (unlikely(!neigh)) {
		dev_notice(hnat_priv->dev, "%s:No neigh (daddr=%pI4)\n", __func__,
			   &ip_hdr(skb)->daddr);
		rcu_read_unlock_bh();
		return -1;
	}

	/* why do we get all zero ethernet address ? */
	if (!is_valid_ether_addr(neigh->ha)) {
		rcu_read_unlock_bh();
		return -1;
	}

	memcpy(hw_path->eth_dest, neigh->ha, ETH_ALEN);
	memcpy(hw_path->eth_src, out->dev_addr, ETH_ALEN);

	rcu_read_unlock_bh();

	return 0;
}

static u16 ppe_get_chkbase(struct iphdr *iph)
{
	u16 org_chksum = ntohs(iph->check);
	u16 org_tot_len = ntohs(iph->tot_len);
	u16 org_id = ntohs(iph->id);
	u8 org_dscp_ecn = iph->tos;
	u16 chksum_tmp, tot_len_tmp, id_tmp, dscp_ecn_tmp;
	u32 tmp = 0;
	u16 chksum_base = 0;

	chksum_tmp = ~(org_chksum);
	tot_len_tmp = ~(org_tot_len);
	id_tmp = ~(org_id);
	if (hnat_priv->data->version > MTK_HNAT_V2) {
		dscp_ecn_tmp = ~(org_dscp_ecn);
		tmp = chksum_tmp + tot_len_tmp + id_tmp + dscp_ecn_tmp;
	} else {
		tmp = chksum_tmp + tot_len_tmp + id_tmp;
	}
	tmp = ((tmp >> 16) & 0x7) + (tmp & 0xFFFF);
	tmp = ((tmp >> 16) & 0x7) + (tmp & 0xFFFF);
	chksum_base = tmp & 0xFFFF;

	return chksum_base;
}

static int hnat_fill_entry_vlans(struct foe_entry *entry,
				 struct flow_offload_hw_path *hw_path)
{
	u16 *vlan1, *vlan2, *sp_tag;
	unsigned int num_vlans;

	if (!hw_path || hw_path->num_vlans > ARRAY_SIZE(hw_path->vlan_id))
		return -EINVAL;

	if (hnat_entry_vlan_fields(entry, &vlan1, &vlan2, &sp_tag))
		return -EINVAL;

	num_vlans = hw_path->num_vlans;
	/* outer tag in vlan1, inner in vlan2, clear the unused ones */
	*vlan1 = num_vlans > 0 ? hw_path->vlan_id[0] : 0;
	*vlan2 = num_vlans > 1 ? hw_path->vlan_id[1] : 0;

	entry->bfib1.vlan_layer = num_vlans;
	if (!num_vlans)
		return 0;

	/* sp_tag = outer TPID (802.1Q/802.1ad); QinQ inner must be 802.1Q */
	if (!eth_type_vlan(hw_path->vlan_proto[0]) ||
	    (num_vlans == 2 && hw_path->vlan_proto[1] != htons(ETH_P_8021Q)))
		return -EINVAL;

	*sp_tag = ntohs(hw_path->vlan_proto[0]);

	return 0;
}

static struct foe_entry ppe_fill_L2_info(struct foe_entry entry,
					 struct flow_offload_hw_path *hw_path)
{
	switch ((int)entry.bfib1.pkt_type) {
	case L2_BRIDGE:
		entry.l2_bridge.new_dmac_hi = get_unaligned_be32(hw_path->eth_dest);
		entry.l2_bridge.new_dmac_lo = get_unaligned_be16(hw_path->eth_dest + 4);
		entry.l2_bridge.new_smac_hi = get_unaligned_be32(hw_path->eth_src);
		entry.l2_bridge.new_smac_lo = get_unaligned_be16(hw_path->eth_src + 4);
		break;
	case IPV4_HNAPT:
	case IPV4_HNAT:
		entry.ipv4_hnapt.dmac_hi = get_unaligned_be32(hw_path->eth_dest);
		entry.ipv4_hnapt.dmac_lo = get_unaligned_be16(hw_path->eth_dest + 4);
		entry.ipv4_hnapt.smac_hi = get_unaligned_be32(hw_path->eth_src);
		entry.ipv4_hnapt.smac_lo = get_unaligned_be16(hw_path->eth_src + 4);
		entry.ipv4_hnapt.pppoe_id = hw_path->pppoe_sid;
		break;
	case IPV4_DSLITE:
	case IPV4_MAP_E:
	case IPV6_6RD:
	case IPV6_5T_ROUTE:
	case IPV6_3T_ROUTE:
	case IPV6_HNAPT:
	case IPV6_HNAT:
		entry.ipv6_5t_route.dmac_hi = get_unaligned_be32(hw_path->eth_dest);
		entry.ipv6_5t_route.dmac_lo = get_unaligned_be16(hw_path->eth_dest + 4);
		entry.ipv6_5t_route.smac_hi = get_unaligned_be32(hw_path->eth_src);
		entry.ipv6_5t_route.smac_lo = get_unaligned_be16(hw_path->eth_src + 4);
		entry.ipv6_5t_route.pppoe_id = hw_path->pppoe_sid;
		break;
	}
	return entry;
}

static bool hnat_is_hw_path_bridging(struct flow_offload_hw_path *hw_path)
{
	struct net_device *dev = hw_path->virt_dev;
	struct net_device *br_dev;
	bool ret = false;

	/* Only check for devices that are bridge slave ports */
	if (dev && netif_is_bridge_port(dev)) {
		rcu_read_lock_bh();
		/* Verify the upper device is indeed a bridge master */
		br_dev = netdev_master_upper_dev_get_rcu(dev);
		if (br_dev && netif_is_bridge_master(br_dev)) {
			/* Not from the bridge master nor the port itself -> bridged frame */
			if (!ether_addr_equal(hw_path->eth_src, br_dev->dev_addr) &&
			    !ether_addr_equal(hw_path->eth_src, dev->dev_addr))
				ret = true;
		}
		rcu_read_unlock_bh();
	}

	return ret;
}

static struct foe_entry ppe_fill_info_blk(struct foe_entry entry,
					  struct flow_offload_hw_path *hw_path)
{
	entry.bfib1.psn = (hw_path->flags & BIT(DEV_PATH_PPPOE)) ? 1 : 0;
	/* after enabled IS_SP_TAG_EN in NETSYS_V3, info1.vpm becomes IS_SP_TAG flag control */
	entry.bfib1.vpm = 0;
	entry.bfib1.cah = 1;
	entry.bfib1.sta = 0;
	/* TTL should not be decremented in bridge layer forward */
	entry.bfib1.ttl = hnat_is_hw_path_bridging(hw_path) ? 0 : 1;

	switch ((int)entry.bfib1.pkt_type) {
	case L2_BRIDGE:
		if (mcast_hook_toggle &&
		    is_multicast_ether_addr(&hw_path->eth_dest[0]))
			entry.l2_bridge.iblk2.mcast = 1;
		else
			entry.l2_bridge.iblk2.mcast = 0;

		entry.l2_bridge.iblk2.port_ag = 0xf;
		break;
	case IPV4_HNAPT:
	case IPV4_HNAT:
		if (mcast_hook_toggle &&
		    is_multicast_ether_addr(&hw_path->eth_dest[0])) {
			if (hnat_priv->data->version == MTK_HNAT_V1_3) {
				entry.bfib1.sta = 1;
				entry.ipv4_hnapt.m_timestamp = foe_timestamp(hnat_priv, true);
			}
		} else {
			entry.ipv4_hnapt.iblk2.mcast = 0;
		}
#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
		entry.ipv4_hnapt.iblk2.port_ag = 0xf;
#else
		entry.ipv4_hnapt.iblk2.port_ag = 0x3f;
#endif
		break;
	case IPV4_DSLITE:
	case IPV4_MAP_E:
	case IPV6_6RD:
	case IPV6_5T_ROUTE:
	case IPV6_3T_ROUTE:
	case IPV6_HNAPT:
	case IPV6_HNAT:
		if (mcast_hook_toggle &&
		    is_multicast_ether_addr(&hw_path->eth_dest[0])) {
			if (hnat_priv->data->version == MTK_HNAT_V1_3) {
				entry.bfib1.sta = 1;
				entry.ipv4_hnapt.m_timestamp = foe_timestamp(hnat_priv, true);
			}
		} else {
			entry.ipv6_5t_route.iblk2.mcast = 0;
		}

#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
		entry.ipv6_5t_route.iblk2.port_ag = 0xf;
#else
		entry.ipv6_5t_route.iblk2.port_ag = 0x3f;
#endif
		break;
	}
	return entry;
}

static inline void hnat_get_filled_unbind_entry(struct sk_buff *skb,
						struct foe_entry *entry)
{
	if (unlikely(!skb || !entry))
		return;

	memcpy(entry,
	       &hnat_priv->foe_table_cpu[skb_hnat_ppe(skb)][skb_hnat_entry(skb)],
	       sizeof(*entry));

#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
	entry->bfib1.mc = 0;
#endif /* defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3) */
	entry->bfib1.ka = 0;
	entry->bfib1.vlan_layer = 0;
	entry->bfib1.psn = 0;
	entry->bfib1.vpm = 0;
	entry->bfib1.ps = 0;
}

/*
 * check offload engine data is prepared
 * return 0 for packets not related to offload engine
 * return positive value for offload engine prepared data done
 * return negative value for data is still constructing
 */
static inline int hnat_offload_engine_done(struct sk_buff *skb,
					   struct flow_offload_hw_path *hw_path)
{
	struct dst_entry *dst = skb_dst(skb);

	if ((skb_hnat_tops(skb) && !(hw_path->flags & BIT(DEV_PATH_TNL)))) {
		if (!tnl_toggle)
			return -1;

		/* tunnel encap'ed */
		if (dst && dst_xfrm(dst))
			/*
			 * skb not ready to bind since it is still needs
			 * to be encrypted
			 */
			return -1;

		/* nothing need to be done further for this skb */
		return 1;
	}

	/* no need for tunnel encapsulation or crypto encryption */
	return 0;
}

static inline void hnat_fill_offload_engine_entry(struct sk_buff *skb,
						  struct foe_entry *entry,
						  const struct net_device *dev)
{
#if defined(CONFIG_MEDIATEK_NETSYS_V3)
	if (!tnl_toggle)
		return;

	if (skb_hnat_tops(skb) && skb_hnat_is_encap(skb)) {
		/*
		 * if skb_hnat_tops(skb) is setup for encapsulation,
		 * we fill in hnat tport and tops_entry for tunnel encapsulation
		 * offloading
		 */
		if (IS_IPV4_GRP(entry)) {
			if (skb_hnat_cdrt(skb) && skb_hnat_is_encrypt(skb)) {
				entry->ipv4_hnapt.tport_id = NR_TDMA_EIP197_QDMA_TPORT;
				entry->ipv4_hnapt.cdrt_id = skb_hnat_cdrt(skb);
			} else
				entry->ipv4_hnapt.tport_id = NR_TDMA_QDMA_TPORT;
			entry->ipv4_hnapt.tops_entry = skb_hnat_tops(skb);
		} else {
			if (skb_hnat_cdrt(skb) && skb_hnat_is_encrypt(skb)) {
				entry->ipv6_5t_route.tport_id = NR_TDMA_EIP197_QDMA_TPORT;
				entry->ipv6_5t_route.cdrt_id = skb_hnat_cdrt(skb);
			} else
				entry->ipv6_5t_route.tport_id = NR_TDMA_QDMA_TPORT;
			entry->ipv6_5t_route.tops_entry = skb_hnat_tops(skb);
		}
	} else if (skb_hnat_cdrt(skb) && skb_hnat_is_encrypt(skb)) {
		if (IS_IPV4_GRP(entry)) {
			entry->ipv4_hnapt.tport_id = NR_EIP197_QDMA_TPORT;
			entry->ipv4_hnapt.cdrt_id = skb_hnat_cdrt(skb);
		} else {
			entry->ipv6_5t_route.tport_id = NR_EIP197_QDMA_TPORT;
			entry->ipv6_5t_route.cdrt_id = skb_hnat_cdrt(skb);
		}
	} else
		return;
#endif /* defined(CONFIG_MEDIATEK_NETSYS_V3) */
}

/*
 * In the encapsulation flow of certain types of tunnel, the 'struct hnat_desc' in skb headroom
 * will be overwritten after several skb_push's invoked in different stages of linux network stack,
 * causing HNAT binding failure. Expand the skb headroom before tunnel encapsulation to prevent it.
 */
static inline void hnat_tnl_skb_expand_head(struct sk_buff *skb, u32 tnl_type)
{
	if (tnl_type == FLOW_OFFLOAD_TNL_VXLAN)
		pskb_expand_head(skb, sizeof(struct hnat_desc), 0, GFP_ATOMIC);
}

static int hnat_foe_entry_commit(struct foe_entry *foe,
				 struct foe_entry *entry,
				 u32 state)
{
	/* Renew the entry timestamp */
	entry->bfib1.time_stamp = foe_timestamp(hnat_priv, false);
	/* After other fields have been written, write state to the entry */
	entry->bfib1.state = state;

	/* We must ensure all info has been updated before set to hw */
	wmb();
	/* Before entry enter BIND state, write other fields first,
	 * prevent racing with hardware accesses.
	 */
	memcpy(&foe->data, &entry->data,
	       PPE_ENTRY_SIZE - sizeof(foe->info_blk1));
	/* We must ensure all info has been updated before set to hw */
	wmb();

	foe->bfib1 = entry->bfib1;
	/* We must ensure all info has been updated */
	dma_wmb();

	return 0;
}

static bool hnat_resolve_path(struct flow_offload_hw_path *path)
{
	int err = path->dev->netdev_ops->ndo_flow_offload_check(path);

	/* HNAT builds the switch tag on the DSA user port itself. The DSA
	 * callback stops there with -EINVAL until ETH addresses are known.
	 */
	if (!path->dev)
		return false;

	return !err || (err == -EINVAL && !(path->flags & BIT(DEV_PATH_ETHERNET)) &&
			dsa_user_dev_check(path->dev));
}

int hnat_bind_crypto_entry(struct sk_buff *skb, const struct net_device *dev, int fill_inner_info)
{
	struct net_device *master_dev;
	struct foe_entry *foe;
	struct foe_entry entry = { 0 }, key;
	u32 generation = READ_ONCE(hnat_priv->bind_generation);
	struct ethhdr eth = {0};
	struct ipv6hdr *ip6h;
	struct iphdr *iph;
	struct tcpudphdr _ports;
	const struct tcpudphdr *pptr;
	u32 gmac = NR_DISCARD;
	int port_id = -1;
	int udp = 0;
	u32 qid;
	struct mtk_mac *mac;
	struct flow_offload_hw_path hw_path = { .dev = (struct net_device *) dev,
						.virt_dev = (struct net_device *) dev };
	u16 h_proto = 0;
	u16 h_offset;

	if (!tnl_toggle) {
		pr_notice("tnl_toggle is disable now!|\n");
		return -1;
	}

	if (!is_magic_tag_valid(skb) || !skb_hnat_is_hashed(skb))
		return 0;

	foe = &hnat_priv->foe_table_cpu[skb_hnat_ppe(skb)][skb_hnat_entry(skb)];

	key = *foe;
	if (key.udib1.state != UNBIND || !hnat_ingress_matches(skb, &key))
		return 0;

	if (ip_hdr(skb)->version == IPVERSION_V4)
		h_proto = ETH_P_IP;
	else if (ip_hdr(skb)->version == IPVERSION_V6)
		h_proto = ETH_P_IPV6;
	else
		return 0;

	hnat_get_filled_unbind_entry(skb, &entry);

	if (dev->netdev_ops->ndo_flow_offload_check) {
		if (!hnat_resolve_path(&hw_path))
			return 0;
		dev = (IS_GMAC1_MODE) ? hw_path.virt_dev : hw_path.dev;
		if (!dev)
			return 0;
	}

	if (hw_path.flags & BIT(DEV_PATH_PPPOE)) {
		memcpy(eth.h_dest, hw_path.eth_dest, ETH_ALEN);
		memcpy(eth.h_source, hw_path.eth_src, ETH_ALEN);
		eth.h_proto = htons(h_proto);
		if (skb_hnat_tops(skb) && mtk_tnl_encap_offload)
			mtk_tnl_encap_offload(skb, &eth);
	} else {
		memcpy(hw_path.eth_dest, eth_hdr(skb)->h_dest, ETH_ALEN);
		memcpy(hw_path.eth_src, eth_hdr(skb)->h_source, ETH_ALEN);
		if (skb_hnat_tops(skb) && mtk_tnl_encap_offload)
			mtk_tnl_encap_offload(skb, eth_hdr(skb));
	}

	if (!fill_inner_info)
		goto hnat_skip_fill_inner;

	/* For packets pass through VTI (route-based IPSec),
	 * We need to fill the inner packet info into hnat entry.
	 * Since the skb->mac_header is not pointed to correct position
	 * in skb_to_hnat_info().
	 */
	switch (h_proto) {
	case ETH_P_IP:
		iph = ip_hdr(skb);

		switch (iph->protocol) {
		case IPPROTO_UDP:
			udp = 1;
			fallthrough;
		case IPPROTO_TCP:
			entry.ipv4_hnapt.sp_tag = htons(ETH_P_IP);
			if (IS_IPV4_GRP(&entry)) {
				entry.ipv4_hnapt.iblk2.dscp = iph->tos;
				if (hnat_priv->data->per_flow_accounting)
					entry.ipv4_hnapt.iblk2.mibf = 1;

				entry.ipv4_hnapt.sip = foe->ipv4_hnapt.sip;
				entry.ipv4_hnapt.dip = foe->ipv4_hnapt.dip;
				entry.ipv4_hnapt.sport = foe->ipv4_hnapt.sport;
				entry.ipv4_hnapt.dport = foe->ipv4_hnapt.dport;

				entry.ipv4_hnapt.new_sip = ntohl(iph->saddr);
				entry.ipv4_hnapt.new_dip = ntohl(iph->daddr);

				if (IS_IPV4_HNAPT(&entry)) {
					pptr = skb_header_pointer(skb,
								skb_network_offset(skb) + iph->ihl * 4,
								sizeof(_ports),
								&_ports);
					if (unlikely(!pptr))
						return -1;

					entry.ipv4_hnapt.new_sport = ntohs(pptr->src);
					entry.ipv4_hnapt.new_dport = ntohs(pptr->dst);
				}
			} else
				return 0;

			entry.bfib1.udp = udp;

#if defined(CONFIG_MEDIATEK_NETSYS_V3)
			entry.ipv4_hnapt.eg_keep_ecn = 1;
			entry.ipv4_hnapt.eg_keep_dscp = 1;
#endif
			break;

		default:
			return -1;
		}
		break;
	case ETH_P_IPV6:
		ip6h = ipv6_hdr(skb);
		switch (ip6h->nexthdr) {
		case NEXTHDR_UDP:
			udp = 1;
			fallthrough;
		case NEXTHDR_TCP:
			entry.ipv6_5t_route.sp_tag = htons(ETH_P_IPV6);

			if (hnat_priv->data->per_flow_accounting)
				entry.ipv6_5t_route.iblk2.mibf = 1;
			entry.bfib1.udp = udp;

			entry.ipv6_3t_route.ipv6_sip0 =
				foe->ipv6_3t_route.ipv6_sip0;
			entry.ipv6_3t_route.ipv6_sip1 =
				foe->ipv6_3t_route.ipv6_sip1;
			entry.ipv6_3t_route.ipv6_sip2 =
				foe->ipv6_3t_route.ipv6_sip2;
			entry.ipv6_3t_route.ipv6_sip3 =
				foe->ipv6_3t_route.ipv6_sip3;

			entry.ipv6_3t_route.ipv6_dip0 =
				foe->ipv6_3t_route.ipv6_dip0;
			entry.ipv6_3t_route.ipv6_dip1 =
				foe->ipv6_3t_route.ipv6_dip1;
			entry.ipv6_3t_route.ipv6_dip2 =
				foe->ipv6_3t_route.ipv6_dip2;
			entry.ipv6_3t_route.ipv6_dip3 =
				foe->ipv6_3t_route.ipv6_dip3;

#if defined(CONFIG_MEDIATEK_NETSYS_V3)
			entry.ipv6_3t_route.eg_keep_ecn = 1;
			entry.ipv6_3t_route.eg_keep_cls = 1;
#endif
			if (IS_IPV6_3T_ROUTE(&entry)) {
				entry.ipv6_3t_route.prot =
					foe->ipv6_3t_route.prot;
				entry.ipv6_3t_route.hph =
					foe->ipv6_3t_route.hph;
			} else if (IS_IPV6_5T_ROUTE(&entry)) {
				entry.ipv6_5t_route.sport =
					foe->ipv6_5t_route.sport;
				entry.ipv6_5t_route.dport =
					foe->ipv6_5t_route.dport;
			} else {
				return 0;
			}

			entry.ipv6_5t_route.iblk2.dscp =
				(ip6h->priority << 4 |
				(ip6h->flow_lbl[0] >> 4));
			break;
		default:
			return -1;
		}
		break;

	default:
		return -1;
	}

hnat_skip_fill_inner:
	/* collect the skb's VLAN tags into hw_path */
	if (hnat_get_hdr_protocol(skb, &h_offset, &hw_path) < 0)
		return 0;
	if (hnat_fill_entry_vlans(&entry, &hw_path))
		return 0;

	entry = ppe_fill_info_blk(entry, &hw_path);

	if (IS_LAN_GRP(dev) || IS_WAN(dev)) { /* Forward to GMAC Ports */
		master_dev = (struct net_device *)dev;
		port_id = hnat_dsa_get_port(&master_dev);
		if (port_id >= 0) {
			if (hnat_dsa_fill_stag(dev, &entry, h_proto, 0) < 0)
				return -1;
		}

		mac = hnat_get_mac(master_dev);
		if (!mac || (port_id < 0 && netdev_uses_dsa(master_dev)))
			return -1;
		gmac = HNAT_GMAC_FP(mac->id);
	} else {
		pr_notice("Unknown case of dp, iif=%x --> %s\n", skb_hnat_iface(skb), dev->name);
		return -1;
	}

	if (IS_IPV4_GRP(&entry)) {
		entry.ipv4_hnapt.iblk2.dp = gmac;
		entry.ipv4_hnapt.iblk2.port_mg =
			(hnat_priv->data->version == MTK_HNAT_V1_1) ? 0x3f : 0;
		entry.bfib1.ttl = 1;
		entry.bfib1.state = BIND;

		/* For L2 GRE and L2 VXLAN, should not modify MAC address */
		if (!skb_hnat_tops(skb)) {
			entry.ipv4_hnapt.dmac_hi = swab32(*((u32 *)hw_path.eth_dest));
			entry.ipv4_hnapt.dmac_lo = swab16(*((u16 *)&hw_path.eth_dest[4]));
			entry.ipv4_hnapt.smac_hi = swab32(*((u32 *)hw_path.eth_src));
			entry.ipv4_hnapt.smac_lo = swab16(*((u16 *)&hw_path.eth_src[4]));
		}
		entry.ipv4_hnapt.pppoe_id = hw_path.pppoe_sid;
	} else {
		entry.ipv6_5t_route.iblk2.dp = gmac;
		entry.ipv6_5t_route.iblk2.port_mg =
			(hnat_priv->data->version == MTK_HNAT_V1_1) ? 0x3f : 0;
		entry.bfib1.ttl = 1;
		entry.bfib1.state = BIND;
		if (!skb_hnat_tops(skb)) {
			entry.ipv6_5t_route.dmac_hi = swab32(*((u32 *)hw_path.eth_dest));
			entry.ipv6_5t_route.dmac_lo = swab16(*((u16 *)&hw_path.eth_dest[4]));
			entry.ipv6_5t_route.smac_hi = swab32(*((u32 *)hw_path.eth_src));
			entry.ipv6_5t_route.smac_lo = swab16(*((u16 *)&hw_path.eth_src[4]));
		}
		entry.ipv6_5t_route.pppoe_id = hw_path.pppoe_sid;
	}

	if (IS_HQOS_MODE || (skb->mark & HNAT_QDMA_QUEUE_MASK) >= MAX_PPPQ_QUEUE_NUM)
		qid = skb->mark & (HNAT_QDMA_QUEUE_MASK);
	else if (mac && IS_PPPQ_MODE && IS_PPPQ_PATH(dev, skb))
		qid = (port_id >= 0 && port_id < MTK_DSA_USER_PORT_MAX) ?
		      mac->dsa_queue_base + mac->dsa_port_rank[port_id] :
		      mac->id;
	else
		qid = 0;

	if (IS_IPV4_GRP(&entry))
		entry.ipv4_hnapt.iblk2.qid = qid;
	else
		entry.ipv6_5t_route.iblk2.qid = qid;

	hnat_fill_offload_engine_entry(skb, &entry, dev);

	spin_lock_bh(&hnat_priv->entry_lock);
	if (!hnat_can_bind(generation) || foe->udib1.state != UNBIND ||
	    !hnat_flow_entry_match(&key, foe)) {
		spin_unlock_bh(&hnat_priv->entry_lock);
		return 0;
	}
	hnat_foe_entry_commit(foe, &entry, BIND);
	spin_unlock_bh(&hnat_priv->entry_lock);

	if (debug_level >= 7)
		entry_detail(skb_hnat_ppe(skb), skb_hnat_entry(skb));

	if (hnat_priv->data->per_flow_accounting &&
	    skb_hnat_entry(skb) < hnat_priv->foe_etry_num &&
	    skb_hnat_ppe(skb) < CFG_PPE_NUM)
		memset(&hnat_priv->acct[skb_hnat_ppe(skb)][skb_hnat_entry(skb)],
		       0, sizeof(struct hnat_accounting));

	return 0;
}
EXPORT_SYMBOL(hnat_bind_crypto_entry);

bool hnat_mcast_chk_blist(struct foe_entry *entry)
{
	struct mcast_blist_data *m;
	struct in6_addr ipv6;
	u32 ipv4;
	bool is_ipv4;
	struct ppe_mcast_table *pmcast = hnat_priv->pmcast;

	if (IS_IPV4_GRP(entry)) {
		is_ipv4 = true;
		ipv4 = htonl(entry->ipv4_hnapt.dip);
	} else if (IS_IPV6_GRP(entry)) {
		is_ipv4 = false;
		ipv6.s6_addr32[0] = htonl(entry->ipv6_3t_route.ipv6_dip0);
		ipv6.s6_addr32[1] = htonl(entry->ipv6_3t_route.ipv6_dip1);
		ipv6.s6_addr32[2] = htonl(entry->ipv6_3t_route.ipv6_dip2);
		ipv6.s6_addr32[3] = htonl(entry->ipv6_3t_route.ipv6_dip3);
	} else
		return false;

	if (!pmcast)
		return false;

	read_lock_bh(&pmcast->mcast_lock);
	list_for_each_entry(m, &hnat_priv->mcast_blist_list, list) {
		if (is_ipv4 && m->is_ipv4 &&
			((m->ipv4 & htonl(m->mask)) == (ipv4 & htonl(m->mask)))) {
			read_unlock_bh(&pmcast->mcast_lock);
			return true;
		} else if (!is_ipv4 && !m->is_ipv4 && ipv6_addr_equal(&m->ipv6, &ipv6)) {
			read_unlock_bh(&pmcast->mcast_lock);
			return true;
		}
	}
	read_unlock_bh(&pmcast->mcast_lock);
	return false;
}

/* PPPQ prioritizes pure ACKs. The transport header may be in a frag. */
static bool hnat_tcp_ack(const struct sk_buff *skb, u16 proto, u16 offset)
{
	int start = skb_network_offset(skb) + offset;
	const struct tcphdr *tcp;
	struct tcphdr buf;
	unsigned int len;

	if (proto == ETH_P_IP) {
		const struct iphdr *ip = (const void *)(skb->data + start);

		if (ip->protocol != IPPROTO_TCP || ip_is_fragment(ip))
			return false;
		start += ip->ihl * 4;
		len = ntohs(ip->tot_len) - ip->ihl * 4;
	} else if (proto == ETH_P_IPV6) {
		const struct ipv6hdr *ip6 = (const void *)(skb->data + start);

		if (ip6->nexthdr != IPPROTO_TCP)
			return false;
		start += sizeof(*ip6);
		len = ntohs(ip6->payload_len);
	} else {
		return false;
	}

	if (len < sizeof(buf) || len > skb->len - start)
		return false;
	tcp = skb_header_pointer(skb, start, sizeof(buf), &buf);
	return tcp && tcp->ack && !tcp->syn && !tcp->fin && !tcp->rst &&
	       __tcp_hdrlen(tcp) == len;
}

/* The TX hook runs after Wi-Fi queueing. A later packet can reuse the
 * same hardware slot, tuple and destination, even across a station move.
 * Use the skb address only as an identity, never as a retained reference.
 */
static int hnat_stage_wdma(struct sk_buff *skb, const struct foe_entry *foe,
			   const struct foe_entry *entry, const u8 *dmac,
			   u32 generation)
{
	u16 ppe = skb_hnat_ppe(skb), hash = skb_hnat_entry(skb);
	struct hnat_flow_entry *pending;

	if (skb_shared(skb) || skb_cloned(skb))
		return -1;

	/* A different key may have claimed this slot while we waited. */
	guard(spinlock_bh)(&hnat_priv->flow_entry_lock);
	if (generation != READ_ONCE(hnat_priv->bind_generation) ||
	    foe->udib1.state != UNBIND || !hnat_flow_entry_match(entry, foe))
		return -1;

	pending = hnat_pending_slot(ppe, hash);
	if (!pending) {
		pending = kzalloc(sizeof(*pending), GFP_ATOMIC);
		if (!pending)
			return -1;
		pending->hash = hash;
		hlist_add_head(&pending->list, &hnat_priv->foe_flow[ppe][hash / 4]);
	} else if (pending->generation == generation &&
		   time_before(jiffies, pending->last_update + HNAT_FLOW_TIMEOUT) &&
		   ether_addr_equal(pending->dmac, dmac) &&
		   hnat_flow_entry_match(&pending->data, foe)) {
		/* Replacing a queued owner on every packet can starve a busy flow. */
		return -1;
	}

	pending->skb_id = (unsigned long)skb;
	pending->data = *entry;
	ether_addr_copy(pending->dmac, dmac);
	pending->generation = generation;
	pending->last_update = jiffies;
	skb_hnat_filled(skb) = HNAT_INFO_FILLED;
	return 0;
}

static bool hnat_take_wdma(struct sk_buff *skb, const struct foe_entry *hw_entry,
			   struct foe_entry *entry, u32 *generation)
{
	struct hnat_flow_entry *pending;

	guard(spinlock_bh)(&hnat_priv->flow_entry_lock);
	pending = hnat_pending_slot(skb_hnat_ppe(skb), skb_hnat_entry(skb));
	if (!pending || pending->skb_id != (unsigned long)skb)
		return false;

	if (hw_entry->udib1.state != UNBIND ||
	    pending->generation != READ_ONCE(hnat_priv->bind_generation) ||
	    time_after_eq(jiffies, pending->last_update + HNAT_FLOW_TIMEOUT) ||
	    !hnat_ingress_matches(skb, hw_entry) ||
	    !ether_addr_equal(pending->dmac, eth_hdr(skb)->h_dest) ||
	    !hnat_flow_entry_match(&pending->data, hw_entry)) {
		hnat_flow_entry_delete(pending);
		return false;
	}

	*generation = pending->generation;
	*entry = pending->data;
	hnat_flow_entry_delete(pending);
	return true;
}

/* The two DSA trees use different tag formats. Only bind a learned
 * bridge decision between their user ports. A GMAC alone identifies
 * neither the ingress user nor the destination of a flooded copy.
 * Called under the netfilter RCU read lock.
 */
static bool hnat_dsa_bridge_port(struct net_device *port, int id,
				 const unsigned char *addr)
{
#if IS_ENABLED(CONFIG_NET_DSA)
	const struct dsa_port *dp = dsa_port_from_netdev(port);
	struct net_device *conduit = hnat_priv->eth->netdev[id];

	if (IS_ERR(dp) || !READ_ONCE(dp->bridge) || !conduit ||
	    dp->cpu_dp->conduit != conduit || !hnat_get_mac(conduit) ||
	    !netif_device_present(port) || !netif_running(port) || !netif_carrier_ok(port) ||
	    br_port_flag_is_set(port, BR_ISOLATED | BR_PORT_LOCKED) ||
	    !br_port_flag_is_set(port, BR_LEARNING))
		return false;
	if ((id == MTK_GMAC1_ID && !IS_DSA_TAG_PROTO_MTK(dp)) ||
	    (id == MTK_GMAC3_ID && dp->cpu_dp->tag_ops->proto != DSA_TAG_PROTO_MXL862_8021Q))
		return false;

	return is_valid_ether_addr(addr) && br_fdb_learned_on_rcu(port, addr, 0);
#else
	return false;
#endif
}

static bool hnat_dsa_bridge_path(const struct sk_buff *skb,
				 struct net_device *in, struct net_device *out)
{
	const struct net_device *br = netdev_master_upper_dev_get_rcu(in);
	const struct ethhdr *eth = eth_hdr(skb);
	bool from_mtk = skb_hnat_sport(skb) == NR_GMAC1_PORT;

	if (!READ_ONCE(hnat_priv->fdb_notifier) || !br || !netif_is_bridge_master(br) ||
	    br != netdev_master_upper_dev_get_rcu(out) || br_vlan_enabled(br) ||
	    skb_vlan_tag_present(skb) || skb_mac_header_len(skb) != ETH_HLEN ||
	    (eth->h_proto != htons(ETH_P_IP) && eth->h_proto != htons(ETH_P_IPV6)) ||
	    eth->h_proto != skb->protocol || skb_hnat_tops(skb) || skb_hnat_cdrt(skb))
		return false;

	return hnat_dsa_bridge_port(in, from_mtk ? MTK_GMAC1_ID : MTK_GMAC3_ID,
				    eth->h_source) &&
	       hnat_dsa_bridge_port(out, from_mtk ? MTK_GMAC3_ID : MTK_GMAC1_ID,
				    eth->h_dest);
}

static bool hnat_dsa_bridge_l4(const struct sk_buff *skb, u8 proto, int offset, u16 len)
{
	if (proto == IPPROTO_TCP) {
		struct tcphdr buf;
		const struct tcphdr *th;

		th = skb_header_pointer(skb, offset, sizeof(buf), &buf);
		return th && th->doff >= 5 && th->doff * 4 <= len;
	}
	if (proto == IPPROTO_UDP) {
		struct udphdr buf;
		const struct udphdr *uh;

		uh = skb_header_pointer(skb, offset, sizeof(buf), &buf);
		return uh && len >= sizeof(buf) && ntohs(uh->len) == len;
	}
	return false;
}

/* MT7988 can bridge IP subflows through its ordinary five-tuple PPE
 * entries. It does not need the MT7987 L2_BRIDGE lookup format.
 */
static bool hnat_prepare_dsa_bridge(const struct foe_entry *key, struct foe_entry *entry)
{
	const struct hnat_ipv4_hnapt *ip = &entry->ipv4_hnapt;

	if (entry->bfib1.vlan_layer || entry->bfib1.psn ||
	    key->udib1.udp != entry->bfib1.udp ||
	    key->udib1.pkt_type != entry->bfib1.pkt_type)
		return false;
	if (IS_IPV4_HNAPT(entry)) {
		if (ip->sip != ip->new_sip || ip->dip != ip->new_dip ||
		    ip->sport != ip->new_sport || ip->dport != ip->new_dport)
			return false;
	} else if (!IS_IPV6_5T_ROUTE(entry)) {
		/* The IPv6 parser converts address or port rewrites to HNAPT. */
		return false;
	}

	/* Preserve TTL / Hop Limit independently of the port MAC. */
	entry->bfib1.ttl = 0;
	return true;
}

static unsigned int mtk_hnat_accel_type(struct sk_buff *skb);

/* Filtered switch ingress stays on PDMA. Only the dedicated, unstacked
 * WAN may supply the key for a routed download. Its result is a single
 * directed MXL tag with at most one inner customer tag.
 */
static bool hnat_mxl_download(struct sk_buff *skb, const struct net_device *out,
			      const struct net_device *conduit, const struct foe_entry *key,
			      struct foe_entry *entry)
{
#if IS_ENABLED(CONFIG_NET_DSA) && defined(CONFIG_MEDIATEK_NETSYS_V3)
	struct mtk_eth *eth = hnat_priv->eth;
	struct net_device *wan = eth->netdev[MTK_GMAC2_ID];
	struct net_device *upper;
	struct list_head *iter;
	const struct dsa_port *dp;
	const struct ethhdr *hdr = eth_hdr(skb);

	if (!hnat_priv->dual_dsa || !READ_ONCE(hnat_priv->fdb_notifier) ||
	    READ_ONCE(hnat_priv->mxl_blocked) || READ_ONCE(l4s_toggle) ||
	    !wan || wan != READ_ONCE(hnat_priv->g_wandev) ||
	    !conduit || conduit != eth->netdev[MTK_GMAC3_ID] ||
	    !eth->mac[MTK_GMAC1_ID] || !eth->mac[MTK_GMAC2_ID] || !eth->mac[MTK_GMAC3_ID] ||
	    !READ_ONCE(eth->mac[MTK_GMAC3_ID]->dsa_ppe_bypass) ||
	    READ_ONCE(eth->mac[MTK_GMAC1_ID]->ppe_idx) != 0 ||
	    READ_ONCE(eth->mac[MTK_GMAC2_ID]->ppe_idx) != 1 ||
	    READ_ONCE(eth->mac[MTK_GMAC3_ID]->ppe_idx) != 2 ||
	    CFG_PPE_NUM != 3 || skb_hnat_ppe(skb) != 1 ||
	    skb_hnat_sport(skb) != NR_GMAC2_PORT || key->udib1.sp != NR_GMAC2_PORT ||
	    !FROM_GE_WAN(skb) || dev_get_by_index_rcu(&init_net, skb->skb_iif) != wan ||
	    !netif_running(wan) || !netif_carrier_ok(wan) || !netif_device_present(wan) ||
	    !net_eq(dev_net(out), &init_net))
		return false;
	netdev_for_each_upper_dev_rcu(wan, upper, iter)
		return false;

	if (skb->dev != out || skb_mac_header_len(skb) != ETH_HLEN ||
	    hdr->h_proto != skb->protocol || !is_valid_ether_addr(hdr->h_dest) ||
	    skb_hnat_tops(skb) || skb_hnat_cdrt(skb) || skb_hnat_is_decap(skb) ||
	    skb_hnat_is_decrypt(skb) || skb_sec_path(skb) || !mtk_hnat_accel_type(skb) ||
	    entry->bfib1.psn || !entry->bfib1.ttl || entry->bfib1.rmt ||
	    key->udib1.udp != entry->bfib1.udp ||
	    key->udib1.pkt_type != entry->bfib1.pkt_type)
		return false;

	/* The bridge leaves tagged egress in skb metadata. Check the actual
	 * PPE action before hnat_dsa_fill_stag() moves it into vlan2.
	 */
	if (skb_vlan_tag_present(skb)) {
		u16 *vlan1, *vlan2, *tag;

		if (entry->bfib1.vlan_layer != 1 ||
		    hnat_entry_vlan_fields(entry, &vlan1, &vlan2, &tag) ||
		    *tag != ETH_P_8021Q || *vlan2 || *vlan1 != skb_vlan_tag_get(skb) ||
		    !*vlan1 || *vlan1 > VLAN_VID_MASK || vid_is_dsa_8021q(*vlan1))
			return false;
	} else if (entry->bfib1.vlan_layer) {
		return false;
	}

	if (hdr->h_proto == htons(ETH_P_IP) && IS_IPV4_HNAPT(entry)) {
		const struct nf_conntrack_tuple *tuple;
		const struct hnat_ipv4_hnapt *ip = &key->ipv4_hnapt;
		const struct iphdr *iph = ip_hdr(skb);
		enum ip_conntrack_info ctinfo;
		const struct nf_conn *ct = nf_ct_get(skb, &ctinfo);

		if (!ct || !nf_ct_is_confirmed(ct) || nf_ct_is_dying(ct) ||
		    nf_ct_is_template(ct) || iph->ihl != 5 ||
		    !hnat_dsa_bridge_l4(skb, iph->protocol,
				skb_network_offset(skb) + sizeof(*iph),
				ntohs(iph->tot_len) - sizeof(*iph)))
			return false;

		/* The slot may already have aged and been reused before the
		 * egress snapshot. Match the packet's pre-NAT tuple in its
		 * actual direction, including replies to outbound connections.
		 */
		tuple = nf_ct_tuple(ct, CTINFO2DIR(ctinfo));
		if (tuple->src.l3num != AF_INET || tuple->dst.protonum != iph->protocol ||
		    key->udib1.udp != (iph->protocol == IPPROTO_UDP) ||
		    ntohl(tuple->src.u3.ip) != ip->sip || ntohl(tuple->dst.u3.ip) != ip->dip ||
		    ntohs(tuple->src.u.all) != ip->sport || ntohs(tuple->dst.u.all) != ip->dport ||
		    !hnat_flow_entry_match(key, entry))
			return false;
	} else if (hdr->h_proto == htons(ETH_P_IPV6) && IS_IPV6_5T_ROUTE(entry)) {
		const struct ipv6hdr *ip6h = ipv6_hdr(skb);

		if (!hnat_dsa_bridge_l4(skb, ip6h->nexthdr,
				skb_network_offset(skb) + sizeof(*ip6h),
				ntohs(ip6h->payload_len)))
			return false;
	} else {
		return false;
	}

	dp = dsa_port_from_netdev((struct net_device *)out);
	return !IS_ERR(dp) && READ_ONCE(dp->bridge) && dp->cpu_dp->conduit == conduit &&
	       dp->cpu_dp->tag_ops->proto == DSA_TAG_PROTO_MXL862_8021Q &&
	       netif_device_present(out) && netif_running(out) && netif_carrier_ok(out) &&
	       !br_port_flag_is_set(out, BR_ISOLATED | BR_PORT_LOCKED) &&
	       br_port_flag_is_set(out, BR_LEARNING) && br_vlan_egress_rcu(skb, out);
#else
	return false;
#endif
}

static int skb_to_hnat_info(struct sk_buff *skb,
			    const struct net_device *dev,
			    struct foe_entry *foe,
			    struct flow_offload_hw_path *hw_path, u32 generation,
			    bool dsa_bridge, bool bridge_hook)
{
	struct net_device *master_dev = (struct net_device *)dev;
	struct foe_entry entry = { 0 }, key = *foe;
	bool download = false;
	struct mtk_mac *mac = NULL;
	struct iphdr *iph;
	struct ipv6hdr *ip6h;
	struct tcpudphdr _ports;
	const struct tcpudphdr *pptr;
	struct nf_conn *ct;
	enum ip_conntrack_info ctinfo;
	int whnat = IS_WHNAT(dev);
	int gmac = NR_DISCARD;
	int port_id = -1;
	int mape = 0;
	int ret;
	u32 qid = 0;
	u16 h_offset = 0;
	u16 h_proto = 0;
	struct ethhdr *eth;

	if (!hnat_ingress_matches(skb, &key))
		return -1;

	/*do not bind multicast if PPE mcast not enable*/
	if (!mcast_hook_toggle && is_multicast_ether_addr(hw_path->eth_dest))
		return -1;

	ret = hnat_offload_engine_done(skb, hw_path);
	if (ret == 1) {
		hnat_get_filled_unbind_entry(skb, &entry);
		goto hnat_entry_bind;
	} else if (ret == -1) {
		return -1;
	}

	entry.bfib1.pkt_type = foe->udib1.pkt_type; /* Get packte type state*/
	entry.bfib1.state = foe->udib1.state;

	if (unlikely(entry.bfib1.state != UNBIND))
		return -1;

#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
	entry.bfib1.sp = foe->udib1.sp;
#endif

	if (IS_L2_BRIDGE(&entry)) {
		if (!l2br_toggle)
			return -1;
		h_proto = ntohs(eth_hdr(skb)->h_proto);
		/* IP flows require an L3 key and checked network header. */
		if (h_proto == ETH_P_IP || h_proto == ETH_P_IPV6)
			return -1;
	} else {
		bool dev_pppoe = hw_path->flags & BIT(DEV_PATH_PPPOE);

		ret = hnat_get_hdr_protocol(skb, &h_offset, hw_path);
		if (ret != ETH_P_IP && ret != ETH_P_IPV6)
			return -1;
		h_proto = ret;

		/* PPPoE session found in the skb itself, i.e. bridged PPPoE */
		if (!dev_pppoe && (hw_path->flags & BIT(DEV_PATH_PPPOE)) &&
		    !hnat_pppoe_bridge_allowed(skb, hw_path->pppoe_sid))
			return -1;
	}

	switch (h_proto) {
	case ETH_P_IP:
		iph = (struct iphdr *)(skb_network_header(skb) + h_offset);
		/* Do not bind if pkt is fragmented */
		if (ip_is_fragment(iph) && !IS_IPV4_HNAT(&entry))
			return -1;
		if (dsa_bridge && (!IS_IPV4_HNAPT(&entry) || iph->ihl != 5 ||
				   !hnat_dsa_bridge_l4(skb, iph->protocol,
						       skb_network_offset(skb) + sizeof(*iph),
						       ntohs(iph->tot_len) - sizeof(*iph))))
			return -1;

		if (IS_IPV4_GRP(&entry) || IS_IPV4_DSLITE(&entry) || IS_IPV4_MAPE(&entry)) {
			entry.ipv4_hnapt.sip = foe->ipv4_hnapt.sip;
			entry.ipv4_hnapt.dip = foe->ipv4_hnapt.dip;
			entry.ipv4_hnapt.sport = foe->ipv4_hnapt.sport;
			entry.ipv4_hnapt.dport = foe->ipv4_hnapt.dport;

			if (IS_IPV4_GRP(&entry)) {
				entry.ipv4_hnapt.sp_tag = htons(ETH_P_IP);

				entry.ipv4_hnapt.iblk2.dscp = iph->tos;
				if (hnat_priv->data->per_flow_accounting)
					entry.ipv4_hnapt.iblk2.mibf = 1;

				entry.ipv4_hnapt.new_sip = ntohl(iph->saddr);
				entry.ipv4_hnapt.new_dip = ntohl(iph->daddr);

#if defined(CONFIG_MEDIATEK_NETSYS_V3)
				entry.ipv4_hnapt.eg_keep_ecn = 1;
				entry.ipv4_hnapt.eg_keep_dscp = 1;
#endif

				if (IS_IPV4_HNAT(&entry)) {
					/* 3-tuple offload only allows bridge forward */
					if (!hnat_is_hw_path_bridging(hw_path))
						return -1;
					break;
				}
			} else {
				entry.ipv4_dslite.sp_tag = htons(ETH_P_IP);

#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
				if (IS_IPV4_MAPE(&entry)) {
					entry.ipv4_mape.new_sip =
							ntohl(iph->saddr);
					entry.ipv4_mape.new_dip =
							ntohl(iph->daddr);
				}
#endif

				entry.ipv4_dslite.tunnel_sipv6_0 =
					foe->ipv4_dslite.tunnel_sipv6_0;
				entry.ipv4_dslite.tunnel_sipv6_1 =
					foe->ipv4_dslite.tunnel_sipv6_1;
				entry.ipv4_dslite.tunnel_sipv6_2 =
					foe->ipv4_dslite.tunnel_sipv6_2;
				entry.ipv4_dslite.tunnel_sipv6_3 =
					foe->ipv4_dslite.tunnel_sipv6_3;

				entry.ipv4_dslite.tunnel_dipv6_0 =
					foe->ipv4_dslite.tunnel_dipv6_0;
				entry.ipv4_dslite.tunnel_dipv6_1 =
					foe->ipv4_dslite.tunnel_dipv6_1;
				entry.ipv4_dslite.tunnel_dipv6_2 =
					foe->ipv4_dslite.tunnel_dipv6_2;
				entry.ipv4_dslite.tunnel_dipv6_3 =
					foe->ipv4_dslite.tunnel_dipv6_3;

				entry.bfib1.rmt = 1;
				entry.ipv4_dslite.iblk2.dscp = iph->tos;
				if (hnat_priv->data->per_flow_accounting)
					entry.ipv4_dslite.iblk2.mibf = 1;

#if defined(CONFIG_MEDIATEK_NETSYS_V3)
				entry.ipv4_dslite.eg_keep_ecn = 1;
				entry.ipv4_dslite.eg_keep_cls = 1;
#endif
			}
		} else if (!IS_IPV6_6RD(&entry)) {
			return -1;
		}

		switch (iph->protocol) {
		case IPPROTO_UDP:
			entry.bfib1.udp = 1;
			fallthrough;
		case IPPROTO_TCP:
			pptr = skb_header_pointer(skb,
						  skb_network_offset(skb) + h_offset + iph->ihl * 4,
						  sizeof(_ports),
						  &_ports);
			if (unlikely(!pptr))
				return -1;

			/* DS-Lite WAN->LAN */
			if (IS_IPV4_MAPE(&entry)) {
				entry.ipv4_mape.new_sport = ntohs(pptr->src);
				entry.ipv4_mape.new_dport = ntohs(pptr->dst);
			} else if (IS_IPV4_HNAPT(&entry)) {
				entry.ipv4_hnapt.new_sport = ntohs(pptr->src);
				entry.ipv4_hnapt.new_dport = ntohs(pptr->dst);
			}

			break;
		case IPPROTO_IPV6:
			/* 6RD LAN->WAN(6to4) */
			if (entry.bfib1.pkt_type == IPV6_6RD) {
				entry.ipv6_6rd.ipv6_sip0 = foe->ipv6_6rd.ipv6_sip0;
				entry.ipv6_6rd.ipv6_sip1 = foe->ipv6_6rd.ipv6_sip1;
				entry.ipv6_6rd.ipv6_sip2 = foe->ipv6_6rd.ipv6_sip2;
				entry.ipv6_6rd.ipv6_sip3 = foe->ipv6_6rd.ipv6_sip3;

				entry.ipv6_6rd.ipv6_dip0 = foe->ipv6_6rd.ipv6_dip0;
				entry.ipv6_6rd.ipv6_dip1 = foe->ipv6_6rd.ipv6_dip1;
				entry.ipv6_6rd.ipv6_dip2 = foe->ipv6_6rd.ipv6_dip2;
				entry.ipv6_6rd.ipv6_dip3 = foe->ipv6_6rd.ipv6_dip3;

				entry.ipv6_6rd.sport = foe->ipv6_6rd.sport;
				entry.ipv6_6rd.dport = foe->ipv6_6rd.dport;
				entry.ipv6_6rd.tunnel_sipv4 = ntohl(iph->saddr);
				entry.ipv6_6rd.tunnel_dipv4 = ntohl(iph->daddr);
				entry.ipv6_6rd.hdr_chksum = ppe_get_chkbase(iph);
				entry.ipv6_6rd.flag = (ntohs(iph->frag_off) >> 13);
				entry.ipv6_6rd.ttl = iph->ttl;
				entry.ipv6_6rd.dscp = iph->tos;
				entry.ipv6_6rd.per_flow_6rd_id = 1;
				if (hnat_priv->data->per_flow_accounting)
					entry.ipv6_6rd.iblk2.mibf = 1;

				ip6h = (void *)((u8 *)iph + iph->ihl * 4);
				if ((u8 *)(ip6h + 1) > skb_tail_pointer(skb) || ip6h->version != 6)
					return -1;
				if (ip6h->nexthdr == NEXTHDR_UDP)
					entry.bfib1.udp = 1;

#if defined(CONFIG_MEDIATEK_NETSYS_V3)
				entry.ipv6_6rd.eg_keep_ecn = 1;
				entry.ipv6_6rd.eg_keep_cls = 1;
#endif
				break;
			}

			return -1;
		default:
			return -1;
		}
		if (debug_level >= 7)
			trace_printk(
				"[%s]skb->head=%p, skb->data=%p,ip_hdr=%p, skb->len=%d, skb->data_len=%d\n",
				__func__, skb->head, skb->data, iph, skb->len,
				skb->data_len);
		break;

	case ETH_P_IPV6:
		ip6h = (struct ipv6hdr *)(skb_network_header(skb) + h_offset);

		if (dsa_bridge && (!IS_IPV6_5T_ROUTE(&entry) ||
				   !hnat_dsa_bridge_l4(skb, ip6h->nexthdr,
						       skb_network_offset(skb) + sizeof(*ip6h),
						       ntohs(ip6h->payload_len))))
			return -1;

		if (IS_IPV6_3T_ROUTE(&entry) || IS_IPV6_5T_ROUTE(&entry) || IS_IPV6_6RD(&entry)) {
			entry.ipv6_5t_route.sp_tag = htons(ETH_P_IPV6);

			if (hnat_priv->data->per_flow_accounting)
				entry.ipv6_5t_route.iblk2.mibf = 1;

			if (IS_IPV6_6RD(&entry)) {
				entry.bfib1.rmt = 1;
				entry.ipv6_6rd.tunnel_sipv4 =
					foe->ipv6_6rd.tunnel_sipv4;
				entry.ipv6_6rd.tunnel_dipv4 =
					foe->ipv6_6rd.tunnel_dipv4;
			}

			entry.ipv6_3t_route.ipv6_sip0 =
				foe->ipv6_3t_route.ipv6_sip0;
			entry.ipv6_3t_route.ipv6_sip1 =
				foe->ipv6_3t_route.ipv6_sip1;
			entry.ipv6_3t_route.ipv6_sip2 =
				foe->ipv6_3t_route.ipv6_sip2;
			entry.ipv6_3t_route.ipv6_sip3 =
				foe->ipv6_3t_route.ipv6_sip3;

			entry.ipv6_3t_route.ipv6_dip0 =
				foe->ipv6_3t_route.ipv6_dip0;
			entry.ipv6_3t_route.ipv6_dip1 =
				foe->ipv6_3t_route.ipv6_dip1;
			entry.ipv6_3t_route.ipv6_dip2 =
				foe->ipv6_3t_route.ipv6_dip2;
			entry.ipv6_3t_route.ipv6_dip3 =
				foe->ipv6_3t_route.ipv6_dip3;

			entry.ipv6_5t_route.sport =
				foe->ipv6_5t_route.sport;
			entry.ipv6_5t_route.dport =
				foe->ipv6_5t_route.dport;

#if defined(CONFIG_MEDIATEK_NETSYS_V3)
			entry.ipv6_3t_route.eg_keep_ecn = 1;
			entry.ipv6_3t_route.eg_keep_cls = 1;
#endif

			entry.ipv6_5t_route.iblk2.dscp =
				(ip6h->priority << 4 |
				 (ip6h->flow_lbl[0] >> 4));

			if (IS_IPV6_3T_ROUTE(&entry)) {
				/* 3-tuple offload only allows bridge forward */
				if (!hnat_is_hw_path_bridging(hw_path))
					return -1;
				break;
			}
		}

		switch (ip6h->nexthdr) {
		case NEXTHDR_UDP:
			entry.bfib1.udp = 1;
			fallthrough;
		case NEXTHDR_TCP: /* IPv6-5T */
			if (IS_IPV6_5T_ROUTE(&entry)) {
				bool snat, dnat;
#if defined(CONFIG_MEDIATEK_NETSYS_V3)
				const struct in6_addr *addr;
#endif

				pptr = skb_header_pointer(skb, skb_network_offset(skb) +
							  h_offset + IPV6_HDR_LEN,
							  sizeof(_ports), &_ports);
				if (!pptr || ntohs(ip6h->payload_len) < sizeof(_ports))
					return -1;

				/* Port redirects and inter-LAN NAT cannot be inferred
				 * from the egress device. PPE has one replacement IP.
				 */
				snat = entry.ipv6_5t_route.sport != ntohs(pptr->src) ||
				       !hnat_ipv6_addr_equal(&entry.ipv6_5t_route.ipv6_sip0,
							     &ip6h->saddr);
				dnat = entry.ipv6_5t_route.dport != ntohs(pptr->dst) ||
				       !hnat_ipv6_addr_equal(&entry.ipv6_5t_route.ipv6_dip0,
							     &ip6h->daddr);
				if (!snat && !dnat)
					break;
				if (snat && dnat)
					return -1;

#if defined(CONFIG_MEDIATEK_NETSYS_V3)
				addr = snat ? &ip6h->saddr : &ip6h->daddr;
				entry.bfib1.pkt_type = IPV6_HNAPT;
				entry.ipv6_hnapt.eg_ipv6_dir = snat ? IPV6_SNAT : IPV6_DNAT;
				entry.ipv6_hnapt.new_ipv6_ip0 = ntohl(addr->s6_addr32[0]);
				entry.ipv6_hnapt.new_ipv6_ip1 = ntohl(addr->s6_addr32[1]);
				entry.ipv6_hnapt.new_ipv6_ip2 = ntohl(addr->s6_addr32[2]);
				entry.ipv6_hnapt.new_ipv6_ip3 = ntohl(addr->s6_addr32[3]);
				entry.ipv6_hnapt.new_sport = ntohs(pptr->src);
				entry.ipv6_hnapt.new_dport = ntohs(pptr->dst);
#else
				return -1;
#endif
			}
			break;

		case NEXTHDR_IPIP:
			iph = (void *)(ip6h + 1);
			if ((u8 *)(iph + 1) > skb_tail_pointer(skb) ||
			    iph->version != 4 || iph->ihl < 5 || ip_is_fragment(iph))
				return -1;

			if ((!mape_toggle &&
			     entry.bfib1.pkt_type == IPV4_DSLITE) ||
			    (mape_toggle &&
			     entry.bfib1.pkt_type == IPV4_MAP_E)) {
				/* DS-Lite LAN->WAN */
				entry.bfib1.udp = foe->bfib1.udp;
				entry.ipv4_dslite.sip = foe->ipv4_dslite.sip;
				entry.ipv4_dslite.dip = foe->ipv4_dslite.dip;
				entry.ipv4_dslite.sport =
					foe->ipv4_dslite.sport;
				entry.ipv4_dslite.dport =
					foe->ipv4_dslite.dport;

				entry.ipv4_dslite.tunnel_sipv6_0 =
					ntohl(ip6h->saddr.s6_addr32[0]);
				entry.ipv4_dslite.tunnel_sipv6_1 =
					ntohl(ip6h->saddr.s6_addr32[1]);
				entry.ipv4_dslite.tunnel_sipv6_2 =
					ntohl(ip6h->saddr.s6_addr32[2]);
				entry.ipv4_dslite.tunnel_sipv6_3 =
					ntohl(ip6h->saddr.s6_addr32[3]);

				entry.ipv4_dslite.tunnel_dipv6_0 =
					ntohl(ip6h->daddr.s6_addr32[0]);
				entry.ipv4_dslite.tunnel_dipv6_1 =
					ntohl(ip6h->daddr.s6_addr32[1]);
				entry.ipv4_dslite.tunnel_dipv6_2 =
					ntohl(ip6h->daddr.s6_addr32[2]);
				entry.ipv4_dslite.tunnel_dipv6_3 =
					ntohl(ip6h->daddr.s6_addr32[3]);

				ppe_fill_flow_lbl(&entry, ip6h);

				entry.ipv4_dslite.priority = ip6h->priority;
				entry.ipv4_dslite.hop_limit = ip6h->hop_limit;
				if (hnat_priv->data->per_flow_accounting)
					entry.ipv4_dslite.iblk2.mibf = 1;
#if defined(CONFIG_MEDIATEK_NETSYS_V3)
				entry.ipv4_dslite.eg_keep_ecn = 1;
				entry.ipv4_dslite.eg_keep_cls = 1;
#endif
				/* Map-E LAN->WAN record inner IPv4 header info. */
#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
				if (mape_toggle) {
					entry.ipv4_dslite.iblk2.dscp = foe->ipv4_dslite.iblk2.dscp;
					entry.ipv4_mape.new_sip = foe->ipv4_mape.new_sip;
					entry.ipv4_mape.new_dip = foe->ipv4_mape.new_dip;
					entry.ipv4_mape.new_sport = foe->ipv4_mape.new_sport;
					entry.ipv4_mape.new_dport = foe->ipv4_mape.new_dport;
				}
#endif
			} else if (mape_toggle &&
				   entry.bfib1.pkt_type == IPV4_HNAPT) {
				/* NETSYS v3 supports native MAP-E above. A legacy
				 * HNAPT slot cannot retain the per-flow IPv6 header.
				 */
				if (IS_ENABLED(CONFIG_MEDIATEK_NETSYS_V3))
					return -1;
				mape = 1;
				entry.ipv4_hnapt.iblk2.dscp =
					foe->ipv4_hnapt.iblk2.dscp;
				if (hnat_priv->data->per_flow_accounting)
					entry.ipv4_hnapt.iblk2.mibf = 1;

				entry.ipv4_hnapt.sip = foe->ipv4_hnapt.sip;
				entry.ipv4_hnapt.dip = foe->ipv4_hnapt.dip;
				entry.ipv4_hnapt.sport = foe->ipv4_hnapt.sport;
				entry.ipv4_hnapt.dport = foe->ipv4_hnapt.dport;

				entry.ipv4_hnapt.new_sip =
					foe->ipv4_hnapt.new_sip;
				entry.ipv4_hnapt.new_dip =
					foe->ipv4_hnapt.new_dip;
				entry.ipv4_hnapt.sp_tag = htons(ETH_P_IP);

				if (IS_HQOS_MODE) {
					entry.ipv4_hnapt.iblk2.qid =
						(hnat_priv->data->version ==
						 MTK_HNAT_V2 ||
						 hnat_priv->data->version ==
						 MTK_HNAT_V3) ?
						 skb->mark & 0x7f : skb->mark & 0xf;
#if defined(CONFIG_MEDIATEK_NETSYS_V3)
					entry.ipv4_hnapt.tport_id =
						HQOS_FLAG(dev, skb, entry.ipv4_hnapt.iblk2.qid);
#endif
					entry.ipv4_hnapt.iblk2.fqos =
						HQOS_FLAG(dev, skb, entry.ipv4_hnapt.iblk2.qid);
				}

				entry.bfib1.udp =
					foe->bfib1.udp;

				entry.ipv4_hnapt.new_sport =
					foe->ipv4_hnapt.new_sport;
				entry.ipv4_hnapt.new_dport =
					foe->ipv4_hnapt.new_dport;
				mape_l2w_v6h = *ip6h;
#if defined(CONFIG_MEDIATEK_NETSYS_V3)
				entry.ipv4_hnapt.eg_keep_ecn = 1;
				entry.ipv4_hnapt.eg_keep_dscp = 1;
#endif
			}
			break;

		default:
			return -1;
		}
		if (debug_level >= 7)
			trace_printk(
				"[%s]skb->head=%p, skb->data=%p,ipv6_hdr=%p, skb->len=%d, skb->data_len=%d\n",
				__func__, skb->head, skb->data, ip6h, skb->len,
				skb->data_len);
		break;

	default:
		if (IS_L2_BRIDGE(&entry)) {
			entry.l2_bridge.dmac_hi = foe->l2_bridge.dmac_hi;
			entry.l2_bridge.dmac_lo = foe->l2_bridge.dmac_lo;
			entry.l2_bridge.smac_hi = foe->l2_bridge.smac_hi;
			entry.l2_bridge.smac_lo = foe->l2_bridge.smac_lo;
			entry.l2_bridge.etype = foe->l2_bridge.etype;
			entry.l2_bridge.hph = foe->l2_bridge.hph;
			entry.l2_bridge.vlan1 = foe->l2_bridge.vlan1;
			entry.l2_bridge.vlan2 = foe->l2_bridge.vlan2;
			entry.l2_bridge.sp_tag = htons(h_proto);

			if (hnat_priv->data->per_flow_accounting)
				entry.l2_bridge.iblk2.mibf = 1;

			/* PPE rewrites the VLANs of an L2 entry: keep the skb's */
			if (hnat_get_vlan_tags(skb, hw_path, NULL, NULL))
				return -1;
			break;
		}
		return -1;
	}

	/* Fill Layer2 Info.*/
	entry = ppe_fill_L2_info(entry, hw_path);

	if ((skb_hnat_tops(skb) && hw_path->flags & BIT(DEV_PATH_TNL)) ||
	    (!skb_hnat_cdrt(skb) && skb_hnat_is_encrypt(skb) &&
	    skb_dst(skb) && dst_xfrm(skb_dst(skb)))) {
		guard(spinlock_bh)(&hnat_priv->entry_lock);
		if (!hnat_can_bind(generation) || foe->udib1.state != UNBIND ||
		    !hnat_flow_entry_match(&key, foe))
			return -1;
		hnat_foe_entry_commit(foe, &entry, entry.udib1.state);
		return 0;
	}

hnat_entry_bind:
	if (hnat_fill_entry_vlans(&entry, hw_path))
		return -1;

	/* MapE LAN -> WAN in GMAC1 mode keeps VID 1 in place of the device tag */
	if (mape && IS_GMAC1_MODE) {
		if (entry.bfib1.vlan_layer > 1)
			return -1;
		entry.ipv4_hnapt.vlan1 = 1;
	}

	/* Fill Info Blk*/
	entry = ppe_fill_info_blk(entry, hw_path);

	if (dsa_bridge && !hnat_prepare_dsa_bridge(&key, &entry))
		return -1;

	if (IS_LAN_GRP(dev) || IS_WAN(dev)) { /* Forward to GMAC Ports */
		port_id = hnat_dsa_get_port(&master_dev);
		mac = hnat_get_mac(master_dev);
		if (mac && port_id >= 0 && bridge_hook && br_skb_has_local_vlan(skb))
			return -1;
		if (!mac && port_id >= 0 && bridge_hook && !dsa_bridge && !mape && !h_offset &&
		    hw_path->virt_dev == dev && hw_path->dev == dev &&
		    hnat_mxl_download(skb, dev, master_dev, &key, &entry)) {
			download = true;
			mac = hnat_priv->eth->mac[MTK_GMAC3_ID];
		}
		if (port_id >= 0 && hnat_dsa_fill_stag(dev, &entry, h_proto, mape) < 0)
			return -1;
		if (!mac || (port_id < 0 && netdev_uses_dsa(master_dev)))
			return -1;
		gmac = HNAT_GMAC_FP(mac->id);

		if (IS_WAN(dev) && mape_toggle && mape == 1) {
			if (dev->ifindex > UDF_PINGPONG_IFIDX)
				return -1;
			gmac = NR_PDMA_PORT;
			/* Set act_dp = wan_dev */
			entry.ipv4_hnapt.act_dp &= ~UDF_PINGPONG_IFIDX;
			entry.ipv4_hnapt.act_dp |= dev->ifindex & UDF_PINGPONG_IFIDX;
		}
	} else if (IS_EXT(dev) && (FROM_GE_PPD(skb) || FROM_GE_LAN_GRP(skb) ||
		   FROM_GE_WAN(skb) || FROM_GE_VIRTUAL(skb) || FROM_WED(skb) || FROM_EXT(skb))) {
		if (!hnat_priv->data->whnat && IS_GMAC1_MODE) {
			entry.bfib1.vpm = 1;
			entry.bfib1.vlan_layer = 1;

			if (FROM_GE_LAN(skb))
				entry.ipv4_hnapt.vlan1 = 1;
			else if (FROM_GE_WAN(skb) || FROM_GE_VIRTUAL(skb))
				entry.ipv4_hnapt.vlan1 = 2;
		}

		if (debug_level >= 7)
			trace_printk("learn of lan or wan(iif=%x) --> %s(ext)\n",
				     skb_hnat_iface(skb), dev->name);
		/* To CPU then stolen by pre-routing hant hook of LAN/WAN
		 * Current setting is PDMA RX.
		 */
		gmac = NR_PDMA_PORT;
		/* WDMA uses station metadata. Only the CPU return path needs
		 * an ifindex, and its seven-bit field must never alias a port.
		 */
		if (!whnat) {
			if (dev->ifindex > UDF_PINGPONG_IFIDX)
				return -1;
			if (IS_L2_BRIDGE(&entry)) {
				entry.l2_bridge.act_dp &= ~UDF_PINGPONG_IFIDX;
				entry.l2_bridge.act_dp |= dev->ifindex;
			} else if (IS_IPV4_GRP(&entry)) {
				entry.ipv4_hnapt.act_dp &= ~UDF_PINGPONG_IFIDX;
				entry.ipv4_hnapt.act_dp |= dev->ifindex;
			} else {
				entry.ipv6_5t_route.act_dp &= ~UDF_PINGPONG_IFIDX;
				entry.ipv6_5t_route.act_dp |= dev->ifindex;
			}
		}
	} else {
		gmac = -EINVAL;
	}

	if (gmac < 0) {
		if (debug_level >= 7)
			printk_ratelimited(KERN_WARNING
					   "Unknown case of dp, iif=%x --> %s\n",
					   skb_hnat_iface(skb), dev->name);
		return -1;
	}

	if (IS_HQOS_MODE || (skb->mark & HNAT_QDMA_QUEUE_MASK) >= MAX_PPPQ_QUEUE_NUM)
		qid = skb->mark & (HNAT_QDMA_QUEUE_MASK);
	else if (mac && IS_PPPQ_MODE && IS_PPPQ_PATH(dev, skb))
		qid = (port_id >= 0 && port_id < MTK_DSA_USER_PORT_MAX) ?
		      mac->dsa_queue_base + mac->dsa_port_rank[port_id] :
		      mac->id;
	else
		qid = 0;

	if (IS_PPPQ_MODE && IS_PPPQ_PATH(dev, skb) &&
	    port_id >= 0 && qid < MAX_PPPQ_QUEUE_NUM &&
	    qid + PPPQ_DSA_QUEUE_NUM < HNAT_QDMA_NUM_QUEUES &&
	    hnat_tcp_ack(skb, h_proto, h_offset))
		qid += PPPQ_DSA_QUEUE_NUM;

	if (IS_IPV4_GRP(&entry)) {
		entry.ipv4_hnapt.iblk2.dp = gmac & 0xf;
#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
		entry.ipv4_hnapt.iblk2.port_mg = 0;
#else
		entry.ipv4_hnapt.iblk2.port_mg =
			(hnat_priv->data->version == MTK_HNAT_V1_1) ? 0x3f : 0;
#endif
		if (qos_toggle) {
			if (hnat_priv->data->version == MTK_HNAT_V2 ||
			    hnat_priv->data->version == MTK_HNAT_V3) {
				entry.ipv4_hnapt.iblk2.qid = qid & 0x7f;
			} else {
				/* qid[5:0]= port_mg[1:0]+ qid[3:0] */
				entry.ipv4_hnapt.iblk2.qid = qid & 0xf;
				if (hnat_priv->data->version != MTK_HNAT_V1_1)
					entry.ipv4_hnapt.iblk2.port_mg |=
						((qid >> 4) & 0x3);

				if (((IS_EXT(dev) && (FROM_GE_LAN_GRP(skb) ||
				      FROM_GE_WAN(skb) || FROM_GE_VIRTUAL(skb))) ||
				      ((mape_toggle && mape == 1) && !FROM_EXT(skb))) &&
				      (!whnat)) {
					entry.ipv4_hnapt.sp_tag = htons(HQOS_MAGIC_TAG);
					entry.ipv4_hnapt.vlan1 = skb_hnat_entry(skb);
					entry.bfib1.vlan_layer = 1;
				}
			}

			if (FROM_EXT(skb) || skb_hnat_sport(skb) == NR_QDMA_PORT)
				entry.ipv4_hnapt.iblk2.fqos = 0;
			else {
#if defined(CONFIG_MEDIATEK_NETSYS_V3)
				entry.ipv4_hnapt.tport_id = HQOS_FLAG(dev, skb, qid) ?
							    NR_QDMA_TPORT : 0;
#endif
				entry.ipv4_hnapt.iblk2.fqos = HQOS_FLAG(dev, skb, qid) ? 1 : 0;
			}
		} else {
			entry.ipv4_hnapt.iblk2.fqos = 0;
		}
	} else if (IS_L2_BRIDGE(&entry)) {
		entry.l2_bridge.iblk2.dp = gmac & 0xf;
		entry.l2_bridge.iblk2.port_mg = 0;
		if (qos_toggle) {
			entry.l2_bridge.iblk2.qid = qid & 0x7f;
			if (FROM_EXT(skb) || skb_hnat_sport(skb) == NR_QDMA_PORT)
				entry.l2_bridge.iblk2.fqos = 0;
			else
				entry.l2_bridge.iblk2.fqos = HQOS_FLAG(dev, skb, qid) ? 1 : 0;
		} else {
			entry.l2_bridge.iblk2.fqos = 0;
		}
	} else {
		entry.ipv6_5t_route.iblk2.dp = gmac & 0xf;
#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
		entry.ipv6_5t_route.iblk2.port_mg = 0;
#else
		entry.ipv6_5t_route.iblk2.port_mg =
			(hnat_priv->data->version == MTK_HNAT_V1_1) ? 0x3f : 0;
#endif

		if (qos_toggle) {
			if (hnat_priv->data->version == MTK_HNAT_V2 ||
			    hnat_priv->data->version == MTK_HNAT_V3) {
				entry.ipv6_5t_route.iblk2.qid = qid & 0x7f;
			} else {
				/* qid[5:0]= port_mg[1:0]+ qid[3:0] */
				entry.ipv6_5t_route.iblk2.qid = qid & 0xf;
				if (hnat_priv->data->version != MTK_HNAT_V1_1)
					entry.ipv6_5t_route.iblk2.port_mg |=
								((qid >> 4) & 0x3);

				if (IS_EXT(dev) && (FROM_GE_LAN_GRP(skb) ||
				    FROM_GE_WAN(skb) || FROM_GE_VIRTUAL(skb)) &&
				    (!whnat)) {
					entry.ipv6_5t_route.sp_tag = htons(HQOS_MAGIC_TAG);
					entry.ipv6_5t_route.vlan1 = skb_hnat_entry(skb);
					entry.bfib1.vlan_layer = 1;
				}
			}

			if (FROM_EXT(skb) || skb_hnat_sport(skb) == NR_QDMA_PORT)
				entry.ipv6_5t_route.iblk2.fqos = 0;
			else {
#if defined(CONFIG_MEDIATEK_NETSYS_V3)
				switch (entry.bfib1.pkt_type) {
				case IPV4_MAP_E:
				case IPV4_MAP_T:
					entry.ipv4_mape.tport_id =
						HQOS_FLAG(dev, skb, qid) ? NR_QDMA_TPORT : 0;
					break;
				case IPV6_HNAPT:
				case IPV6_HNAT:
					entry.ipv6_hnapt.tport_id =
						HQOS_FLAG(dev, skb, qid) ? NR_QDMA_TPORT : 0;
					break;
				default:
					entry.ipv6_5t_route.tport_id =
						HQOS_FLAG(dev, skb, qid) ? NR_QDMA_TPORT : 0;
					break;
				}
#endif
				entry.ipv6_5t_route.iblk2.fqos = HQOS_FLAG(dev, skb, qid) ? 1 : 0;
			}
		} else {
			entry.ipv6_5t_route.iblk2.fqos = 0;
		}
	}

#if defined(CONFIG_MEDIATEK_NETSYS_V3)
	hnat_fill_offload_engine_entry(skb, &entry, dev);

	if (l4s_toggle && FROM_WED(skb) && !whnat) {
		/* TDMA replaces the physical destination with a TOPS index.
		 * Keep the DSA destination visible to link invalidation.
		 */
		if (port_id >= 0 && (gmac == NR_GMAC3_PORT || hnat_priv->dual_dsa))
			return -1;

		/* For MT7988 TOPS L4S feature, BIND WiFi -> ETH entry to TDMA port */
		if (IS_IPV4_GRP(&entry)) {
			entry.ipv4_hnapt.tops_entry = entry.ipv4_hnapt.iblk2.dp;
			entry.ipv4_hnapt.iblk2.dp = NR_TDMA_PORT;
			/* If the entry BIND to TOPS, don't enter QDMA(HQoS) path */
			entry.ipv4_hnapt.tport_id = 0;
			entry.ipv4_hnapt.iblk2.fqos = 0;
			entry.ipv4_hnapt.iblk2.qid = 0;

		} else {
			if (IS_IPV4_MAPE(&entry) || IS_IPV4_MAPT(&entry)) {
				entry.ipv4_mape.tops_entry = entry.ipv4_mape.iblk2.dp;
				entry.ipv4_mape.tport_id = 0;
			} else if (IS_IPV6_HNAT(&entry) || IS_IPV6_HNAPT(&entry)) {
				entry.ipv6_hnapt.tops_entry = entry.ipv6_hnapt.iblk2.dp;
				entry.ipv6_hnapt.tport_id = 0;
			} else {
				entry.ipv6_5t_route.tops_entry = entry.ipv6_5t_route.iblk2.dp;
				entry.ipv6_5t_route.tport_id = 0;
			}
			entry.ipv6_5t_route.iblk2.dp = NR_TDMA_PORT;
			/* If the entry BIND to TOPS, don't enter QDMA(HQoS) path */
			entry.ipv6_5t_route.iblk2.fqos = 0;
			entry.ipv6_5t_route.iblk2.qid = 0;
		}
	}
#endif

	/* The INFO2.port_mg and 2nd VLAN ID fields of PPE entry are redefined
	 * by Wi-Fi whnat engine. These data and INFO2.dp will be updated and
	 * the entry is set to BIND state in mtk_sw_nat_hook_tx().
	 */
	if (whnat)
		return hnat_stage_wdma(skb, foe, &entry, hw_path->eth_dest, generation);

	if (mcast_hook_toggle && hnat_mcast_chk_blist(&entry))
		return NF_ACCEPT;

	eth = eth_hdr(skb);
	if (mcast_hook_toggle && is_multicast_ether_addr(eth->h_dest)) {
		if (hnat_mcast_foe_bind_handle(eth->h_dest, skb_hnat_ppe(skb),
			skb_hnat_entry(skb), &entry, skb->dev->ifindex))
			return NF_ACCEPT;
	}

	if (!spin_trylock_bh(&hnat_priv->entry_lock))
		return -1;
	/* Final check if the entry is not in UNBIND state,
	 * we should not modify it right now.
	 */
	if (unlikely(!hnat_can_bind(generation) || foe->udib1.state != UNBIND ||
		     (download && READ_ONCE(hnat_priv->mxl_blocked)) ||
		     !hnat_flow_entry_match(&key, foe))) {
		spin_unlock_bh(&hnat_priv->entry_lock);
		return -1;
	}
	if (download)
		hnat_priv->mxl_bound = true;
	hnat_foe_entry_commit(foe, &entry, BIND);
	spin_unlock_bh(&hnat_priv->entry_lock);

	if (debug_level >= 7)
		entry_detail(skb_hnat_ppe(skb), skb_hnat_entry(skb));

	if (hnat_bind_callback && IS_HNAT_API_SUPPORTED(&entry))
		hnat_trigger_callback(hnat_bind_callback, skb);

	/* reset statistic for this entry */
	if (hnat_priv->data->per_flow_accounting &&
	    skb_hnat_entry(skb) < hnat_priv->foe_etry_num &&
	    skb_hnat_ppe(skb) < CFG_PPE_NUM) {
		memset(&hnat_priv->acct[skb_hnat_ppe(skb)][skb_hnat_entry(skb)],
		       0, sizeof(struct hnat_accounting));
		ct = nf_ct_get(skb, &ctinfo);
		if (ct)
			hnat_priv->acct[skb_hnat_ppe(skb)][skb_hnat_entry(skb)].zone = ct->zone;
	}

	return 0;
}

int mtk_sw_nat_hook_tx(struct sk_buff *skb, int gmac_no)
{
	struct foe_entry *hw_entry, entry;
	u32 generation;
	struct ethhdr *eth;
	struct nf_conn *ct;
	enum ip_conntrack_info ctinfo;
	struct flow_offload_hw_path hw_path = {};

	if (!is_magic_tag_valid(skb) ||
	    skb_hnat_alg(skb) || !is_hnat_info_filled(skb) ||
	    !skb_hnat_is_hashed(skb) || skb_hnat_ppe(skb) >= CFG_PPE_NUM)
		return NF_ACCEPT;

	hw_entry = &hnat_priv->foe_table_cpu[skb_hnat_ppe(skb)][skb_hnat_entry(skb)];

	if (debug_level >= 7)
		trace_printk(
			"[%s]entry=%x reason=%x gmac_no=%x wdmaid=%x rxid=%x wcid=%x bssid=%x\n",
			__func__, skb_hnat_entry(skb), skb_hnat_reason(skb), gmac_no,
			skb_hnat_wdma_id(skb), skb_hnat_bss_id(skb),
			skb_hnat_wc_id(skb), skb_hnat_rx_id(skb));

	if ((gmac_no != NR_WDMA0_PORT) && (gmac_no != NR_WDMA1_PORT) &&
	    (gmac_no != NR_WDMA2_PORT) && (gmac_no != NR_WHNAT_WDMA_PORT))
		return NF_ACCEPT;

	if (unlikely(!skb_mac_header_was_set(skb)))
		return NF_ACCEPT;

	if (!skb_hnat_reason_ready_bind(skb))
		return NF_ACCEPT;

	if (!hnat_take_wdma(skb, hw_entry, &entry, &generation))
		return NF_ACCEPT;

	eth = eth_hdr(skb);

	/* not bind multicast if PPE mcast not enable */
	if (!mcast_hook_toggle) {
		if (is_multicast_ether_addr(eth->h_dest))
			return NF_ACCEPT;

		if (IS_L2_BRIDGE(&entry))
			entry.l2_bridge.iblk2.mcast = 0;
		else if (IS_IPV4_GRP(&entry))
			entry.ipv4_hnapt.iblk2.mcast = 0;
		else
			entry.ipv6_5t_route.iblk2.mcast = 0;
	}

	/* Some mt_wifi virtual interfaces, such as apcli,
	 * will change the smac for specail purpose.
	 */
	switch ((int)entry.bfib1.pkt_type) {
	case L2_BRIDGE:
		entry.l2_bridge.new_smac_hi = get_unaligned_be32(eth->h_source);
		entry.l2_bridge.new_smac_lo = get_unaligned_be16(eth->h_source + 4);
		break;
	case IPV4_HNAPT:
	case IPV4_HNAT:
		/*
		 * skip if packet is an encap tnl packet or it may
		 * screw up inner mac header
		 */
		if (skb_hnat_tops(skb) && skb_hnat_is_encap(skb))
			break;
		entry.ipv4_hnapt.smac_hi = swab32(*((u32 *)eth->h_source));
		entry.ipv4_hnapt.smac_lo = swab16(*((u16 *)&eth->h_source[4]));
		break;
	case IPV4_DSLITE:
	case IPV4_MAP_E:
	case IPV6_6RD:
	case IPV6_5T_ROUTE:
	case IPV6_3T_ROUTE:
	case IPV6_HNAPT:
	case IPV6_HNAT:
		entry.ipv6_5t_route.smac_hi = swab32(*((u32 *)eth->h_source));
		entry.ipv6_5t_route.smac_lo = swab16(*((u16 *)&eth->h_source[4]));
		break;
	}

	/* rebuild the entry's VLANs from the skb's own tags */
	if (hnat_get_vlan_tags(skb, &hw_path, NULL, NULL) ||
	    hnat_fill_entry_vlans(&entry, &hw_path)) {
		if (debug_level >= 7)
			pr_warn_ratelimited("Unsupported PPE VLAN layer in WiFiTx\n");
		return NF_ACCEPT;
	}

	/* MT7622 wifi hw_nat not support QoS */
	if (IS_IPV4_GRP(&entry)) {
		entry.ipv4_hnapt.iblk2.fqos = 0;
		if ((hnat_priv->data->version == MTK_HNAT_V1_2 &&
		     gmac_no == NR_WHNAT_WDMA_PORT) ||
		    ((hnat_priv->data->version == MTK_HNAT_V2 ||
		      hnat_priv->data->version == MTK_HNAT_V3) &&
		     (gmac_no == NR_WDMA0_PORT || gmac_no == NR_WDMA1_PORT ||
		      gmac_no == NR_WDMA2_PORT))) {
			entry.ipv4_hnapt.winfo.bssid = skb_hnat_bss_id(skb);
			entry.ipv4_hnapt.winfo.wcid = skb_hnat_wc_id(skb);
#if defined(CONFIG_MEDIATEK_NETSYS_V3)
			entry.ipv4_hnapt.tport_id = IS_HQOS_DL_MODE ? NR_QDMA_TPORT : 0;
			entry.ipv4_hnapt.iblk2.fqos = IS_HQOS_DL_MODE ? 1 : 0;
			entry.ipv4_hnapt.iblk2.rxid = skb_hnat_rx_id(skb);
			entry.ipv4_hnapt.iblk2.winfoi = 1;
			entry.ipv4_hnapt.winfo_pao.usr_info =
				skb_hnat_usr_info(skb);
			entry.ipv4_hnapt.winfo_pao.tid = skb_hnat_tid(skb);
			entry.ipv4_hnapt.winfo_pao.is_fixedrate =
				skb_hnat_is_fixedrate(skb);
			entry.ipv4_hnapt.winfo_pao.is_prior =
				skb_hnat_is_prior(skb);
			entry.ipv4_hnapt.winfo_pao.is_sp = skb_hnat_is_sp(skb);
			entry.ipv4_hnapt.winfo_pao.hf = skb_hnat_hf(skb);
			entry.ipv4_hnapt.winfo_pao.amsdu = skb_hnat_amsdu(skb);
#elif defined(CONFIG_MEDIATEK_NETSYS_V2)
			entry.ipv4_hnapt.iblk2.fqos = IS_HQOS_DL_MODE ? 1 : 0;
			entry.ipv4_hnapt.iblk2.rxid = skb_hnat_rx_id(skb);
			entry.ipv4_hnapt.iblk2.winfoi = 1;
#else
			entry.ipv4_hnapt.winfo.rxid = skb_hnat_rx_id(skb);
			entry.ipv4_hnapt.iblk2w.winfoi = 1;
			entry.ipv4_hnapt.iblk2w.wdmaid = skb_hnat_wdma_id(skb);
#endif
		} else {
			if (IS_GMAC1_MODE && !hnat_dsa_is_enable(hnat_priv)) {
				entry.bfib1.vpm = 1;
				entry.bfib1.vlan_layer = 1;

				if (FROM_GE_LAN_GRP(skb))
					entry.ipv4_hnapt.vlan1 = 1;
				else if (FROM_GE_WAN(skb) || FROM_GE_VIRTUAL(skb))
					entry.ipv4_hnapt.vlan1 = 2;
			}

			if (IS_HQOS_MODE &&
			    (FROM_GE_LAN_GRP(skb) || FROM_GE_WAN(skb) || FROM_GE_VIRTUAL(skb))) {
				entry.bfib1.vpm = 0;
				entry.bfib1.vlan_layer = 1;
				entry.ipv4_hnapt.sp_tag = htons(HQOS_MAGIC_TAG);
				entry.ipv4_hnapt.vlan1 = skb_hnat_entry(skb);
				entry.ipv4_hnapt.iblk2.fqos = 1;
			}
		}
		entry.ipv4_hnapt.iblk2.dp = gmac_no & 0xf;
#if defined(CONFIG_MEDIATEK_NETSYS_V3)
	} else if (IS_IPV6_HNAPT(&entry) || IS_IPV6_HNAT(&entry)) {
		entry.ipv6_hnapt.iblk2.dp = gmac_no & 0xf;
		entry.ipv6_hnapt.iblk2.rxid = skb_hnat_rx_id(skb);
		entry.ipv6_hnapt.iblk2.winfoi = 1;

		entry.ipv6_hnapt.winfo.bssid = skb_hnat_bss_id(skb);
		entry.ipv6_hnapt.winfo.wcid = skb_hnat_wc_id(skb);
		entry.ipv6_hnapt.winfo_pao.usr_info = skb_hnat_usr_info(skb);
		entry.ipv6_hnapt.winfo_pao.tid = skb_hnat_tid(skb);
		entry.ipv6_hnapt.winfo_pao.is_fixedrate =
			skb_hnat_is_fixedrate(skb);
		entry.ipv6_hnapt.winfo_pao.is_prior = skb_hnat_is_prior(skb);
		entry.ipv6_hnapt.winfo_pao.is_sp = skb_hnat_is_sp(skb);
		entry.ipv6_hnapt.winfo_pao.hf = skb_hnat_hf(skb);
		entry.ipv6_hnapt.winfo_pao.amsdu = skb_hnat_amsdu(skb);
		entry.ipv6_hnapt.tport_id = IS_HQOS_DL_MODE ? NR_QDMA_TPORT : 0;
		entry.ipv6_hnapt.iblk2.fqos = IS_HQOS_DL_MODE ? 1 : 0;
	} else if (IS_L2_BRIDGE(&entry)) {
		entry.l2_bridge.iblk2.dp = gmac_no & 0xf;
		entry.l2_bridge.iblk2.rxid = skb_hnat_rx_id(skb);
		entry.l2_bridge.iblk2.winfoi = 1;

		entry.l2_bridge.winfo.bssid = skb_hnat_bss_id(skb);
		entry.l2_bridge.winfo.wcid = skb_hnat_wc_id(skb);
		entry.l2_bridge.winfo_pao.usr_info =
			skb_hnat_usr_info(skb);
		entry.l2_bridge.winfo_pao.tid = skb_hnat_tid(skb);
		entry.l2_bridge.winfo_pao.is_fixedrate =
			skb_hnat_is_fixedrate(skb);
		entry.l2_bridge.winfo_pao.is_prior = skb_hnat_is_prior(skb);
		entry.l2_bridge.winfo_pao.is_sp = skb_hnat_is_sp(skb);
		entry.l2_bridge.winfo_pao.hf = skb_hnat_hf(skb);
		entry.l2_bridge.winfo_pao.amsdu = skb_hnat_amsdu(skb);
		entry.l2_bridge.iblk2.fqos = IS_HQOS_DL_MODE ? 1 : 0;
#endif
	} else {
		entry.ipv6_5t_route.iblk2.fqos = 0;
		if ((hnat_priv->data->version == MTK_HNAT_V1_2 &&
		     gmac_no == NR_WHNAT_WDMA_PORT) ||
		    ((hnat_priv->data->version == MTK_HNAT_V2 ||
		      hnat_priv->data->version == MTK_HNAT_V3) &&
		     (gmac_no == NR_WDMA0_PORT || gmac_no == NR_WDMA1_PORT ||
		      gmac_no == NR_WDMA2_PORT))) {
#if defined(CONFIG_MEDIATEK_NETSYS_V3)
			switch (entry.bfib1.pkt_type) {
			case IPV4_MAP_E:
			case IPV4_MAP_T:
				entry.ipv4_mape.winfo.bssid = skb_hnat_bss_id(skb);
				entry.ipv4_mape.winfo.wcid = skb_hnat_wc_id(skb);
				entry.ipv4_mape.tport_id = IS_HQOS_DL_MODE ? NR_QDMA_TPORT : 0;
				entry.ipv4_mape.iblk2.fqos = IS_HQOS_DL_MODE ? 1 : 0;
				entry.ipv4_mape.iblk2.rxid = skb_hnat_rx_id(skb);
				entry.ipv4_mape.iblk2.winfoi = 1;
				entry.ipv4_mape.winfo_pao.usr_info =
					skb_hnat_usr_info(skb);
				entry.ipv4_mape.winfo_pao.tid =
					skb_hnat_tid(skb);
				entry.ipv4_mape.winfo_pao.is_fixedrate =
					skb_hnat_is_fixedrate(skb);
				entry.ipv4_mape.winfo_pao.is_prior =
					skb_hnat_is_prior(skb);
				entry.ipv4_mape.winfo_pao.is_sp =
					skb_hnat_is_sp(skb);
				entry.ipv4_mape.winfo_pao.hf =
					skb_hnat_hf(skb);
				entry.ipv4_mape.winfo_pao.amsdu =
					skb_hnat_amsdu(skb);
				break;
			default:
				entry.ipv6_5t_route.winfo.bssid = skb_hnat_bss_id(skb);
				entry.ipv6_5t_route.winfo.wcid = skb_hnat_wc_id(skb);
				entry.ipv6_5t_route.tport_id = IS_HQOS_DL_MODE ? NR_QDMA_TPORT : 0;
				entry.ipv6_5t_route.iblk2.fqos = IS_HQOS_DL_MODE ? 1 : 0;
				entry.ipv6_5t_route.iblk2.rxid = skb_hnat_rx_id(skb);
				entry.ipv6_5t_route.iblk2.winfoi = 1;
				entry.ipv6_5t_route.winfo_pao.usr_info =
					skb_hnat_usr_info(skb);
				entry.ipv6_5t_route.winfo_pao.tid =
					skb_hnat_tid(skb);
				entry.ipv6_5t_route.winfo_pao.is_fixedrate =
					skb_hnat_is_fixedrate(skb);
				entry.ipv6_5t_route.winfo_pao.is_prior =
					skb_hnat_is_prior(skb);
				entry.ipv6_5t_route.winfo_pao.is_sp =
					skb_hnat_is_sp(skb);
				entry.ipv6_5t_route.winfo_pao.hf =
					skb_hnat_hf(skb);
				entry.ipv6_5t_route.winfo_pao.amsdu =
					skb_hnat_amsdu(skb);
				break;
			}
#elif defined(CONFIG_MEDIATEK_NETSYS_V2)
			entry.ipv6_5t_route.iblk2.fqos = IS_HQOS_DL_MODE ? 1 : 0;
			entry.ipv6_5t_route.winfo.bssid = skb_hnat_bss_id(skb);
			entry.ipv6_5t_route.winfo.wcid = skb_hnat_wc_id(skb);
			entry.ipv6_5t_route.iblk2.rxid = skb_hnat_rx_id(skb);
			entry.ipv6_5t_route.iblk2.winfoi = 1;
#else
			entry.ipv6_5t_route.winfo.bssid = skb_hnat_bss_id(skb);
			entry.ipv6_5t_route.winfo.wcid = skb_hnat_wc_id(skb);
			entry.ipv6_5t_route.winfo.rxid = skb_hnat_rx_id(skb);
			entry.ipv6_5t_route.iblk2w.winfoi = 1;
			entry.ipv6_5t_route.iblk2w.wdmaid = skb_hnat_wdma_id(skb);
#endif
		} else {
			if (IS_GMAC1_MODE && !hnat_dsa_is_enable(hnat_priv)) {
				entry.bfib1.vpm = 1;
				entry.bfib1.vlan_layer = 1;

				if (FROM_GE_LAN_GRP(skb))
					entry.ipv6_5t_route.vlan1 = 1;
				else if (FROM_GE_WAN(skb) || FROM_GE_VIRTUAL(skb))
					entry.ipv6_5t_route.vlan1 = 2;
			}

			if (IS_HQOS_MODE &&
			    (FROM_GE_LAN_GRP(skb) || FROM_GE_WAN(skb) || FROM_GE_VIRTUAL(skb))) {
				entry.bfib1.vpm = 0;
				entry.bfib1.vlan_layer = 1;
				entry.ipv6_5t_route.sp_tag = htons(HQOS_MAGIC_TAG);
				entry.ipv6_5t_route.vlan1 = skb_hnat_entry(skb);
				entry.ipv6_5t_route.iblk2.fqos = 1;
			}
		}
		entry.ipv6_5t_route.iblk2.dp = gmac_no & 0xf;
	}

#if defined(CONFIG_MEDIATEK_NETSYS_V3)
	hnat_fill_offload_engine_entry(skb, &entry, NULL);
#endif

	if (mcast_hook_toggle && hnat_mcast_chk_blist(&entry))
		return NF_ACCEPT;

	if (mcast_hook_toggle && is_multicast_ether_addr(eth->h_dest)) {
		if (hnat_mcast_foe_bind_handle(eth->h_dest, skb_hnat_ppe(skb),
			skb_hnat_entry(skb), &entry, skb->dev->ifindex))
			return NF_ACCEPT;
	}

	spin_lock_bh(&hnat_priv->entry_lock);
	/* Final check if the entry is not in UNBIND state,
	 * we should not modify it right now.
	 */
	if (unlikely(!hnat_can_bind(generation) || hw_entry->udib1.state != UNBIND ||
		     !hnat_flow_entry_match(&entry, hw_entry))) {
		spin_unlock_bh(&hnat_priv->entry_lock);
		return NF_ACCEPT;
	}
	hnat_foe_entry_commit(hw_entry, &entry, BIND);
	spin_unlock_bh(&hnat_priv->entry_lock);

	if (debug_level >= 7)
		entry_detail(skb_hnat_ppe(skb), skb_hnat_entry(skb));

	if (hnat_bind_callback && IS_HNAT_API_SUPPORTED(&entry))
		hnat_trigger_callback(hnat_bind_callback, skb);

	/* reset statistic for this entry */
	if (hnat_priv->data->per_flow_accounting) {
		memset(&hnat_priv->acct[skb_hnat_ppe(skb)][skb_hnat_entry(skb)],
			0, sizeof(struct hnat_accounting));
		ct = nf_ct_get(skb, &ctinfo);
		if (ct)
			hnat_priv->acct[skb_hnat_ppe(skb)][skb_hnat_entry(skb)].zone = ct->zone;
	}

#if defined(CONFIG_MEDIATEK_NETSYS_V3)
	if (debug_level >= 7) {
		pr_info("%s %d dp:%d rxid:%d tid:%d usr_info:%d bssid:%d wcid:%d hsh-idx:%d sp:%d\n",
			__func__, __LINE__,
			gmac_no, skb_hnat_rx_id(skb), skb_hnat_tid(skb),
			skb_hnat_usr_info(skb), skb_hnat_bss_id(skb),
			skb_hnat_wc_id(skb), skb_hnat_entry(skb),
			skb_hnat_sport(skb));

	}
#endif
	return NF_ACCEPT;
}

int mtk_sw_nat_hook_rx(struct sk_buff *skb)
{
	if (!IS_SPACE_AVAILABLE_HEAD(skb))
		return NF_ACCEPT;
	if (!FROM_WED(skb)) {
		skb_hnat_magic_tag(skb) = 0;
		return NF_ACCEPT;
	}

	skb_hnat_alg(skb) = 0;
	skb_hnat_filled(skb) = 0;
	skb_hnat_set_tops(skb, 0);
	skb_hnat_set_cdrt(skb, 0);
	skb_hnat_set_is_pppoe(skb, 0);
	skb_hnat_set_is_decrypt(skb, 0);
	skb_hnat_set_ppe_id(skb, 0);
	skb_hnat_magic_tag(skb) = HNAT_MAGIC_TAG;

	if (skb_hnat_iface(skb) == FOE_MAGIC_WED0)
		skb_hnat_sport(skb) = NR_WDMA0_PORT;
	else if (skb_hnat_iface(skb) == FOE_MAGIC_WED1)
		skb_hnat_sport(skb) = NR_WDMA1_PORT;
	else if (skb_hnat_iface(skb) == FOE_MAGIC_WED2)
		skb_hnat_sport(skb) = NR_WDMA2_PORT;

	return NF_ACCEPT;
}

void mtk_ppe_dev_register_hook(struct net_device *dev)
{
	struct extdev_entry *ext_entry;
	int i;

	guard(mutex)(&hnat_priv->if_lock);
	if (dev->reg_state != NETREG_REGISTERED || !net_eq(dev_net(dev), &init_net))
		return;

	for (i = 1; i < MAX_IF_NUM; i++) {
		if (hnat_priv->wifi_hook_if[i] == dev)
			return;
		if (!hnat_priv->wifi_hook_if[i])
			break;
	}
	if (i == MAX_IF_NUM)
		return;

	if (find_extif_from_devname(dev->name)) {
		if (extif_set_dev(dev) < 0)
			return;
	} else {
		ext_entry = kzalloc(sizeof(*ext_entry), GFP_KERNEL);
		if (!ext_entry)
			return;
		strscpy(ext_entry->name, dev->name, IFNAMSIZ);
		dev_hold(dev);
		ext_entry->dev = dev;
		if (ext_if_add(ext_entry)) {
			dev_put(dev);
			kfree(ext_entry);
			return;
		}
	}

	dev_hold(dev);
	WRITE_ONCE(hnat_priv->wifi_hook_if[i], dev);
}

void mtk_ppe_dev_unregister_hook(struct net_device *dev)
{
	int i, last;

	guard(mutex)(&hnat_priv->if_lock);
	i = get_wifi_hook_if_index_from_dev(dev);
	if (i) {
		/* Keep the active radios contiguous for packet-path lookups. */
		for (last = i; last + 1 < MAX_IF_NUM && hnat_priv->wifi_hook_if[last + 1]; last++)
			;
		if (last != i)
			WRITE_ONCE(hnat_priv->wifi_hook_if[i], hnat_priv->wifi_hook_if[last]);
		WRITE_ONCE(hnat_priv->wifi_hook_if[last], NULL);
		dev_put(dev);
	}
	extif_put_dev(dev);
}

static unsigned int mtk_hnat_accel_type(struct sk_buff *skb)
{
	struct dst_entry *dst;
	struct nf_conn *ct;
	enum ip_conntrack_info ctinfo;
	const struct nf_conn_help *help;

	/* Do not accelerate 1st round of xfrm flow, and 2nd round of xfrm flow
	 * is from local_out which is also filtered in sanity check.
	 */
	dst = skb_dst(skb);
	if (dst && dst_xfrm(dst) &&
	    (!mtk_crypto_offloadable || !mtk_crypto_offloadable(skb)))
		return 0;

	ct = nf_ct_get(skb, &ctinfo);
	if (!ct)
		return 1;

	/* rcu_read_lock()ed by nf_hook_slow */
	help = nfct_help(ct);
	if (help && rcu_dereference(help->helper))
		return 0;

	return 1;
}

static void mtk_hnat_dscp_update(struct sk_buff *skb, struct foe_entry *entry)
{
	u8 old_inner_dsfield = 0, new_inner_dsfield = 0;
	struct hnat_info_blk2 *iblk2;
	u8 new_dsfield, old_dsfield;
	u16 h_proto, h_offset = 0;
	struct iphdr *inner_iph;
	bool relearn;
	void *nh;
	int ret;

	ret = hnat_get_hdr_protocol(skb, &h_offset, NULL);
	if (ret < 0)
		return;
	h_proto = ret;
	nh = skb_network_header(skb) + h_offset;

	spin_lock_bh(&hnat_priv->entry_lock);

	if (!entry_hnat_is_bound(entry))
		goto unlock;

	/* follow skb_to_hnat_info() and mtk_464xlat_fill_l3() */
	switch (h_proto) {
	case ETH_P_IP:
		new_dsfield = ipv4_get_dsfield(nh);
		if (IS_IPV4_GRP(entry)) {
			iblk2 = &entry->ipv4_hnapt.iblk2;
			old_dsfield = iblk2->dscp;
		} else if (IS_IPV4_DSLITE(entry) || IS_IPV4_MAPE(entry)) {
			/* DS-Lite/MAP-E WAN->LAN */
			iblk2 = &entry->ipv4_dslite.iblk2;
			old_dsfield = iblk2->dscp;
		} else if (IS_IPV6_6RD(entry)) {
			/* 6RD LAN->WAN, 464XLAT WAN->LAN */
			iblk2 = &entry->ipv6_6rd.iblk2;
			old_dsfield = entry->ipv6_6rd.dscp;
		} else {
			goto unlock;
		}
		break;
	case ETH_P_IPV6:
		new_dsfield = ipv6_get_dsfield(nh);
		if (IS_IPV6_3T_ROUTE(entry) || IS_IPV6_5T_ROUTE(entry) ||
		    IS_IPV6_HNAPT(entry) || IS_IPV6_HNAT(entry) ||
		    IS_IPV6_6RD(entry)) {
			/* 6RD here is WAN->LAN */
			iblk2 = &entry->ipv6_5t_route.iblk2;
			old_dsfield = iblk2->dscp;
		} else if (IS_IPV4_DSLITE(entry) || IS_IPV4_MAPE(entry)) {
			/* DS-Lite/MAP-E LAN->WAN, 464XLAT LAN->WAN */
			iblk2 = &entry->ipv4_dslite.iblk2;
			/* reverse of ppe_fill_flow_lbl() */
			old_dsfield = entry->ipv4_dslite.priority << 4 |
				      entry->ipv4_dslite.flow_lbl[2] >> 4;

			/* MAP-E also records the inner IPv4 header */
			if (IS_IPV4_MAPE(entry) &&
			    ((struct ipv6hdr *)nh)->nexthdr == NEXTHDR_IPIP) {
				old_inner_dsfield = iblk2->dscp;
				inner_iph = nh + sizeof(struct ipv6hdr);
				if ((u8 *)(inner_iph + 1) > skb_tail_pointer(skb) ||
				    inner_iph->version != 4 || inner_iph->ihl < 5)
					goto unlock;
				new_inner_dsfield = ipv4_get_dsfield(inner_iph);
			}
		} else {
			goto unlock;
		}
		break;
	default:
		goto unlock;
	}

	if (new_dsfield == old_dsfield && new_inner_dsfield == old_inner_dsfield)
		goto unlock;

	/* re-learn WiFi entry so that TID follows the new DSCP,
	 * ECN alone doesn't matter
	 */
	relearn = iblk2->winfoi &&
		  inet_dsfield_to_dscp(new_dsfield) != inet_dsfield_to_dscp(old_dsfield);
	if (relearn) {
		__entry_delete(entry);
	} else {
		if (h_proto == ETH_P_IP && IS_IPV6_6RD(entry)) {
			/* 6RD LAN->WAN, 464XLAT WAN->LAN */
			entry->ipv6_6rd.dscp = new_dsfield;
			/* only V2 and older keep the TOS inside the checksum base */
			if (hnat_priv->data->version <= MTK_HNAT_V2)
				entry->ipv6_6rd.hdr_chksum = ppe_get_chkbase(nh);
		} else if (h_proto == ETH_P_IPV6 &&
			   (IS_IPV4_DSLITE(entry) || IS_IPV4_MAPE(entry))) {
			/* DS-Lite/MAP-E LAN->WAN, 464XLAT LAN->WAN */
			entry->ipv4_dslite.priority = ((struct ipv6hdr *)nh)->priority;
			ppe_fill_flow_lbl(entry, nh);
			/* MAP-E inner IPv4 header */
			if (new_inner_dsfield != old_inner_dsfield)
				iblk2->dscp = new_inner_dsfield;
		} else {
			iblk2->dscp = new_dsfield;
		}
		dma_wmb();
	}

	spin_unlock_bh(&hnat_priv->entry_lock);

	if (debug_level >= 7)
		pr_info("%s %d update entry idx=%d\n", __func__, __LINE__,
			skb_hnat_entry(skb));

	if (relearn && debug_level >= 2)
		pr_info("[%s]: delete entry idx = %d_%d, dscp %d->%d, re-learn TID\n",
			__func__, skb_hnat_ppe(skb), skb_hnat_entry(skb),
			FIELD_GET(INET_DSCP_MASK, old_dsfield),
			FIELD_GET(INET_DSCP_MASK, new_dsfield));

	/* clear HWNAT cache */
	hnat_cache_clr(skb_hnat_ppe(skb));
	return;

unlock:
	spin_unlock_bh(&hnat_priv->entry_lock);
}

static int mtk_464xlat_fill_mac(struct foe_entry *entry, struct sk_buff *skb,
				const struct net_device *out, bool l2w)
{
	const struct in6_addr *ipv6_nexthop;
	struct dst_entry *dst = skb_dst(skb);
	struct neighbour *neigh = NULL;
	struct rtable *rt = (struct rtable *)dst;
	char ha[ETH_ALEN] __aligned(4);
	u32 nexthop;

	if (!dst || dst->dev->addr_len != ETH_ALEN)
		return -1;

	rcu_read_lock_bh();
	if (l2w) {
		ipv6_nexthop = rt6_nexthop((struct rt6_info *)dst,
					   &ipv6_hdr(skb)->daddr);
		neigh = __ipv6_neigh_lookup_noref(dst->dev, ipv6_nexthop);
		if (unlikely(!neigh)) {
			dev_notice(hnat_priv->dev, "%s:No neigh (daddr=%pI6)\n",
				   __func__, &ipv6_hdr(skb)->daddr);
			rcu_read_unlock_bh();
			return -1;
		}
	} else {
		nexthop = (__force u32)rt_nexthop(rt, ip_hdr(skb)->daddr);
		neigh = __ipv4_neigh_lookup_noref(dst->dev, nexthop);
		if (unlikely(!neigh)) {
			dev_notice(hnat_priv->dev, "%s:No neigh (daddr=%pI4)\n",
				   __func__, &ip_hdr(skb)->daddr);
			rcu_read_unlock_bh();
			return -1;
		}
	}
	if (!(READ_ONCE(neigh->nud_state) & NUD_VALID)) {
		rcu_read_unlock_bh();
		return -1;
	}
	neigh_ha_snapshot(ha, neigh, dst->dev);
	rcu_read_unlock_bh();

	entry->ipv4_dslite.dmac_hi = swab32(*((u32 *)ha));
	entry->ipv4_dslite.dmac_lo = swab16(*((u16 *)&ha[4]));
	entry->ipv4_dslite.smac_hi = swab32(*((u32 *)out->dev_addr));
	entry->ipv4_dslite.smac_lo = swab16(*((u16 *)&out->dev_addr[4]));

	return 0;
}

static int mtk_464xlat_get_key(struct sk_buff *skb, struct foe_entry *key, bool l2w)
{
	struct in6_addr addr_v6, prefix;
	struct ipv6hdr *ip6h;
	struct iphdr *iph;
	struct tcpudphdr *pptr, _ports;
	u32 addr, protoff;

	if (l2w) {
		ip6h = ipv6_hdr(skb);
		if (ip6h->nexthdr != IPPROTO_TCP && ip6h->nexthdr != IPPROTO_UDP)
			return -1;
		key->bfib1.udp = ip6h->nexthdr == IPPROTO_UDP;
		if (mtk_ppe_get_xlat_v4_by_v6(&ip6h->daddr, &addr))
			return -1;
		protoff = IPV6_HDR_LEN;

		key->bfib1.pkt_type = IPV4_HNAPT;
		key->ipv4_hnapt.sip = ntohl(ip6h->saddr.s6_addr32[3]);
		key->ipv4_hnapt.dip = ntohl(addr);
	} else {
		iph = ip_hdr(skb);
		if (ip_is_fragment(iph) ||
		    (iph->protocol != IPPROTO_TCP && iph->protocol != IPPROTO_UDP))
			return -1;
		key->bfib1.udp = iph->protocol == IPPROTO_UDP;
		if (mtk_ppe_get_xlat_v6_by_v4(&iph->saddr, &addr_v6, &prefix))
			return -1;

		protoff = iph->ihl * 4;

		key->bfib1.pkt_type = IPV6_5T_ROUTE;
		key->ipv6_5t_route.ipv6_sip0 = ntohl(addr_v6.s6_addr32[0]);
		key->ipv6_5t_route.ipv6_sip1 = ntohl(addr_v6.s6_addr32[1]);
		key->ipv6_5t_route.ipv6_sip2 = ntohl(addr_v6.s6_addr32[2]);
		key->ipv6_5t_route.ipv6_sip3 = ntohl(addr_v6.s6_addr32[3]);
		key->ipv6_5t_route.ipv6_dip0 = ntohl(prefix.s6_addr32[0]);
		key->ipv6_5t_route.ipv6_dip1 = ntohl(prefix.s6_addr32[1]);
		key->ipv6_5t_route.ipv6_dip2 = ntohl(prefix.s6_addr32[2]);
		key->ipv6_5t_route.ipv6_dip3 = ntohl(iph->daddr);
	}

	pptr = skb_header_pointer(skb, skb_network_offset(skb) + protoff,
				  sizeof(_ports), &_ports);
	if (unlikely(!pptr))
		return -1;

	if (l2w) {
		key->ipv4_hnapt.sport = ntohs(pptr->src);
		key->ipv4_hnapt.dport = ntohs(pptr->dst);
	} else {
		key->ipv6_5t_route.sport = ntohs(pptr->src);
		key->ipv6_5t_route.dport = ntohs(pptr->dst);
	}

	return 0;
}

static void mtk_464xlat_fill_info1(struct foe_entry *entry,
				   struct sk_buff *skb, bool l2w)
{
	entry->bfib1.cah = 1;
	entry->bfib1.ttl = 1;

	if (l2w) {
		entry->bfib1.pkt_type = IPV4_DSLITE;
		entry->bfib1.udp = ipv6_hdr(skb)->nexthdr ==
				   IPPROTO_UDP ? 1 : 0;
	} else {
		entry->bfib1.pkt_type = IPV6_6RD;
		entry->bfib1.udp = ip_hdr(skb)->protocol ==
				   IPPROTO_UDP ? 1 : 0;
	}
}

static void mtk_464xlat_fill_info2(struct foe_entry *entry, bool l2w)
{
	entry->ipv4_dslite.iblk2.mibf = 1;
	entry->ipv4_dslite.iblk2.port_ag = 0xF;

	if (l2w)
		entry->ipv4_dslite.iblk2.dp = NR_GMAC2_PORT;
	else
		entry->ipv6_6rd.iblk2.dp = NR_GMAC1_PORT;
}

static void mtk_464xlat_fill_ipv4(struct foe_entry *entry, struct sk_buff *skb,
				  struct foe_entry *foe, bool l2w)
{
	struct iphdr *iph;

	if (l2w) {
		entry->ipv4_dslite.sip = foe->ipv4_dslite.sip;
		entry->ipv4_dslite.dip = foe->ipv4_dslite.dip;
		entry->ipv4_dslite.sport = foe->ipv4_dslite.sport;
		entry->ipv4_dslite.dport = foe->ipv4_dslite.dport;
	} else {
		iph = ip_hdr(skb);
		entry->ipv6_6rd.tunnel_sipv4 = ntohl(iph->saddr);
		entry->ipv6_6rd.tunnel_dipv4 = ntohl(iph->daddr);
		entry->ipv6_6rd.sport = foe->ipv6_6rd.sport;
		entry->ipv6_6rd.dport = foe->ipv6_6rd.dport;
		entry->ipv6_6rd.hdr_chksum = ppe_get_chkbase(iph);
		entry->ipv6_6rd.ttl = iph->ttl;
		entry->ipv6_6rd.dscp = iph->tos;
		entry->ipv6_6rd.flag = (ntohs(iph->frag_off) >> 13);
	}
}

static int mtk_464xlat_fill_ipv6(struct foe_entry *entry, struct sk_buff *skb,
				 struct foe_entry *foe, bool l2w)
{
	struct ipv6hdr *ip6h;
	struct in6_addr addr_v6, prefix;
	u32 addr;

	if (l2w) {
		ip6h = ipv6_hdr(skb);

		if (mtk_ppe_get_xlat_v4_by_v6(&ip6h->daddr, &addr))
			return -1;

		if (mtk_ppe_get_xlat_v6_by_v4(&addr, &addr_v6, &prefix))
			return -1;

		entry->ipv4_dslite.tunnel_sipv6_0 =
			ntohl(prefix.s6_addr32[0]);
		entry->ipv4_dslite.tunnel_sipv6_1 =
			ntohl(ip6h->saddr.s6_addr32[1]);
		entry->ipv4_dslite.tunnel_sipv6_2 =
			ntohl(ip6h->saddr.s6_addr32[2]);
		entry->ipv4_dslite.tunnel_sipv6_3 =
			ntohl(ip6h->saddr.s6_addr32[3]);
		entry->ipv4_dslite.tunnel_dipv6_0 =
			ntohl(ip6h->daddr.s6_addr32[0]);
		entry->ipv4_dslite.tunnel_dipv6_1 =
			ntohl(ip6h->daddr.s6_addr32[1]);
		entry->ipv4_dslite.tunnel_dipv6_2 =
			ntohl(ip6h->daddr.s6_addr32[2]);
		entry->ipv4_dslite.tunnel_dipv6_3 =
			ntohl(ip6h->daddr.s6_addr32[3]);

		ppe_fill_flow_lbl(entry, ip6h);
		entry->ipv4_dslite.priority = ip6h->priority;
		entry->ipv4_dslite.hop_limit = ip6h->hop_limit;

	} else {
		entry->ipv6_6rd.ipv6_sip0 = foe->ipv6_6rd.ipv6_sip0;
		entry->ipv6_6rd.ipv6_sip1 = foe->ipv6_6rd.ipv6_sip1;
		entry->ipv6_6rd.ipv6_sip2 = foe->ipv6_6rd.ipv6_sip2;
		entry->ipv6_6rd.ipv6_sip3 = foe->ipv6_6rd.ipv6_sip3;
		entry->ipv6_6rd.ipv6_dip0 = foe->ipv6_6rd.ipv6_dip0;
		entry->ipv6_6rd.ipv6_dip1 = foe->ipv6_6rd.ipv6_dip1;
		entry->ipv6_6rd.ipv6_dip2 = foe->ipv6_6rd.ipv6_dip2;
		entry->ipv6_6rd.ipv6_dip3 = foe->ipv6_6rd.ipv6_dip3;
	}

	return 0;
}

static int mtk_464xlat_fill_l2(struct foe_entry *entry, struct sk_buff *skb,
			       const struct net_device *dev, bool l2w)
{
	struct net_device *conduit = (struct net_device *)dev;
	int port = hnat_dsa_get_port(&conduit);
	struct mtk_mac *mac = hnat_get_mac(conduit);

	/* Match the fixed egress GMACs in mtk_464xlat_fill_info2(). */
	if (!mac || mac->id != (l2w ? MTK_GMAC2_ID : MTK_GMAC1_ID))
		return -1;

	entry->ipv6_6rd.sp_tag = l2w ? ETH_P_IP : ETH_P_IPV6;
	if (port >= 0 && hnat_dsa_fill_stag(dev, entry, entry->ipv6_6rd.sp_tag, 0) < 0)
		return -1;

	return mtk_464xlat_fill_mac(entry, skb, dev, l2w);
}

static int mtk_464xlat_fill_l3(struct foe_entry *entry, struct sk_buff *skb,
			       struct foe_entry *foe, bool l2w)
{
	mtk_464xlat_fill_ipv4(entry, skb, foe, l2w);

	if (mtk_464xlat_fill_ipv6(entry, skb, foe, l2w))
		return -1;

	return 0;
}

static int mtk_464xlat_post_process(struct sk_buff *skb, const struct net_device *out)
{
	struct foe_entry key = {}, entry = {}, *foe;
	u32 generation = READ_ONCE(hnat_priv->bind_generation);
	u32 base, ppe, hash;
	bool l2w;
	u8 pending;

	if (skb->protocol == htons(ETH_P_IPV6))
		l2w = true;
	else if (skb->protocol == htons(ETH_P_IP))
		l2w = false;
	else
		return -1;

	if (mtk_464xlat_get_key(skb, &key, l2w))
		return -1;

	/* The hardware hash is the base of a four-way bucket. A collision
	 * on another PPE or a reused way must never overwrite a live flow.
	 */
	base = hnat_get_ppe_hash(&key);
	for (ppe = 0; ppe < CFG_PPE_NUM; ppe++) {
		for (hash = base; hash < base + 4; hash++) {
			pending = READ_ONCE(xlat_pending[ppe][hash]);
			if (!pending)
				continue;
#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
			key.udib1.sp = pending - 1;
#endif
			foe = &hnat_priv->foe_table_cpu[ppe][hash];
			if (foe->udib1.state == UNBIND && hnat_flow_entry_match(&key, foe))
				goto found;
		}
	}
	return -1;

found:
	mtk_464xlat_fill_info1(&entry, skb, l2w);
#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
	entry.bfib1.sp = key.udib1.sp;
#endif
	if (mtk_464xlat_fill_l3(&entry, skb, &key, l2w))
		return -1;
	mtk_464xlat_fill_info2(&entry, l2w);
	if (mtk_464xlat_fill_l2(&entry, skb, out, l2w))
		return -1;

	spin_lock_bh(&hnat_priv->entry_lock);
	if (!hnat_can_bind(generation) || READ_ONCE(xlat_pending[ppe][hash]) != pending ||
	    foe->udib1.state != UNBIND || !hnat_flow_entry_match(&key, foe)) {
		spin_unlock_bh(&hnat_priv->entry_lock);
		return -1;
	}
	WRITE_ONCE(xlat_pending[ppe][hash], 0);
	hnat_foe_entry_commit(foe, &entry, BIND);
	spin_unlock_bh(&hnat_priv->entry_lock);
	return 0;
}

static unsigned int mtk_hnat_nf_post_routing(
	struct sk_buff *skb, const struct net_device *out,
	int (*fn)(struct sk_buff *, const struct net_device *,
		  struct flow_offload_hw_path *),
	const char *func)
{
	u32 generation;
	struct ethhdr eth = {0};
	struct foe_entry *entry;
	struct flow_offload_hw_path hw_path = { .virt_dev = (struct net_device *)out };
	const struct net_device *arp_dev = out;
	bool is_virt_dev = false;
	bool dsa_bridge = false;

	if (!smp_load_acquire(&hook_toggle))
		return 0;
	generation = READ_ONCE(hnat_priv->bind_generation);

	if (xlat_toggle && skb_dst(skb) && (fn || !br_skb_is_unicast_flood(skb)) &&
	    !mtk_464xlat_post_process(skb, out))
		return 0;

	if (unlikely(!is_magic_tag_valid(skb)) || skb_hnat_alg(skb))
		return 0;

	if (unlikely(!skb_mac_header_was_set(skb)))
		return 0;

	if (unlikely(!skb_hnat_is_hashed(skb)))
		return 0;

	if (unlikely(skb->mark & HNAT_EXCEPTION_BIT))
		return 0;

	/* Get bond device slave for the following binding flow */
	if (netif_is_bond_master(out) && out->netdev_ops->ndo_get_xmit_slave) {
		out = out->netdev_ops->ndo_get_xmit_slave((struct net_device *)out, skb, false);
		if (!out)
			return 0;
	}

	hw_path.dev = (struct net_device *)out;

	if (out->netdev_ops->ndo_flow_offload_check) {
		if (!hnat_resolve_path(&hw_path))
			return 0;

		out = (IS_GMAC1_MODE) ? hw_path.virt_dev : hw_path.dev;
		if (!out)
			return 0;
		if (hw_path.flags & BIT(DEV_PATH_TNL) && mtk_tnl_encap_offload) {
			if (ntohs(skb->protocol) == ETH_P_IP &&
			    (ip_hdr(skb)->protocol == IPPROTO_TCP ||
			     ip_hdr(skb)->protocol == IPPROTO_UDP)) {
				skb_hnat_set_tops(skb, hw_path.tnl_type + 1);
				hnat_tnl_skb_expand_head(skb, hw_path.tnl_type);
			} else {
				skb_hnat_alg(skb) = 1;
				return 0;
			}
		}
	}

	if (!IS_LAN_GRP(out) && !IS_WAN(out) && !IS_EXT(out))
		is_virt_dev = true;

	if (is_virt_dev
	    && !(skb_hnat_tops(skb) && skb_hnat_is_encap(skb)
		 && (hw_path.flags & BIT(DEV_PATH_TNL))))
		return 0;

	if (debug_level >= 7)
		trace_printk("[%s] case hit, %x-->%s, reason=%x\n", __func__,
			     skb_hnat_iface(skb), out->name, skb_hnat_reason(skb));

	if (skb_hnat_entry(skb) >= hnat_priv->foe_etry_num ||
	    skb_hnat_ppe(skb) >= CFG_PPE_NUM)
		return -1;

	entry = &hnat_priv->foe_table_cpu[skb_hnat_ppe(skb)][skb_hnat_entry(skb)];

	switch (skb_hnat_reason(skb)) {
	case TCP_FIN_SYN_RST:
		/* only FIN/RST alerts matter */
		if (entry_hnat_state(entry) != FIN)
			break;

		/* Get the last MIB delta before FIN_AGE reclaims the entry. */
		if (hnat_priv->data->per_flow_accounting)
			hnat_get_count(hnat_priv, skb_hnat_ppe(skb), skb_hnat_entry(skb), NULL);

		if (hnat_fin_callback && IS_HNAT_API_SUPPORTED(entry))
			hnat_trigger_callback(hnat_fin_callback, skb);
		break;
	case HIT_UNBIND:
		if (!skb_hnat_reason_ready_bind(skb))
			break;
		fallthrough;
	case HIT_UNBIND_RATE_REACH:
		if (entry_hnat_is_bound(entry))
			break;

		if (fn && !mtk_hnat_accel_type(skb))
			break;

		if (!fn) {
			/* Bridge egress can clone even an IP flow to multiple
			 * ports. Use the actual forwarding decision, before VLAN
			 * stripping, instead of a second (possibly stale) lookup.
			 */
			if (br_skb_is_unicast_flood(skb))
				break;
			if (hnat_priv->dual_dsa && dsa_user_dev_check(out) &&
			    (skb_hnat_sport(skb) == NR_GMAC1_PORT ||
			     skb_hnat_sport(skb) == NR_GMAC3_PORT)) {
				struct net_device *in = dev_get_by_index_rcu(&init_net, skb->skb_iif);

				/* Routed LAN hairpins re-enter on the bridge master.
				 * The bridge POST_ROUTING hook has no state->in.
				 */
				if (!in)
					break;
				if (netif_is_bridge_master(in)) {
					if (!ether_addr_equal(eth_hdr(skb)->h_source, in->dev_addr))
						break;
				} else {
					if (hw_path.dev != out || !hnat_dsa_bridge_path(skb, in, hw_path.dev))
						break;
					dsa_bridge = true;
				}
			}
			memcpy(hw_path.eth_dest, eth_hdr(skb)->h_dest, ETH_ALEN);
			memcpy(hw_path.eth_src, eth_hdr(skb)->h_source, ETH_ALEN);
		} else {
			if (is_virt_dev && (hw_path.flags & BIT(DEV_PATH_TNL))) {
				memset(hw_path.eth_dest, 0, ETH_ALEN);
				memset(hw_path.eth_src, 0, ETH_ALEN);
			} else if (fn(skb, arp_dev, &hw_path))
				break;
		}
		/* skb_hnat_tops(skb) is updated in mtk_tnl_offload() */
		if (skb_hnat_tops(skb)) {
			memcpy(eth.h_dest, hw_path.eth_dest, ETH_ALEN);
			memcpy(eth.h_source, hw_path.eth_src, ETH_ALEN);
			if (ip_hdr(skb)->version == IPVERSION_V4)
				eth.h_proto = htons(ETH_P_IP);
			else if (ip_hdr(skb)->version == IPVERSION_V6)
				eth.h_proto = htons(ETH_P_IPV6);

			if (skb_hnat_is_encap(skb) && !is_virt_dev &&
			    mtk_tnl_encap_offload && mtk_tnl_encap_offload(skb, &eth))
				break;
			if (skb_hnat_is_decap(skb))
				break;
		}

		skb_to_hnat_info(skb, out, entry, &hw_path, generation, dsa_bridge, !fn);
		break;
	case UN_HIT:
		/* All 4 ways of the bucket are occupied, PPE reports the last way */
		if (!hnat_priv->hash_collision_en ||
		    (skb_hnat_entry(skb) & 0x3) != 0x3)
			break;

		if (fn && !mtk_hnat_accel_type(skb))
			break;

		atomic64_inc(&hnat_priv->hash_collision_cnt[skb_hnat_ppe(skb)]);
		break;
	case HIT_BIND_KEEPALIVE_DUP_OLD_HDR:
		/* update hnat count to virtual interface/nf_conntrack by keepalive */
		if (hnat_priv->data->per_flow_accounting) {
			/* save output iface index for virtual device counter update */
			mtk_hnat_update_acct_ifindex(skb, false);

			hnat_get_count(hnat_priv, skb_hnat_ppe(skb), skb_hnat_entry(skb), NULL);
		}

		if (fn && !mtk_hnat_accel_type(skb))
			break;

		/* update mcast timestamp*/
		if (hnat_priv->data->version == MTK_HNAT_V1_3 &&
		    mcast_hook_toggle && entry->bfib1.sta == 1)
			entry->ipv4_hnapt.m_timestamp = foe_timestamp(hnat_priv, true);

		if (entry_hnat_is_bound(entry)) {
			/* update dscp for qos */
			mtk_hnat_dscp_update(skb, entry);

			/* unshare if head cloned so sibling clones keep their hnat info */
			if (!skb_shared(skb) && !skb_cow_head(skb, 0))
				memset(skb_hnat_info(skb), 0, sizeof(struct hnat_desc));

			return -1;
		}
		break;
	case HIT_BIND_MULTICAST_TO_CPU:
	case HIT_BIND_MULTICAST_TO_GMAC_CPU:
		/*do not forward to gdma again,if ppe already done it*/
		if (!IS_DSA_LAN(out) && (IS_LAN_GRP(out) || IS_WAN(out)))
			return -1;
		break;
	}

	return 0;
}

static unsigned int
mtk_hnat_ipv6_nf_local_out(void *priv, struct sk_buff *skb,
			   const struct nf_hook_state *state)
{
	struct foe_entry *entry;
	struct ipv6hdr *ip6h;
	struct iphdr _iphdr;
	const struct iphdr *iph;
	struct tcpudphdr _ports;
	const struct tcpudphdr *pptr;
	int udp = 0;

	if (!is_magic_tag_valid(skb))
		return NF_ACCEPT;

	if (unlikely(!skb_hnat_is_hashed(skb)))
		return NF_ACCEPT;

	if (skb_hnat_entry(skb) >= hnat_priv->foe_etry_num ||
	    skb_hnat_ppe(skb) >= CFG_PPE_NUM)
		return NF_ACCEPT;

	entry = &hnat_priv->foe_table_cpu[skb_hnat_ppe(skb)][skb_hnat_entry(skb)];
	if (skb_hnat_reason_ready_bind(skb)) {
		ip6h = ipv6_hdr(skb);
		if (ip6h->nexthdr == NEXTHDR_IPIP) {
			/* Map-E LAN->WAN: need to record orig info before fn. */
			if (mape_toggle) {
				iph = skb_header_pointer(skb, skb_network_offset(skb) + IPV6_HDR_LEN,
							 sizeof(_iphdr), &_iphdr);
				if (unlikely(!iph))
					return NF_ACCEPT;

				switch (iph->protocol) {
				case IPPROTO_UDP:
					udp = 1;
				case IPPROTO_TCP:
				break;

				default:
					return NF_ACCEPT;
				}

				pptr = skb_header_pointer(skb, skb_network_offset(skb) + IPV6_HDR_LEN + iph->ihl * 4,
							  sizeof(_ports), &_ports);
				if (unlikely(!pptr))
					return NF_ACCEPT;
				/* don't process inner fragment packets */
				if (ip_is_fragment(iph))
					return NF_ACCEPT;

				entry->bfib1.udp = udp;

				/* Map-E LAN->WAN record inner IPv4 header info. */
#if defined(CONFIG_MEDIATEK_NETSYS_V2) || defined(CONFIG_MEDIATEK_NETSYS_V3)
				entry->bfib1.pkt_type = IPV4_MAP_E;
				entry->ipv4_dslite.iblk2.dscp = iph->tos;
				entry->ipv4_mape.new_sip = ntohl(iph->saddr);
				entry->ipv4_mape.new_dip = ntohl(iph->daddr);
				entry->ipv4_mape.new_sport = ntohs(pptr->src);
				entry->ipv4_mape.new_dport = ntohs(pptr->dst);
#else
				entry->ipv4_hnapt.iblk2.dscp = iph->tos;
				entry->ipv4_hnapt.new_sip = ntohl(iph->saddr);
				entry->ipv4_hnapt.new_dip = ntohl(iph->daddr);
				entry->ipv4_hnapt.new_sport = ntohs(pptr->src);
				entry->ipv4_hnapt.new_dport = ntohs(pptr->dst);
#endif
			} else {
				entry->bfib1.pkt_type = IPV4_DSLITE;
			}
		}
	}
	return NF_ACCEPT;
}

static unsigned int
mtk_hnat_ipv6_nf_post_routing(void *priv, struct sk_buff *skb,
			      const struct nf_hook_state *state)
{
	if (!skb)
		goto drop;

	post_routing_print(skb, state->in, state->out, __func__);

	/* if bridge-nf-call-iptables is enabled and the skb is forwarded in bridge-layer,
	 * state->out would be changed to bridge dev in br_nf_post_routing.
	 */
	if (netif_is_bridge_master(state->out) && (state->out != skb->dev)) {
		if (!mtk_hnat_nf_post_routing(skb, skb->dev, 0, __func__))
			return NF_ACCEPT;
	} else {
		if (!mtk_hnat_nf_post_routing(skb, state->out, hnat_ipv6_get_nexthop, __func__))
			return NF_ACCEPT;
	}

drop:
	if (skb && (debug_level >= 7))
		printk_ratelimited(KERN_WARNING
				   "%s:drop (iif=0x%x, out_dev=%s, CB2=0x%x, ppe_hash=0x%x,\n"
				   "sport=0x%x, reason=0x%x, alg=0x%x)\n",
				   __func__, skb_hnat_iface(skb), state->out->name,
				   HNAT_SKB_CB2(skb)->magic, skb_hnat_entry(skb),
				   skb_hnat_sport(skb), skb_hnat_reason(skb),
				   skb_hnat_alg(skb));

	return NF_DROP;
}

static unsigned int
mtk_hnat_ipv4_nf_post_routing(void *priv, struct sk_buff *skb,
			      const struct nf_hook_state *state)
{
	if (!skb)
		goto drop;

	post_routing_print(skb, state->in, state->out, __func__);

	/* if bridge-nf-call-iptables is enabled and the skb is forwarded in bridge-layer,
	 * state->out would be changed to bridge dev in br_nf_post_routing.
	 */
	if (netif_is_bridge_master(state->out) && (state->out != skb->dev)) {
		if (!mtk_hnat_nf_post_routing(skb, skb->dev, 0, __func__))
			return NF_ACCEPT;
	} else {
		if (!mtk_hnat_nf_post_routing(skb, state->out, hnat_ipv4_get_nexthop, __func__))
			return NF_ACCEPT;
	}

drop:
	if (skb && (debug_level >= 7))
		printk_ratelimited(KERN_WARNING
				   "%s:drop (iif=0x%x, out_dev=%s, CB2=0x%x, ppe_hash=0x%x,\n"
				   "sport=0x%x, reason=0x%x, alg=0x%x)\n",
				   __func__, skb_hnat_iface(skb), state->out->name,
				   HNAT_SKB_CB2(skb)->magic, skb_hnat_entry(skb),
				   skb_hnat_sport(skb), skb_hnat_reason(skb),
				   skb_hnat_alg(skb));

	return NF_DROP;
}

static unsigned int
mtk_pong_hqos_handler(void *priv, struct sk_buff *skb,
		      const struct nf_hook_state *state)
{
	struct vlan_ethhdr *veth;

	if (!skb)
		goto drop;

	if (!is_magic_tag_valid(skb))
		return NF_ACCEPT;

	veth = (struct vlan_ethhdr *)skb_mac_header(skb);

	if (IS_HQOS_MODE && eth_hdr(skb)->h_proto == HQOS_MAGIC_TAG) {
		skb_hnat_entry(skb) = ntohs(veth->h_vlan_TCI) & 0x3fff;
		skb_hnat_reason(skb) = HIT_BIND_FORCE_TO_CPU;
	}

	if (skb_hnat_iface(skb) == FOE_MAGIC_EXT)
		clr_from_extge(skb);

	/* packets from external devices -> xxx ,step 2, learning stage */
	if (do_ext2ge_fast_learn(state->in, skb) && (!qos_toggle ||
	    (qos_toggle && eth_hdr(skb)->h_proto != HQOS_MAGIC_TAG))) {
		if (!do_hnat_ext_to_ge2(skb, __func__))
			return NF_STOLEN;
		goto drop;
	}

	/* packets form ge -> external device */
	if (do_ge2ext_fast(state->in, skb)) {
		if (!do_hnat_ge_to_ext(skb, __func__))
			return NF_STOLEN;
		goto drop;
	}

	return NF_ACCEPT;

drop:
	if (skb && (debug_level >= 7))
		printk_ratelimited(KERN_WARNING
				   "%s:drop (in_dev=%s, iif=0x%x, CB2=0x%x, ppe_hash=0x%x,\n"
				   "sport=0x%x, reason=0x%x, alg=0x%x)\n",
				   __func__, state->in->name, skb_hnat_iface(skb),
				   HNAT_SKB_CB2(skb)->magic, skb_hnat_entry(skb),
				   skb_hnat_sport(skb), skb_hnat_reason(skb),
				   skb_hnat_alg(skb));

	return NF_DROP;
}

static unsigned int
mtk_hnat_br_nf_local_out(void *priv, struct sk_buff *skb,
			 const struct nf_hook_state *state)
{
	if (!skb)
		goto drop;

	if (!is_magic_tag_valid(skb))
		return NF_ACCEPT;

	post_routing_print(skb, state->in, state->out, __func__);

#if IS_ENABLED(CONFIG_BRIDGE_NETFILTER)
	/* process it in ipv4/ipv6 post-routing hook if enabled bridge-nf-call-iptables */
	if (nf_bridge_info_exists(skb))
		return NF_ACCEPT;
#endif

	if (!mtk_hnat_nf_post_routing(skb, state->out, 0, __func__))
		return NF_ACCEPT;

drop:
	if (skb && (debug_level >= 7))
		printk_ratelimited(KERN_WARNING
				   "%s:drop (iif=0x%x, out_dev=%s, CB2=0x%x, ppe_hash=0x%x,\n"
				   "sport=0x%x, reason=0x%x, alg=0x%x)\n",
				   __func__, skb_hnat_iface(skb), state->out->name,
				   HNAT_SKB_CB2(skb)->magic, skb_hnat_entry(skb),
				   skb_hnat_sport(skb), skb_hnat_reason(skb),
				   skb_hnat_alg(skb));

	return NF_DROP;
}

static unsigned int
mtk_hnat_ipv4_nf_local_out(void *priv, struct sk_buff *skb,
			   const struct nf_hook_state *state)
{
	struct foe_entry *entry;
	struct iphdr *iph;

	if (!is_magic_tag_valid(skb))
		return NF_ACCEPT;

	if (unlikely(skb_headroom(skb) < FOE_INFO_LEN))
		return NF_ACCEPT;

	if (!skb_hnat_is_hashed(skb))
		return NF_ACCEPT;

	if (skb_hnat_entry(skb) >= hnat_priv->foe_etry_num ||
	    skb_hnat_ppe(skb) >= CFG_PPE_NUM)
		return NF_ACCEPT;

	entry = &hnat_priv->foe_table_cpu[skb_hnat_ppe(skb)][skb_hnat_entry(skb)];

	/* Make the flow from local not be bound. */
	iph = ip_hdr(skb);
	if (iph->protocol == IPPROTO_IPV6) {
		entry->udib1.pkt_type = IPV6_6RD;
		hnat_set_head_frags(state, skb, 0, hnat_set_alg);
	} else if (is_magic_tag_valid(skb) &&
		   ((skb_hnat_cdrt(skb) && skb_hnat_is_encrypt(skb)) || skb_hnat_tops(skb))) {
		hnat_set_head_frags(state, skb, 0, hnat_set_alg);
	} else {
		hnat_set_head_frags(state, skb, 1, hnat_set_alg);
	}

	return NF_ACCEPT;
}

static unsigned int mtk_hnat_br_nf_forward(void *priv,
					   struct sk_buff *skb,
					   const struct nf_hook_state *state)
{
	if ((hnat_priv->data->version == MTK_HNAT_V1_2) &&
	    unlikely(IS_EXT(state->in) && IS_EXT(state->out)))
		hnat_set_head_frags(state, skb, 1, hnat_set_alg);

	return NF_ACCEPT;
}

static struct nf_hook_ops mtk_hnat_nf_ops[] __read_mostly = {
	{
		.hook = mtk_hnat_ipv4_nf_pre_routing,
		.pf = NFPROTO_IPV4,
		.hooknum = NF_INET_PRE_ROUTING,
		.priority = NF_IP_PRI_FIRST + 1,
	},
	{
		.hook = mtk_hnat_ipv6_nf_pre_routing,
		.pf = NFPROTO_IPV6,
		.hooknum = NF_INET_PRE_ROUTING,
		.priority = NF_IP_PRI_FIRST + 1,
	},
	{
		.hook = mtk_hnat_ipv6_nf_post_routing,
		.pf = NFPROTO_IPV6,
		.hooknum = NF_INET_POST_ROUTING,
		.priority = NF_IP_PRI_LAST,
	},
	{
		.hook = mtk_hnat_ipv6_nf_local_out,
		.pf = NFPROTO_IPV6,
		.hooknum = NF_INET_LOCAL_OUT,
		.priority = NF_IP_PRI_LAST,
	},
	{
		.hook = mtk_hnat_ipv4_nf_post_routing,
		.pf = NFPROTO_IPV4,
		.hooknum = NF_INET_POST_ROUTING,
		.priority = NF_IP_PRI_LAST,
	},
	{
		.hook = mtk_hnat_ipv4_nf_local_out,
		.pf = NFPROTO_IPV4,
		.hooknum = NF_INET_LOCAL_OUT,
		.priority = NF_IP_PRI_LAST,
	},
	{
		.hook = mtk_hnat_br_nf_local_in,
		.pf = NFPROTO_BRIDGE,
		.hooknum = NF_BR_LOCAL_IN,
		.priority = NF_BR_PRI_FIRST,
	},
	{
		.hook = mtk_hnat_br_nf_local_out,
		.pf = NFPROTO_BRIDGE,
		.hooknum = NF_BR_LOCAL_OUT,
		.priority = NF_BR_PRI_LAST - 1,
	},
	{
		.hook = mtk_pong_hqos_handler,
		.pf = NFPROTO_BRIDGE,
		.hooknum = NF_BR_PRE_ROUTING,
		.priority = NF_BR_PRI_FIRST + 1,
	},
};

int hnat_register_nf_hooks(void)
{
	return nf_register_net_hooks(&init_net, mtk_hnat_nf_ops, ARRAY_SIZE(mtk_hnat_nf_ops));
}

void hnat_unregister_nf_hooks(void)
{
	nf_unregister_net_hooks(&init_net, mtk_hnat_nf_ops, ARRAY_SIZE(mtk_hnat_nf_ops));
}

int whnat_adjust_nf_hooks(void)
{
	struct nf_hook_ops *hook = mtk_hnat_nf_ops;
	unsigned int n = ARRAY_SIZE(mtk_hnat_nf_ops);

	while (n-- > 0) {
		if (hook[n].hook == mtk_hnat_br_nf_local_in) {
			hook[n].hooknum = NF_BR_PRE_ROUTING;
			hook[n].priority = NF_BR_PRI_FIRST + 1;
		} else if (hook[n].hook == mtk_hnat_br_nf_local_out) {
			hook[n].hooknum = NF_BR_POST_ROUTING;
		} else if (hook[n].hook == mtk_pong_hqos_handler) {
			hook[n].hook = mtk_hnat_br_nf_forward;
			hook[n].hooknum = NF_BR_FORWARD;
			hook[n].priority = NF_BR_PRI_LAST - 1;
		}
	}

	return 0;
}

int mtk_hqos_ptype_cb(struct sk_buff *skb, struct net_device *dev,
		      struct packet_type *pt, struct net_device *unused)
{
	struct vlan_ethhdr *veth = (struct vlan_ethhdr *)skb_mac_header(skb);

	skb_hnat_entry(skb) = ntohs(veth->h_vlan_TCI) & 0x3fff;
	skb_hnat_reason(skb) = HIT_BIND_FORCE_TO_CPU;

	if (do_hnat_ge_to_ext(skb, __func__) == -1)
		return 1;

	return 0;
}
