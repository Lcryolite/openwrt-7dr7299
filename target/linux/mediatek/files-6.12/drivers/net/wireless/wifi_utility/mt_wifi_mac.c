// SPDX-License-Identifier: GPL-2.0-only
#include <linux/device.h>
#include <linux/errno.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/of_net.h>
#include <linux/types.h>

#include "mt_wifi_eeprom.h"

int mt_mac_address_read_wifi(struct device *dev, u32 band_idx, u8 *addr)
{
	struct device_node *band_np;
	struct device_node *np;
	u32 reg;
	int ret = -ENOENT;

	if (!dev || !addr)
		return -EINVAL;

	np = dev_of_node(dev);
	if (!np)
		return -ENOENT;

	for_each_available_child_of_node(np, band_np) {
		if (of_property_read_u32(band_np, "reg", &reg))
			continue;
		if (reg != band_idx)
			continue;

		ret = of_get_mac_address(band_np, addr);
		of_node_put(band_np);
		return ret;
	}

	return ret;
}
EXPORT_SYMBOL(mt_mac_address_read_wifi);
