#include <linux/dsa/mxl862_8021q.h>
#include <linux/etherdevice.h>
#include <linux/version.h>
#include <linux/regmap.h>
#include <linux/if_bridge.h>
#include <linux/if_vlan.h>
#include <linux/sched.h>
#include <linux/unaligned.h>

#include "rtl837x.h"

#define RTL8372N_NUM_PORTS 9
/* Existing learning limit, independent of the ITA result address width. */
#define RTL8372N_LUT_ENTRIES 4160
#define RTL8372N_BR_FLAGS (BR_LEARNING | BR_FLOOD | BR_BCAST_FLOOD)
#define RTL8372N_VLAN_UNTAG_MASK 0x3FF
#define RTL8372N_VLAN_MEMBER_MASK 0x3FF
#define RTL8372N_VLAN_FID_MASK 0xF
#define RTL8372N_VLAN_MAX 4095
#define RTL8372N_EGRESS_ORIGINAL 0
#define RTL8372N_EGRESS_KEEP_FORMAT 1
#define RTL8372N_CPU_FID 15

// TODO: this should check port is serdes mode or port mode
#define IS_SERDES_PORT(port) (((port)==3)||((port)==8))

#define PORT_TO_SERDES_IDX(port) ((port==3)?0:1)

enum rtl8372n_mib_counter_index {
	RTL837X_MIB_ifInOctets,
	RTL837X_MIB_ifOutOctets,
	RTL837X_MIB_ifInUcastPkts,
	RTL837X_MIB_ifInMulticastPkts,
	RTL837X_MIB_ifInBroadcastPkts,
	RTL837X_MIB_ifOutUcastPkts,
	RTL837X_MIB_ifOutMulticastPkts,
	RTL837X_MIB_ifOutBroadcastPkts,

	RTL837X_MIB_ifOutDiscards,
	RTL837X_MIB_dot1dTpPortInDiscards,
	RTL837X_MIB_dot3StatsSingleCollisionFrames,
	RTL837X_MIB_dot3StatsMultipleCollisionFrames,
	RTL837X_MIB_dot3StatsDeferredTransmissions,
	RTL837X_MIB_dot3StatsLateCollisions,
	RTL837X_MIB_dot3StatsExcessiveCollisions,
	RTL837X_MIB_dot3StatsSymbolErrors,
	RTL837X_MIB_dot3ControlInUnknownOpcodes,
	RTL837X_MIB_dot3InPauseFrames,
	RTL837X_MIB_dot3OutPauseFrames,
	RTL837X_MIB_etherStatsDropEvents,
	RTL837X_MIB_tx_etherStatsBroadcastPkts,
	RTL837X_MIB_tx_etherStatsMulticastPkts,
	RTL837X_MIB_tx_etherStatsCRCAlignErrors,
	RTL837X_MIB_rx_etherStatsCRCAlignErrors,
	RTL837X_MIB_tx_etherStatsUndersizePkts,
	RTL837X_MIB_rx_etherStatsUndersizePkts,
	RTL837X_MIB_tx_etherStatsOversizePkts,
	RTL837X_MIB_rx_etherStatsOversizePkts,
	RTL837X_MIB_tx_etherStatsFragments,
	RTL837X_MIB_rx_etherStatsFragments,
	RTL837X_MIB_tx_etherStatsJabbers,
	RTL837X_MIB_rx_etherStatsJabbers,
	RTL837X_MIB_tx_etherStatsCollisions,
	RTL837X_MIB_tx_etherStatsPkts64Octets,
	RTL837X_MIB_rx_etherStatsPkts64Octets,
	RTL837X_MIB_tx_etherStatsPkts65to127Octets,
	RTL837X_MIB_rx_etherStatsPkts65to127Octets,
	RTL837X_MIB_tx_etherStatsPkts128to255Octets,
	RTL837X_MIB_rx_etherStatsPkts128to255Octets,
	RTL837X_MIB_tx_etherStatsPkts256to511Octets,
	RTL837X_MIB_rx_etherStatsPkts256to511Octets,
	RTL837X_MIB_tx_etherStatsPkts512to1023Octets,
	RTL837X_MIB_rx_etherStatsPkts512to1023Octets,
	RTL837X_MIB_tx_etherStatsPkts1024to1518Octets,
	RTL837X_MIB_rx_etherStatsPkts1024to1518Octets,

	RTL837X_MIB_rx_etherStatsUndersizedropPkts,
	RTL837X_MIB_tx_etherStatsPkts1519toMaxOctets,
	RTL837X_MIB_rx_etherStatsPkts1519toMaxOctets,
	RTL837X_MIB_tx_etherStatsPktsOverMaxOctets,
	RTL837X_MIB_rx_etherStatsPktsOverMaxOctets,
	RTL837X_MIB_tx_etherStatsPktsFlexibleOctetsSET1,
	RTL837X_MIB_rx_etherStatsPktsFlexibleOctetsSET1,
	RTL837X_MIB_tx_etherStatsPktsFlexibleOctetsCRCSET1,
	RTL837X_MIB_rx_etherStatsPktsFlexibleOctetsCRCSET1,
	RTL837X_MIB_tx_etherStatsPktsFlexibleOctetsSET0,
	RTL837X_MIB_rx_etherStatsPktsFlexibleOctetsSET0,
	RTL837X_MIB_tx_etherStatsPktsFlexibleOctetsCRSET0C,
	RTL837X_MIB_rx_etherStatsPktsFlexibleOctetsCRSET0C,
	RTL837X_MIB_lengthFieldError,
	RTL837X_MIB_falseCarrieimes,
	RTL837X_MIB_underSizeOctets,
	RTL837X_MIB_framingErrors,

	RTL837X_MIB_rxMacDiscards,
	RTL837X_MIB_rxMacIPGShortDropRT,

	RTL837X_MIB_dot1dTpLearnedEntryDiscards,
	RTL837X_MIB_egrQueue7DropPktRT,
	RTL837X_MIB_egrQueue6DropPktRT,
	RTL837X_MIB_egrQueue5DropPktRT,
	RTL837X_MIB_egrQueue4DropPktRT,
	RTL837X_MIB_egrQueue3DropPktRT,
	RTL837X_MIB_egrQueue2DropPktRT,
	RTL837X_MIB_egrQueue1DropPktRT,
	RTL837X_MIB_egrQueue0DropPktRT,
	RTL837X_MIB_egrQueue7OutPktRT,
	RTL837X_MIB_egrQueue6OutPktRT,
	RTL837X_MIB_egrQueue5OutPktRT,
	RTL837X_MIB_egrQueue4OutPktRT,
	RTL837X_MIB_egrQueue3OutPktRT,
	RTL837X_MIB_egrQueue2OutPktRT,
	RTL837X_MIB_egrQueue1OutPktRT,
	RTL837X_MIB_egrQueue0OutPktRT,

	RTL837X_MIB_TxGoodCnt,
	RTL837X_MIB_RxGoodCnt,

	RTL837X_MIB_RxErrorCnt,
	RTL837X_MIB_TxErrorCnt,

	RTL837X_MIB_TxGoodCnt_phy,
	RTL837X_MIB_RxGoodCnt_phy,

	RTL837X_MIB_RxErrorCnt_phy,
	RTL837X_MIB_TxErrorCnt_phy,
	RTL837X_MIB_END,
};

#define RTL837X_MAKE_MIB_COUNTER(_offset, _length, _name) \
		[RTL837X_MIB_ ## _name] = { _offset, _length, #_name }

static const struct rtl837x_mib_counter rtl8372n_mib_counters[] ={
	RTL837X_MAKE_MIB_COUNTER(0,  2, ifInOctets        ),
	RTL837X_MAKE_MIB_COUNTER(2,  2, ifOutOctets       ),
	RTL837X_MAKE_MIB_COUNTER(4,  2, ifInUcastPkts     ),
	RTL837X_MAKE_MIB_COUNTER(6,  2, ifInMulticastPkts ),
	RTL837X_MAKE_MIB_COUNTER(8,  2, ifInBroadcastPkts ),
	RTL837X_MAKE_MIB_COUNTER(10, 2, ifOutUcastPkts    ),
	RTL837X_MAKE_MIB_COUNTER(12, 2, ifOutMulticastPkts),
	RTL837X_MAKE_MIB_COUNTER(14, 2, ifOutBroadcastPkts),

	RTL837X_MAKE_MIB_COUNTER(16, 1, ifOutDiscards                    ),
	RTL837X_MAKE_MIB_COUNTER(17, 1, dot1dTpPortInDiscards            ),
	RTL837X_MAKE_MIB_COUNTER(18, 1, dot3StatsSingleCollisionFrames   ),
	RTL837X_MAKE_MIB_COUNTER(19, 1, dot3StatsMultipleCollisionFrames ),
	RTL837X_MAKE_MIB_COUNTER(20, 1, dot3StatsDeferredTransmissions   ),
	RTL837X_MAKE_MIB_COUNTER(21, 1, dot3StatsLateCollisions          ),
	RTL837X_MAKE_MIB_COUNTER(22, 1, dot3StatsExcessiveCollisions     ),
	RTL837X_MAKE_MIB_COUNTER(23, 1, dot3StatsSymbolErrors            ),
	RTL837X_MAKE_MIB_COUNTER(24, 1, dot3ControlInUnknownOpcodes      ),
	RTL837X_MAKE_MIB_COUNTER(25, 1, dot3InPauseFrames                ),
	RTL837X_MAKE_MIB_COUNTER(26, 1, dot3OutPauseFrames               ),
	RTL837X_MAKE_MIB_COUNTER(27, 1, etherStatsDropEvents             ),
	RTL837X_MAKE_MIB_COUNTER(28, 1, tx_etherStatsBroadcastPkts       ),
	RTL837X_MAKE_MIB_COUNTER(29, 1, tx_etherStatsMulticastPkts       ),
	RTL837X_MAKE_MIB_COUNTER(30, 1, tx_etherStatsCRCAlignErrors      ),
	RTL837X_MAKE_MIB_COUNTER(31, 1, rx_etherStatsCRCAlignErrors      ),
	RTL837X_MAKE_MIB_COUNTER(32, 1, tx_etherStatsUndersizePkts       ),
	RTL837X_MAKE_MIB_COUNTER(33, 1, rx_etherStatsUndersizePkts       ),
	RTL837X_MAKE_MIB_COUNTER(34, 1, tx_etherStatsOversizePkts        ),
	RTL837X_MAKE_MIB_COUNTER(35, 1, rx_etherStatsOversizePkts        ),
	RTL837X_MAKE_MIB_COUNTER(36, 1, tx_etherStatsFragments           ),
	RTL837X_MAKE_MIB_COUNTER(37, 1, rx_etherStatsFragments           ),
	RTL837X_MAKE_MIB_COUNTER(38, 1, tx_etherStatsJabbers             ),
	RTL837X_MAKE_MIB_COUNTER(39, 1, rx_etherStatsJabbers             ),
	RTL837X_MAKE_MIB_COUNTER(40, 1, tx_etherStatsCollisions          ),
	RTL837X_MAKE_MIB_COUNTER(41, 1, tx_etherStatsPkts64Octets        ),
	RTL837X_MAKE_MIB_COUNTER(42, 1, rx_etherStatsPkts64Octets        ),
	RTL837X_MAKE_MIB_COUNTER(43, 1, tx_etherStatsPkts65to127Octets   ),
	RTL837X_MAKE_MIB_COUNTER(44, 1, rx_etherStatsPkts65to127Octets   ),
	RTL837X_MAKE_MIB_COUNTER(45, 1, tx_etherStatsPkts128to255Octets  ),
	RTL837X_MAKE_MIB_COUNTER(46, 1, rx_etherStatsPkts128to255Octets  ),
	RTL837X_MAKE_MIB_COUNTER(47, 1, tx_etherStatsPkts256to511Octets  ),
	RTL837X_MAKE_MIB_COUNTER(48, 1, rx_etherStatsPkts256to511Octets  ),
	RTL837X_MAKE_MIB_COUNTER(49, 1, tx_etherStatsPkts512to1023Octets ),
	RTL837X_MAKE_MIB_COUNTER(50, 1, rx_etherStatsPkts512to1023Octets ),
	RTL837X_MAKE_MIB_COUNTER(51, 1, tx_etherStatsPkts1024to1518Octets),
	RTL837X_MAKE_MIB_COUNTER(52, 1, rx_etherStatsPkts1024to1518Octets),

	RTL837X_MAKE_MIB_COUNTER(54, 1, rx_etherStatsUndersizedropPkts        ),
	RTL837X_MAKE_MIB_COUNTER(55, 1, tx_etherStatsPkts1519toMaxOctets      ),
	RTL837X_MAKE_MIB_COUNTER(56, 1, rx_etherStatsPkts1519toMaxOctets      ),
	RTL837X_MAKE_MIB_COUNTER(57, 1, tx_etherStatsPktsOverMaxOctets        ),
	RTL837X_MAKE_MIB_COUNTER(58, 1, rx_etherStatsPktsOverMaxOctets        ),
	RTL837X_MAKE_MIB_COUNTER(59, 1, tx_etherStatsPktsFlexibleOctetsSET1   ),
	RTL837X_MAKE_MIB_COUNTER(60, 1, rx_etherStatsPktsFlexibleOctetsSET1   ),
	RTL837X_MAKE_MIB_COUNTER(61, 1, tx_etherStatsPktsFlexibleOctetsCRCSET1),
	RTL837X_MAKE_MIB_COUNTER(62, 1, rx_etherStatsPktsFlexibleOctetsCRCSET1),
	RTL837X_MAKE_MIB_COUNTER(63, 1, tx_etherStatsPktsFlexibleOctetsSET0   ),
	RTL837X_MAKE_MIB_COUNTER(64, 1, rx_etherStatsPktsFlexibleOctetsSET0   ),
	RTL837X_MAKE_MIB_COUNTER(65, 1, tx_etherStatsPktsFlexibleOctetsCRSET0C),
	RTL837X_MAKE_MIB_COUNTER(66, 1, rx_etherStatsPktsFlexibleOctetsCRSET0C),
	RTL837X_MAKE_MIB_COUNTER(67, 1, lengthFieldError                      ),
	RTL837X_MAKE_MIB_COUNTER(68, 1, falseCarrieimes                       ),
	RTL837X_MAKE_MIB_COUNTER(69, 1, underSizeOctets                       ),
	RTL837X_MAKE_MIB_COUNTER(70, 1, framingErrors                         ),

	RTL837X_MAKE_MIB_COUNTER(72, 1, rxMacDiscards              ),
	RTL837X_MAKE_MIB_COUNTER(73, 1, rxMacIPGShortDropRT        ),

	RTL837X_MAKE_MIB_COUNTER(75, 1, dot1dTpLearnedEntryDiscards),
	RTL837X_MAKE_MIB_COUNTER(76, 1, egrQueue7DropPktRT         ),
	RTL837X_MAKE_MIB_COUNTER(77, 1, egrQueue6DropPktRT         ),
	RTL837X_MAKE_MIB_COUNTER(78, 1, egrQueue5DropPktRT         ),
	RTL837X_MAKE_MIB_COUNTER(79, 1, egrQueue4DropPktRT         ),
	RTL837X_MAKE_MIB_COUNTER(80, 1, egrQueue3DropPktRT         ),
	RTL837X_MAKE_MIB_COUNTER(81, 1, egrQueue2DropPktRT         ),
	RTL837X_MAKE_MIB_COUNTER(82, 1, egrQueue1DropPktRT         ),
	RTL837X_MAKE_MIB_COUNTER(83, 1, egrQueue0DropPktRT         ),
	RTL837X_MAKE_MIB_COUNTER(84, 1, egrQueue7OutPktRT          ),
	RTL837X_MAKE_MIB_COUNTER(85, 1, egrQueue6OutPktRT          ),
	RTL837X_MAKE_MIB_COUNTER(86, 1, egrQueue5OutPktRT          ),
	RTL837X_MAKE_MIB_COUNTER(87, 1, egrQueue4OutPktRT          ),
	RTL837X_MAKE_MIB_COUNTER(88, 1, egrQueue3OutPktRT          ),
	RTL837X_MAKE_MIB_COUNTER(89, 1, egrQueue2OutPktRT          ),
	RTL837X_MAKE_MIB_COUNTER(90, 1, egrQueue1OutPktRT          ),
	RTL837X_MAKE_MIB_COUNTER(91, 1, egrQueue0OutPktRT          ),

	RTL837X_MAKE_MIB_COUNTER(92, 2, TxGoodCnt                  ),
	RTL837X_MAKE_MIB_COUNTER(94, 2, RxGoodCnt                  ),

	RTL837X_MAKE_MIB_COUNTER(96, 1, RxErrorCnt                 ),
	RTL837X_MAKE_MIB_COUNTER(97, 1, TxErrorCnt                 ),

	RTL837X_MAKE_MIB_COUNTER(98, 2, TxGoodCnt_phy              ),
	RTL837X_MAKE_MIB_COUNTER(100,2, RxGoodCnt_phy              ),

	RTL837X_MAKE_MIB_COUNTER(102, 1,RxErrorCnt_phy             ),
	RTL837X_MAKE_MIB_COUNTER(103, 1,TxErrorCnt_phy             )
};

static_assert(ARRAY_SIZE(rtl8372n_mib_counters) == RTL837X_MIB_END);

struct rtl8372n_pcs
{
	struct phylink_pcs pcs;
	struct rtl837x_priv *priv;
	int index;
};

/* 802.1D link-local addresses must reach the bridge for BPDU and group
 * forwarding policy. The chip groups 04..07, 09..0c and 0f under 04.
 * Leave MAC PAUSE (01) at its hardware drop setting.
 */
#define RTL8372N_RMA_TRAP_MASK (RTL8373_RMA_OP_CTRL_00_RMA_ACT_00_MASK | \
				RTL8373_RMA_OP_CTRL_00_PISO_LEAKY_00_MASK | \
				RTL8373_RMA_OP_CTRL_00_VLAN_LEAKY_00_MASK)
#define RTL8372N_RMA_TRAP(reg) { reg, false, RTL8372N_RMA_TRAP_MASK, \
				BIT(RTL8373_RMA_OP_CTRL_00_RMA_ACT_00_OFFSET) }

static const struct {
	u32 reg;
	bool action;
	u32 mask;
	u32 value;
} rtl8372n_flood_regs[] = {
	{ RTL8373_L2_UNKN_UC_FLD_PMSK_ADDR, false },
	{ RTL8373_L2_UNKN_MC_FLD_PMSK_ADDR, false },
	{ RTL8373_IPV4_UNKN_MC_FLD_PMSK_ADDR, false },
	{ RTL8373_IPV6_UNKN_MC_FLD_PMSK_ADDR, false },
	{ RTL8373_L2_BC_FLD_PMSK_ADDR, false },
	{ RTL8373_L2_PORT_UC_LM_ACT_ADDR(0), true },
	{ RTL8373_L2_PORT_MC_LM_ACT_ADDR(0), true },
	{ RTL8373_IPV4_PORT_MC_LM_ACT_ADDR(0), true },
	{ RTL8373_IPV6_PORT_MC_LM_ACT_ADDR(0), true },
	{ RTL8373_RMA_PTP_TRAP_CTRL_ADDR, false, RTL8373_RMA_PTP_TRAP_CTRL_CPU_PMSK_MASK,
	  BIT(RTL8373_RMA_PTP_TRAP_CTRL_CPU_PMSK_OFFSET + 1) },
	RTL8372N_RMA_TRAP(RTL8373_RMA_OP_CTRL_00_ADDR),
	RTL8372N_RMA_TRAP(RTL8373_RMA_OP_CTRL_02_ADDR),
	RTL8372N_RMA_TRAP(RTL8373_RMA_OP_CTRL_03_ADDR),
	RTL8372N_RMA_TRAP(RTL8373_RMA_OP_CTRL_04_ADDR),
	RTL8372N_RMA_TRAP(RTL8373_RMA_OP_CTRL_08_ADDR),
	RTL8372N_RMA_TRAP(RTL8373_RMA_OP_CTRL_0D_ADDR),
	RTL8372N_RMA_TRAP(RTL8373_RMA_OP_CTRL_0E_ADDR),
	RTL8372N_RMA_TRAP(RTL8373_RMA_OP_CTRL_LLDP_ADDR),
};

struct rtl8372n_vlan {
	u16 member;
	u16 untag;
	u16 blocked;
};

struct rtl8372n {
	struct rtl8372n_pcs pcs[RTL8372N_NUM_PORTS];
	/* DSA FDB work and RTNL VLAN updates share the indirect data window. */
	struct mutex table_lock;
	u16 pvid[RTL8372N_NUM_PORTS];
	u16 tagged_ports;
	u16 rx_ports;
	u16 switched;
	u16 mxl_faults;
	bool mxl_failed;
	/* DSA replays bridge VLANs before enabling filtering. Keep customer
	 * policy separate from the ten live service rows in the same table.
	 */
	struct rtl8372n_vlan vlan[RTL8372N_VLAN_MAX + 1];
	u16 c2s_count;
	u32 vlan_ctrl;
	bool mxl_filtering;
	struct notifier_block vlan_nb;
	struct dsa_switch *ds;
	u32 flood_saved[ARRAY_SIZE(rtl8372n_flood_regs)];
	u8 flood_count;
};

static int rtl8372n_detect(struct rtl837x_priv *priv)
{
	struct device *dev = priv->dev;
	int ret;
	u32 val;

    switch_chip_t sw_chip;

	ret = rtl837x_reg_read(priv, RTL8373_MODEL_NAME_INFO_ADDR, &val);
	if (ret)
		return ret;
    dev_info(dev, "CHIP_ID: 0x%08x \n", val);

	switch (val >> 8)
	{
		case 0x837300:
			sw_chip = CHIP_RTL8373;
			break;
		case 0x837200:
			sw_chip = CHIP_RTL8372;
			break;
		case 0x822400:
			sw_chip = CHIP_RTL8224;
			break;
		case 0x837370:
			sw_chip = CHIP_RTL8373N;
			break;
		case 0x837270:
			sw_chip = CHIP_RTL8372N;
			break;
		case 0x822470:
			sw_chip = CHIP_RTL8224N;
			break;
		case 0x8366A8:
			sw_chip = CHIP_RTL8366U;
			break;
		default:
			sw_chip = CHIP_END;
			break;
	}

	switch (sw_chip) {
        case CHIP_RTL8372N:
            dev_info(dev, "found an %s switch\n", chipid_to_chip_name(sw_chip));
            priv->num_ports = RTL8372N_NUM_PORTS;
            priv->mib_counters = rtl8372n_mib_counters;
            priv->num_mib_counters = ARRAY_SIZE(rtl8372n_mib_counters);
            break;
        case CHIP_RTL8373:
        case CHIP_RTL8224:
        case CHIP_RTL8372:
        case CHIP_RTL8373N:
        case CHIP_RTL8221B:
        case CHIP_RTL8224N:
            dev_info(dev, "found an %s switch\n", chipid_to_chip_name(sw_chip));
            dev_err(dev, "This switch is not yet supported!\n");
            return -ENODEV;
        default:
            dev_info(dev, "found an Unknown Realtek switch (id=0x%04x)\n",
                val);
            return -ENODEV;
	}

	return 0;
}

// Set Ingress frame type
static int rtl8372n_drop_untagged(struct rtl837x_priv *priv, int port, bool drop)
{
	// ACCEPT_FRAME_TYPE_ALL = 0,             /* untagged, priority-tagged and tagged */
	// ACCEPT_FRAME_TYPE_TAG_ONLY,         /* tagged */
	// ACCEPT_FRAME_TYPE_UNTAG_ONLY,     /* untagged and priority-tagged */
	// ACCEPT_FRAME_TYPE_END
	dev_dbg(priv->dev, "[%s]: port (%d), (%s)\n", __func__, port, drop ? "drop" : "keep");

	return rtl837x_reg_bits_write(priv, RTL8373_VLAN_PORT_AFT_ADDR(port),
			  RTL8373_VLAN_PORT_AFT_CTAG_ACCEPT_TYPE_MASK(port),
			  drop ? 1 : 0
			);
}

static int rtl8372n_get_vlan_4k(struct rtl837x_priv *priv, u32 vid,
				 struct rtl837x_vlan_4k *vlan4k)
{
	struct rtl8372n *chip = priv->chip_data;
	struct rtl837x_vlan_data vlan;
	int ret;

	guard(mutex)(&chip->table_lock);
	vlan.vid = vid;

	ret = rtl837x_vlan_get(priv, &vlan);
	if (ret)
	{
		dev_dbg(priv->dev, "[%s]: failed: ret: %d\n", __func__, ret);
		return ret;
	}

	vlan4k->vid = vlan.vid;
	vlan4k->member = vlan.mbr;
	vlan4k->untag = vlan.untag;
	vlan4k->fid = vlan.fid;

	return 0;
}
static int rtl8372n_set_vlan_4k(struct rtl837x_priv *priv,
			       const struct rtl837x_vlan_4k *vlan4k)
{
	struct rtl8372n *chip = priv->chip_data;
	struct rtl837x_vlan_data vlan = {};
	int ret;

	guard(mutex)(&chip->table_lock);
	vlan.vid = vlan4k->vid;
	vlan.mbr = vlan4k->member;
	vlan.untag = vlan4k->untag;
	vlan.fid = vlan4k->fid;
	vlan.ivl_en = 1;

	ret = rtl837x_vlan_set(priv, &vlan);
	if (ret)
	{
		dev_dbg(priv->dev, "rtl837x_vlan_set: failed: ret: %d\n", ret);
		return ret;
	}
	return 0;
}

static int rtl8372n_set_pvid(struct rtl837x_priv *priv, int port,
		     u32 vid)
{
	int ret;
	struct rtl8372n *chip_data = priv->chip_data;
	struct dsa_switch *ds = priv->ds;
	bool pvid_enabled;

	dev_dbg(priv->dev, "[%s]: port (%d), vid (%d)\n", __func__, port, vid);
	pvid_enabled = !!vid;

	ret = rtl837x_reg_bits_write(priv, RTL8373_VLAN_PORT_PB_VLAN_ADDR(port),
			  RTL8373_VLAN_PORT_PB_VLAN_PVID_MASK(port), vid
			);
	if (ret)
		return ret;

	/* If VLAN filtering is enabled and PVID is also enabled, we must
	 * not drop any untagged or C-tagged frames. Make sure to update the
	 * filtering setting.
	 */
	if (dsa_port_is_vlan_filtering(dsa_to_port(ds, port)))
		ret = rtl8372n_drop_untagged(priv, port, !pvid_enabled);
	if (ret) {
		if (rtl837x_reg_bits_write(priv, RTL8373_VLAN_PORT_PB_VLAN_ADDR(port),
					  RTL8373_VLAN_PORT_PB_VLAN_PVID_MASK(port),
					  chip_data->pvid[port]))
			dev_err(priv->dev, "port %d: cannot restore PVID\n", port);
		return ret;
	}

	chip_data->pvid[port] = vid;
	return 0;
}

static int rtl8372n_get_mib_counter(struct rtl837x_priv *priv,
                int port,
                const struct rtl837x_mib_counter *mib,
                u64 *mibvalue)
{
    int ret;
	u32 val_h, val_l, val;

    int mib_id = (mib->offset)/2;

	u32 tmp = (FIELD_PREP(RTL8373_INDIRECT_ACCESS_CTRL_PORT_ID_MASK, port) |
					FIELD_PREP(RTL8373_INDIRECT_ACCESS_CTRL_MIB_ID_MASK, mib_id) |
					FIELD_PREP(RTL8373_INDIRECT_ACCESS_CTRL_ACC_CMD_MASK, 1));

	ret = rtl837x_reg_write(priv, RTL8373_INDIRECT_ACCESS_CTRL_ADDR, tmp);
    if(ret) return ret;

	ret = regmap_read_poll_timeout(priv->map, RTL8373_INDIRECT_ACCESS_CTRL_ADDR, tmp, ((tmp & RTL8373_INDIRECT_ACCESS_CTRL_ACC_CMD_MASK) == 0), 0, 1000);
    if(ret) return ret;

	if (mib->length > 1)
	{
		ret = rtl837x_reg_read(priv, RTL8373_INDIRECT_ACCESS_CNT_L_ADDR, &val_l);
		if(ret) return ret;
		ret = rtl837x_reg_read(priv, RTL8373_INDIRECT_ACCESS_CNT_H_ADDR, &val_h);
		if(ret) return ret;
		*mibvalue = ((u64)val_l << 32) | val_h;
		return 0;
	} else
	{
		if(mib->offset % 2)
			ret = rtl837x_reg_read(priv, RTL8373_INDIRECT_ACCESS_CNT_H_ADDR, &val);
		else
			ret = rtl837x_reg_read(priv, RTL8373_INDIRECT_ACCESS_CNT_L_ADDR, &val);
		if (!ret)
			*mibvalue = val;
		return ret;
	}
}

static int rtl8372n_enable_vlan(struct rtl837x_priv *priv, bool enable)
{
    return 0;
}

static enum dsa_tag_protocol rtl8372n_get_tag_protocol(struct dsa_switch *ds,
                                                        int port,
                                                        enum dsa_tag_protocol mp)
{
    struct rtl837x_priv *priv = ds->priv;
	struct device *dev = priv->dev;
    dev_dbg(dev, "get_DSA_PROTO port:%d\n", port);

	return priv->tag_proto;
}

static int rtl8372n_mdio_phy_read_c22(struct mii_bus *bus, int addr, int regnum)
{
	struct rtl837x_priv *priv = bus->priv;
	u16 val;

	int ret = priv->ops->phy_read_c22(priv, addr, regnum, &val);
	if (ret)
		return ret;

	return val;
}

static int rtl8372n_mdio_phy_write_c22(struct mii_bus *bus, int addr, int regnum, u16 val)
{
	struct rtl837x_priv *priv = bus->priv;

	return priv->ops->phy_write_c22(priv, addr, regnum, val);
}

static int rtl8372n_mdio_phy_read_c45(struct mii_bus *bus, int port, int devad, int regnum)
{
	struct rtl837x_priv *priv = bus->priv;
	u16 val;
	int ret = priv->ops->phy_read_c45(priv, port, devad, regnum, &val);
	if (ret)
		return ret;

	return val;
}

static int rtl8372n_mdio_phy_write_c45(struct mii_bus *bus, int port, int devad, int regnum, u16 val)
{
	struct rtl837x_priv *priv = bus->priv;

	return priv->ops->phy_write_c45(priv, port, devad, regnum, val);
}

static int rtl8372n_setup_mdio(struct rtl837x_priv *priv)
{
	struct device_node *np = priv->dev->of_node;
    struct device_node *mnp;
	struct dsa_switch *ds = priv->ds;
	struct device *dev = priv->dev;
	struct mii_bus *bus;
	static int idx;
	int ret = 0;

    mnp = of_get_child_by_name(np, "mdio");

	if (mnp && !of_device_is_available(mnp))
		goto out;

	bus = devm_mdiobus_alloc(dev);
	if (!bus) {
		ret = -ENOMEM;
		goto out;
	}

#if LINUX_VERSION_CODE >= KERNEL_VERSION(6,12,44)
	if (!mnp)
		ds->user_mii_bus = bus;
#endif

    bus->priv = priv;
	bus->name = KBUILD_MODNAME "-mii";
	snprintf(bus->id, MII_BUS_ID_SIZE, KBUILD_MODNAME "-%d", idx++);
	bus->read = rtl8372n_mdio_phy_read_c22;
	bus->write = rtl8372n_mdio_phy_write_c22;
	bus->read_c45 = rtl8372n_mdio_phy_read_c45;
	bus->write_c45 = rtl8372n_mdio_phy_write_c45;
	bus->parent = dev;
	bus->phy_mask = ~ds->phys_mii_mask;

	ret = devm_of_mdiobus_register(dev, bus, mnp);
	if (ret) {
		dev_err(dev, "failed to register MDIO bus: %d\n", ret);
	}

out:
	of_node_put(mnp);
	return ret;
}

static int rtl8372n_pcs_validate(struct phylink_pcs *pcs,
			       unsigned long *supported,
			       const struct phylink_link_state *state)
{
	return 0;
}
/* Program each lane once per major phylink configuration. Reprogramming
 * a live lane from mac_link_up resets the receiver that just acquired link.
 */
static int rtl8372n_pcs_post_config(struct phylink_pcs *pcs,
				     phy_interface_t interface)
{
	struct rtl8372n_pcs *lane = container_of(pcs, struct rtl8372n_pcs, pcs);

	/* Both lanes share the indirect SerDes data and command registers. */
	guard(mutex)(&lane->priv->sds_lock);
	return rtl837x_serdes_set_mode(lane->priv, PORT_TO_SERDES_IDX(lane->index),
				       phy_interface_to_rtk_sds_mode(interface));
}

static void rtl8372n_sds_pcs_get_state(struct phylink_pcs *pcs, unsigned int neg_mode,
				       struct phylink_link_state *state)
{
	struct rtl8372n_pcs *lane = container_of(pcs, struct rtl8372n_pcs, pcs);
	struct rtl837x_priv *priv = lane->priv;
	int port = lane->index;
	u32 link, duplex, rx, tx, speed;

	/* phylink presets link to one. Never publish a partial MDIO sample. */
	state->link = false;
	state->an_complete = false;
	state->pause &= ~(MLO_PAUSE_RX | MLO_PAUSE_TX);
	if (rtl837x_reg_bits_read(priv, RTL8373_MAC_LINK_STS_ADDR, BIT(port), &link) ||
	    !link ||
	    rtl837x_reg_bits_read(priv, RTL8373_MAC_LINK_DUP_STS_ADDR, BIT(port), &duplex) ||
	    rtl837x_reg_bits_read(priv, RTL8373_MAC_RX_PAUSE_STS_ADDR, BIT(port), &rx) ||
	    rtl837x_reg_bits_read(priv, RTL8373_MAC_TX_PAUSE_STS_ADDR, BIT(port), &tx) ||
	    rtl837x_reg_bits_read(priv, RTL8373_MAC_LINK_SPD_STS_ADDR(port),
				   RTL8373_MAC_LINK_SPD_STS_SPD_STS_9_0_MASK(port), &speed))
		return;

	switch (speed) {
	case 0:
		state->speed = SPEED_10;
		break;
	case 1:
		state->speed = SPEED_100;
		break;
	case 2:
		state->speed = SPEED_1000;
		break;
	case 4:
		state->speed = SPEED_10000;
		break;
	case 5:
		state->speed = SPEED_2500;
		break;
	case 6:
		state->speed = SPEED_5000;
		break;
	default:
		return;
	}

	state->duplex = duplex;
	if (rx)
		state->pause |= MLO_PAUSE_RX;
	if (tx)
		state->pause |= MLO_PAUSE_TX;
	state->an_complete = true;
	state->link = true;
}

static int rtl8372n_pcs_config(struct phylink_pcs *pcs, unsigned int neg_mode,
			     phy_interface_t interface,
			     const unsigned long *advertising,
			     bool permit_pause_to_mac)
{
	return 0;
}

static void rtl8372n_pcs_an_restart(struct phylink_pcs *pcs)
{
}

static const struct phylink_pcs_ops rtl8372n_sds_pcs_ops = {
	.pcs_validate = rtl8372n_pcs_validate,
	.pcs_post_config = rtl8372n_pcs_post_config,
	.pcs_get_state = rtl8372n_sds_pcs_get_state,
	.pcs_config = rtl8372n_pcs_config,
	.pcs_an_restart = rtl8372n_pcs_an_restart,
};

static void rtl8372n_phylink_get_caps(struct dsa_switch *ds, int port,
				       struct phylink_config *config)
{
	if ((port == 3) || (port == 8)) {
		__set_bit(PHY_INTERFACE_MODE_10GKR, config->supported_interfaces);
		__set_bit(PHY_INTERFACE_MODE_10GBASER, config->supported_interfaces);
        __set_bit(PHY_INTERFACE_MODE_USXGMII, config->supported_interfaces);
        __set_bit(PHY_INTERFACE_MODE_1000BASEX, config->supported_interfaces);
        __set_bit(PHY_INTERFACE_MODE_2500BASEX, config->supported_interfaces);

		config->mac_capabilities = MAC_10000FD | MAC_5000FD | MAC_2500FD | MAC_1000 | MAC_100 | MAC_10 |
                                    MAC_SYM_PAUSE | MAC_ASYM_PAUSE;
	} else {
		__set_bit(PHY_INTERFACE_MODE_INTERNAL, config->supported_interfaces);
		config->mac_capabilities = MAC_2500FD | MAC_1000 | MAC_100 | MAC_10 |
                                    MAC_SYM_PAUSE | MAC_ASYM_PAUSE;
	}
}

static struct phylink_pcs *rtl8372n_phylink_mac_select_pcs(struct phylink_config *config,
						phy_interface_t interface)
{
	struct dsa_port *dp = dsa_phylink_to_port(config);
	struct rtl837x_priv *priv = dp->ds->priv;
	struct rtl8372n *chip_data = priv->chip_data;

	if (IS_SERDES_PORT(dp->index))
		return &(chip_data->pcs[dp->index].pcs);
	return NULL;
}

static void rtl8372n_phylink_mac_config(struct phylink_config *config, unsigned int mode,
			const struct phylink_link_state *state)
{
	/* The PCS selects the SerDes mode in pcs_post_config. */
}

static void rtl8372n_phylink_mac_link_down(struct phylink_config *config, unsigned int mode,
				phy_interface_t interface)
{
	/* The switch tracks the PHY and PCS link state in hardware. */
}

static void rtl8372n_phylink_mac_link_up(struct phylink_config *config,
			struct phy_device *phy, unsigned int mode,
			phy_interface_t interface, int speed, int duplex,
			bool tx_pause, bool rx_pause)
{
	/* The switch tracks the PHY and PCS link state in hardware. */
}

static const struct phylink_mac_ops rtl8372n_phylink_mac_ops = {
	.mac_select_pcs	= rtl8372n_phylink_mac_select_pcs,
	.mac_config	= rtl8372n_phylink_mac_config,
	.mac_link_down	= rtl8372n_phylink_mac_link_down,
	.mac_link_up	= rtl8372n_phylink_mac_link_up,
};


static int of_extra_init(struct dsa_switch *ds)
{
    struct rtl837x_priv *priv = ds->priv;
	struct device_node *np = ds->dev->of_node;
	const __be32 *list;
	int size, data_len, ret;
	u32 reg, mask, val;

	list = of_get_property(np, "extra-init", &size);
	if (!list || !size)
		return 0;
	if (size % (3 * sizeof(*list)))
		return -EINVAL;

	data_len = size / (3*sizeof(__be32));
	for (int i=0; i<data_len; i++)
	{
		reg = be32_to_cpu(*list);
		list++;
		mask = be32_to_cpu(*list);
		list++;
		val = be32_to_cpu(*list);
		list++;
		dev_dbg(ds->dev, "of_extra_init: reg:0x%04X mask:0x%08X val:0x%08X\n", 
							reg, mask, val);
		if (!mask)
			return -EINVAL;
		ret = rtl837x_reg_bits_write(priv, reg, mask, val);
		if (ret)
			return ret;
	}
	return 0;
}

static int rtl8372n_set_tag_rtl(struct dsa_switch *ds)
{
	int ret;
    struct rtl837x_priv *priv = ds->priv;
	struct dsa_port *dp, *cpu_dp = NULL;
	dev_dbg(priv->dev, "[%s]\n", __func__);

	// Only support one CPU port
	dsa_switch_for_each_cpu_port(dp, ds) {
		cpu_dp = dp;
		break;
	}

	if (!cpu_dp || !cpu_dp->conduit)
		return -ENODEV;

	// Set external CPU port
	ret = rtl837x_reg_bits_write(priv, RTL8373_EXT_CPU_CTRL_ADDR,
			  RTL8373_EXT_CPU_CTRL_PORT_MASK, cpu_dp->index
			);
	if (ret)
		return ret;

	/* Select the CPU port before enabling tag insertion. */
	ret = rtl837x_reg_bits_write(priv, RTL8373_CPU_TAG_AWARE_CTRL_ADDR,
				     BIT(cpu_dp->index), 1);
	if (ret)
		return ret;
	ret = regmap_update_bits(priv->map, RTL8373_CPU_TAG_CTRL_ADDR,
				 RTL8373_CPU_TAG_CTRL_EXT_CPUTAG_INSERTMOD_MASK |
				 RTL8373_CPU_TAG_CTRL_EXT_CPUTAG_EN_MASK,
				 RTL8373_CPU_TAG_CTRL_EXT_CPUTAG_EN_MASK);
	if (ret) {
		if (rtl837x_reg_bits_write(priv, RTL8373_CPU_TAG_AWARE_CTRL_ADDR,
					   BIT(cpu_dp->index), 0))
			dev_err(priv->dev, "cannot undo CPU tag awareness\n");
		return ret;
	}

	return 0;
}

static int rtl8372n_teardown_tag_rtl(struct dsa_switch *ds)
{
	struct rtl837x_priv *priv = ds->priv;
	struct dsa_port *dp;
	int ret, err;

	ret = regmap_update_bits(priv->map, RTL8373_CPU_TAG_CTRL_ADDR,
				 RTL8373_CPU_TAG_CTRL_EXT_CPUTAG_INSERTMOD_MASK |
				 RTL8373_CPU_TAG_CTRL_EXT_CPUTAG_EN_MASK,
				 FIELD_PREP(RTL8373_CPU_TAG_CTRL_EXT_CPUTAG_INSERTMOD_MASK, 2));
	dsa_switch_for_each_cpu_port(dp, ds) {
		err = rtl837x_reg_bits_write(priv, RTL8373_CPU_TAG_AWARE_CTRL_ADDR,
					     BIT(dp->index), 0);
		if (!ret)
			ret = err;
	}
	return ret;
}

/* Directed CPU traffic never learns. Lookup misses must reach the flood
 * masks, then S-VLAN membership and isolation select the sole egress.
 * All four miss actions use the same two bits per ingress port.
 */
static int rtl8372n_set_mxl_flood(struct dsa_switch *ds)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	u32 ports = chip->tagged_ports | dsa_cpu_ports(ds);
	u32 actions = 0;
	int i, ret;

	for (i = 0; i < RTL8372N_NUM_PORTS; i++)
		if (ports & BIT(i))
			actions |= RTL8373_L2_PORT_UC_LM_ACT_ACT_MASK(i);

	for (i = 0; i < ARRAY_SIZE(rtl8372n_flood_regs); i++) {
		u32 reg = rtl8372n_flood_regs[i].reg;
		u32 val;

		ret = rtl837x_reg_read(priv, reg, &val);
		if (ret)
			return ret;
		/* An MDIO error may occur after a partial write. */
		chip->flood_saved[i] = val;
		chip->flood_count = i + 1;
		if (rtl8372n_flood_regs[i].mask)
			val = (val & ~rtl8372n_flood_regs[i].mask) | rtl8372n_flood_regs[i].value;
		else if (rtl8372n_flood_regs[i].action)
			val &= ~actions;
		else
			val = (val & ~RTL8373_L2_UNKN_UC_FLD_PMSK_PORTMASK_MASK) | ports;
		ret = rtl837x_reg_write(priv, reg, val);
		if (ret)
			return ret;
	}

	return 0;
}

static int rtl8372n_set_fid(struct rtl837x_priv *priv, int port, u8 fid)
{
	return rtl837x_reg_bits_write(priv, RTL8373_PORT_BASED_FID_ADDR(port),
				      RTL8373_PORT_BASED_FID_FID_MASK(port), fid);
}

static void rtl8372n_teardown_tag_8021q(struct dsa_switch *ds)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	struct dsa_port *dp;

	if (rtl837x_reg_bits_write(priv, RTL8373_VLAN_CTRL_ADDR,
				   RTL8373_VLAN_CTRL_CVLAN_FILTER_MASK, 1))
		dev_err(priv->dev, "cannot restore C-VLAN filtering\n");
	if (rtl837x_reg_write(priv, RTL8373_VS_UPLINK_PORT_ADDR, 0))
		dev_err(priv->dev, "cannot disable service port\n");

	while (chip->flood_count) {
		int i = --chip->flood_count;
		u32 reg = rtl8372n_flood_regs[i].reg;

		if (rtl837x_reg_write(priv, reg, chip->flood_saved[i]))
			dev_err(priv->dev, "cannot restore flood register %#x\n", reg);
	}

	/* A port can have been marked unused if user netdev setup failed. */
	dsa_switch_for_each_port(dp, ds) {
		int port = dp->index;
		struct rtl837x_vlan_4k vlan = {};

		if (!((chip->tagged_ports | dsa_cpu_ports(ds)) & BIT(port)))
			continue;
		if (rtl8372n_set_fid(priv, port, 0))
			dev_err(priv->dev, "port %d: cannot restore FID\n", port);
		if (!(chip->tagged_ports & BIT(port)))
			continue;

		vlan.vid = dsa_tag_8021q_standalone_vid(dp);
		if (rtl837x_reg_bits_write(priv, RTL8373_VS_PORT_DFLT_SVID_ADDR(port),
					  RTL8373_VS_PORT_DFLT_SVID_PORT_DFLT_SVID_MASK(port), 0))
			dev_err(priv->dev, "port %d: cannot clear default SVID\n", port);
		if (priv->ops->set_vlan_4k(priv, &vlan))
			dev_err(priv->dev, "cannot clear SVID %u\n", vlan.vid);
		vlan_vid_del(dsa_port_to_conduit(dp), htons(ETH_P_8021Q), vlan.vid);
		chip->tagged_ports &= ~BIT(port);
		if (chip->rx_ports & BIT(port)) {
			vlan.vid += RTL8372N_RX_PORT_OFFSET;
			if (priv->ops->set_vlan_4k(priv, &vlan))
				dev_err(priv->dev, "cannot clear RX SVID %u\n", vlan.vid);
			vlan_vid_del(dsa_port_to_conduit(dp), htons(ETH_P_8021Q), vlan.vid);
			chip->rx_ports &= ~BIT(port);
		}
	}
	if (regmap_update_bits(priv->map, RTL8373_PORT_BASED_FID_EN_ADDR,
			       dsa_cpu_ports(ds), 0))
		dev_err(priv->dev, "cannot restore CPU FID mode\n");
	chip->switched = 0;
	chip->mxl_faults = 0;
	chip->mxl_failed = false;
	chip->mxl_filtering = false;
	chip->c2s_count = 0;
	memset(chip->vlan, 0, sizeof(chip->vlan));
	memset(chip->pvid, 0, sizeof(chip->pvid));
	ds->vlan_filtering_is_global = false;
}

/* Each C2S entry has a 12-bit SVID in its low word. The high word
 * contains CVID[21:10] and the ingress port mask[9:0]. Publish it last.
 */
#define RTL8372N_C2S_MATCH GENMASK(21, 0)
#define RTL8372N_C2S_VID GENMASK(21, 10)

/* Verify writes which can open a forwarding path. */
static int rtl8372n_write_checked(struct rtl837x_priv *priv, u32 reg, u32 mask, u32 val)
{
	u32 check;
	int ret;

	ret = rtl837x_reg_bits_write(priv, reg, mask, val);
	if (ret)
		return ret;
	ret = rtl837x_reg_bits_read(priv, reg, mask, &check);
	if (ret)
		return ret;
	return val == check ? 0 : -EIO;
}

static int rtl8372n_set_tag_8021q(struct dsa_switch *ds)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	u32 cpu = dsa_cpu_ports(ds);
	u32 users = dsa_user_ports(ds);
	struct dsa_port *dp;
	int i, ret;

	if (ds->index > 7 || users & ~GENMASK(8, 4))
		return -EINVAL;

	/* Report traps to the external CPU. Drop untagged service input,
	 * take priority from the C-tag and use each downlink's default SVID.
	 */
	ret = rtl837x_reg_bits_write(priv, RTL8373_SVLAN_TRAP_CTRL_ADDR,
				     RTL8373_SVLAN_TRAP_CTRL_CPU_PMSK_MASK, BIT(1));
	if (ret)
		return ret;
	ret = regmap_update_bits(priv->map, RTL8373_VS_CTRL_ADDR,
				 RTL8373_VS_CTRL_SPRISEL_MASK | RTL8373_VS_CTRL_UNTAG_MASK |
				 RTL8373_VS_CTRL_UIFSEG_MASK,
				 FIELD_PREP(RTL8373_VS_CTRL_SPRISEL_MASK, 1));
	if (ret)
		return ret;
	ret = rtl837x_reg_write(priv, RTL8373_VS_GLB_CTRL_ADDR, ETH_P_8021Q);
	if (ret)
		return ret;

	/* No C-to-S match may survive a previous switch configuration. */
	for (i = 0; i <= RTL837x_C2SIDXMAX; i++) {
		ret = rtl8372n_write_checked(priv, RTL8373_VLAN_C2S_ENTRY_ADDR(i) + 4,
					  RTL8372N_C2S_MATCH, 0);
		if (ret)
			return ret;
		ret = rtl837x_reg_write(priv, RTL8373_VLAN_C2S_ENTRY_ADDR(i), 0);
		if (ret)
			return ret;
	}

	/* Force CPU lookups into an empty, non-learning domain. A hit on a
	 * moved MAC in the bridge FID could otherwise discard a directed TX
	 * before its two-port service VLAN selects the requested egress.
	 */
	dsa_switch_for_each_cpu_port(dp, ds) {
		ret = rtl8372n_set_fid(priv, dp->index, RTL8372N_CPU_FID);
		if (ret)
			goto rollback;
	}
	ret = regmap_update_bits(priv->map, RTL8373_PORT_BASED_FID_EN_ADDR, cpu, cpu);
	if (ret)
		goto rollback;

	dsa_switch_for_each_user_port(dp, ds) {
		int port = dp->index;
		struct rtl837x_vlan_4k vlan = {
			.vid = dsa_tag_8021q_standalone_vid(dp),
			.member = cpu | BIT(port),
			.untag = BIT(port),
		};

		ret = vlan_vid_add(dsa_port_to_conduit(dp), htons(ETH_P_8021Q), vlan.vid);
		if (ret)
			goto rollback;
		chip->tagged_ports |= BIT(port);

		ret = priv->ops->set_vlan_4k(priv, &vlan);
		if (ret)
			goto rollback;
		ret = rtl8372n_set_fid(priv, port, RTL8372N_CPU_FID);
		if (ret)
			goto rollback;
		ret = rtl837x_reg_bits_write(priv, RTL8373_VS_PORT_DFLT_SVID_ADDR(port),
					     RTL8373_VS_PORT_DFLT_SVID_PORT_DFLT_SVID_MASK(port),
					     vlan.vid);
		if (ret)
			goto rollback;

		/* A switched ingress identifies its source even on a miss.
		 * The isolation matrix limits local copies to bridge peers.
		 * Strip only the outer service tag on every user egress.
		 */
		vlan.vid += RTL8372N_RX_PORT_OFFSET;
		vlan.member = cpu | users;
		vlan.untag = users;
		ret = vlan_vid_add(dsa_port_to_conduit(dp), htons(ETH_P_8021Q), vlan.vid);
		if (ret)
			goto rollback;
		chip->rx_ports |= BIT(port);
		ret = priv->ops->set_vlan_4k(priv, &vlan);
		if (ret)
			goto rollback;
	}

	ret = rtl8372n_set_mxl_flood(ds);
	if (ret)
		goto rollback;

	/* Start transparent until DSA has replayed the bridge membership.
	 * S-VLAN filtering is always enforced.
	 */
	ret = rtl837x_reg_bits_write(priv, RTL8373_VLAN_CTRL_ADDR,
				     RTL8373_VLAN_CTRL_CVLAN_FILTER_MASK, 0);
	if (ret)
		goto rollback;

	/* Activate stacking only once every user and RX filter is ready. */
	ret = rtl837x_reg_write(priv, RTL8373_VS_UPLINK_PORT_ADDR, cpu);
	if (!ret) {
		ds->vlan_filtering_is_global = true;
		return 0;
	}

rollback:
	rtl8372n_teardown_tag_8021q(ds);
	return ret;
}

static int rtl8372n_change_tag_protocol(struct dsa_switch *ds,
					enum dsa_tag_protocol proto)
{
	struct rtl837x_priv *priv = ds->priv;
	int ret;

	if (proto == priv->tag_proto)
		return 0;
	/* Only DT selection before DSA exposes the ports is safe. A live
	 * change would also require draining PPE entries and bridge VLANs.
	 */
	if (ds->setup)
		return -EBUSY;
	if (!IS_ENABLED(CONFIG_NET_DSA_TAG_MXL862_8021Q) ||
	    proto != DSA_TAG_PROTO_MXL862_8021Q)
		return -EPROTONOSUPPORT;

	ret = rtl8372n_teardown_tag_rtl(ds);
	if (ret)
		return ret;
	ret = rtl8372n_set_tag_8021q(ds);
	if (ret)
		return ret;

	priv->tag_proto = proto;
	return 0;
}

static int rtl8372n_port_set_isolation(struct rtl837x_priv *priv, int port,
					u32 mask)
{
	return rtl837x_reg_write(priv, RTL8373_PORT_ISO_PORT_PMSK_ADDR(port), mask);
}

static int rtl8372n_port_add_isolation(struct rtl837x_priv *priv, int port,
					u32 mask)
{
	return rtl837x_reg_bits_write(priv, RTL8373_PORT_ISO_PORT_PMSK_ADDR(port), 
				  mask, 0xffffffff);
}

static int rtl8372n_port_remove_isolation(struct rtl837x_priv *priv, int port,
					   u32 mask)
{
	return rtl837x_reg_bits_write(priv, RTL8373_PORT_ISO_PORT_PMSK_ADDR(port), 
				  mask, 0);
}

static void rtl8372n_get_strings(struct dsa_switch *ds, int port, u32 stringset,
			 uint8_t *data)
{
	struct rtl837x_priv *priv = ds->priv;
	const struct rtl837x_mib_counter *mib;
	int i;

	if (port >= priv->num_ports)
		return;

	for (i = 0; i < priv->num_mib_counters; i++) {
		mib = &priv->mib_counters[i];
		strncpy(data + i * ETH_GSTRING_LEN,
			mib->name, ETH_GSTRING_LEN);
	}
	strscpy(data + i * ETH_GSTRING_LEN, "l2_learned_entries", ETH_GSTRING_LEN);
	if (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q)
		strscpy(data + (i + 1) * ETH_GSTRING_LEN, "mxl_c2s_entries", ETH_GSTRING_LEN);
}

static void rtl8372n_get_ethtool_stats(struct dsa_switch *ds, int port, uint64_t *data)
{
	struct rtl837x_priv *priv = ds->priv;
	u32 count;
	int i;
	int ret;
	const struct rtl837x_mib_counter *mib;

	if (port >= priv->num_ports)
		return;

	mutex_lock(&priv->mib_lock);
	for (i = 0; i < priv->num_mib_counters; i++) {
		u64 mibvalue;

		mib = &priv->mib_counters[i];
		ret = priv->ops->get_mib_counter(priv, port, mib, &mibvalue);
		if (ret) {
			/* A failed sample must not look like an idle port. */
			mibvalue = U64_MAX;
			dev_err_ratelimited(priv->dev, "[%s]: Error reading MIB counter %s\n", __func__,
				mib->name);
		}
		data[i] = mibvalue;
	}
	mutex_unlock(&priv->mib_lock);

	ret = rtl837x_reg_bits_read(priv, RTL8373_L2_LRN_PORT_CONSTRT_CNT_ADDR(port),
				     RTL8373_L2_LRN_PORT_CONSTRT_CNT_LRN_CNT_MASK, &count);
	if (ret)
		dev_err_ratelimited(priv->dev, "port %d: cannot read learned count (%d)\n",
				    port, ret);
	data[i] = ret ? U64_MAX : count;

	/* The C2S table is shared by all users. Count only active entries. */
	if (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q) {
		struct rtl8372n *chip = priv->chip_data;

		data[i + 1] = chip->mxl_filtering && !chip->mxl_failed ? chip->c2s_count : 0;
	}
}

static int rtl8372n_get_sset_count(struct dsa_switch *ds, int port, int sset)
{
	struct rtl837x_priv *priv = ds->priv;

	/* We only support SS_STATS */
	if (sset != ETH_SS_STATS)
		return 0;
	if (port >= priv->num_ports)
		return -EINVAL;

	return priv->num_mib_counters + 1 +
	       (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q);
}

static void rtl8372n_get_phy_stats(struct dsa_switch *ds, int port,
				    struct ethtool_eth_phy_stats *phy_stats)
{
	struct rtl837x_priv *priv = ds->priv;
	const struct rtl837x_mib_counter *mib;

	mib = &priv->mib_counters[RTL837X_MIB_dot3StatsSymbolErrors];

	mutex_lock(&priv->mib_lock);
	priv->ops->get_mib_counter(priv, port, mib,
				   &phy_stats->SymbolErrorDuringCarrier);
	mutex_unlock(&priv->mib_lock);
}

static void rtl8372n_get_mac_stats(struct dsa_switch *ds, int port,
				    struct ethtool_eth_mac_stats *mac_stats)
{
	u64 cnt[RTL837X_MIB_END] = {
		[RTL837X_MIB_ifOutOctets] = 1,
		[RTL837X_MIB_ifOutMulticastPkts] = 1,
		[RTL837X_MIB_ifOutBroadcastPkts] = 1,
		[RTL837X_MIB_falseCarrieimes] = 1,
		[RTL837X_MIB_ifInOctets] = 1,
		[RTL837X_MIB_ifInMulticastPkts] = 1,
		[RTL837X_MIB_ifInBroadcastPkts] = 1,
		[RTL837X_MIB_dot3StatsSingleCollisionFrames] = 1,
		[RTL837X_MIB_dot3StatsMultipleCollisionFrames] = 1,
		[RTL837X_MIB_framingErrors] = 1,
		[RTL837X_MIB_dot3StatsDeferredTransmissions] = 1,
		[RTL837X_MIB_dot3StatsLateCollisions] = 1,
		[RTL837X_MIB_dot3StatsExcessiveCollisions] = 1,
		[RTL837X_MIB_TxGoodCnt] = 1,
		[RTL837X_MIB_RxGoodCnt] = 1,
	};

	struct rtl837x_priv *priv = ds->priv;
	int ret = 0;
	int i;

	mutex_lock(&priv->mib_lock);
	for (i = 0; i < RTL837X_MIB_END; i++) {
		const struct rtl837x_mib_counter *mib = &priv->mib_counters[i];

		/* Only fetch required MIB counters (marked = 1 above) */
		if (!cnt[i])
			continue;

		ret = priv->ops->get_mib_counter(priv, port, mib, &cnt[i]);
		if (ret)
			break;
	}
	mutex_unlock(&priv->mib_lock);
	if (ret)
		return;

	mac_stats->FramesTransmittedOK = cnt[RTL837X_MIB_TxGoodCnt];
	mac_stats->SingleCollisionFrames =
		cnt[RTL837X_MIB_dot3StatsSingleCollisionFrames];
	mac_stats->MultipleCollisionFrames =
		cnt[RTL837X_MIB_dot3StatsMultipleCollisionFrames];
	mac_stats->FramesReceivedOK = cnt[RTL837X_MIB_RxGoodCnt];
	mac_stats->FrameCheckSequenceErrors =
		cnt[RTL837X_MIB_framingErrors];
	if (cnt[RTL837X_MIB_ifOutOctets] >= 18 * mac_stats->FramesTransmittedOK)
		mac_stats->OctetsTransmittedOK = cnt[RTL837X_MIB_ifOutOctets] -
			18 * mac_stats->FramesTransmittedOK;
	mac_stats->FramesWithDeferredXmissions =
		cnt[RTL837X_MIB_dot3StatsDeferredTransmissions];
	mac_stats->LateCollisions = cnt[RTL837X_MIB_dot3StatsLateCollisions];
	mac_stats->FramesAbortedDueToXSColls =
		cnt[RTL837X_MIB_dot3StatsExcessiveCollisions];
	mac_stats->CarrierSenseErrors = cnt[RTL837X_MIB_falseCarrieimes];
	if (cnt[RTL837X_MIB_ifInOctets] >= 18 * mac_stats->FramesReceivedOK)
		mac_stats->OctetsReceivedOK = cnt[RTL837X_MIB_ifInOctets] -
			18 * mac_stats->FramesReceivedOK;
	mac_stats->MulticastFramesXmittedOK =
		cnt[RTL837X_MIB_ifOutMulticastPkts];
	mac_stats->BroadcastFramesXmittedOK =
		cnt[RTL837X_MIB_ifOutBroadcastPkts];
	mac_stats->MulticastFramesReceivedOK =
		cnt[RTL837X_MIB_ifInMulticastPkts];
	mac_stats->BroadcastFramesReceivedOK =
		cnt[RTL837X_MIB_ifInBroadcastPkts];
}

static void rtl8372n_get_ctrl_stats(struct dsa_switch *ds, int port,
				     struct ethtool_eth_ctrl_stats *ctrl_stats)
{
	struct rtl837x_priv *priv = ds->priv;
	const struct rtl837x_mib_counter *mib = 
		  &priv->mib_counters[RTL837X_MIB_dot3ControlInUnknownOpcodes];

	mutex_lock(&priv->mib_lock);
	priv->ops->get_mib_counter(priv, port, mib,
			  &ctrl_stats->UnsupportedOpcodesReceived);
	mutex_unlock(&priv->mib_lock);
}

static int rtl8372n_wait_flush(struct rtl837x_priv *priv)
{
	u32 val;

	return regmap_read_poll_timeout(priv->map, RTL8373_L2_TBL_FLUSH_CMD_ADDR,
					val, !(val & RTL8373_L2_TBL_FLUSH_CMD_FLUSH_BUSY_MASK),
					20, 20000);
}

/* Restore the idle selector before enabling active-low link-down ageing.
 * A failed MDIO transaction may still have started a flush. Never change
 * the selector while it is busy, even when recovering from an error.
 */
static int rtl8372n_flush_restore(struct rtl837x_priv *priv)
{
	u32 val;
	int ret;

	ret = rtl8372n_wait_flush(priv);
	if (ret)
		return ret;
	ret = rtl8372n_write_checked(priv, RTL8373_L2_TBL_FLUSH_MODE_ADDR,
				     RTL8373_L2_TBL_FLUSH_MODE_FLUSH_TYPE_MASK |
				     RTL8373_L2_TBL_FLUSH_MODE_FLUSH_MODE_MASK, 0);
	if (ret)
		return ret;

	/* ACT is a trigger. Do not replay a sampled command on read-modify-write. */
	ret = rtl837x_reg_write(priv, RTL8373_L2_TBL_FLUSH_CMD_ADDR, 0);
	if (ret)
		return ret;
	ret = rtl837x_reg_read(priv, RTL8373_L2_TBL_FLUSH_CMD_ADDR, &val);
	if (ret)
		return ret;
	if (val & (RTL8373_L2_TBL_FLUSH_CMD_FLUSH_PMSK_MASK |
		   RTL8373_L2_TBL_FLUSH_CMD_FLUSH_BUSY_MASK))
		return -EIO;

	return rtl8372n_write_checked(priv, RTL8373_L2_CTRL_ADDR,
				      RTL8373_L2_CTRL_LINKDOWN_AGEOUT_MASK, 0);
}

/* Mode zero selects a port mask. Preserve static entries on fast age. */
static int rtl8372n_flush_ports(struct rtl837x_priv *priv, u32 ports, bool all)
{
	struct rtl8372n *chip = priv->chip_data;
	int ret, err;

	guard(mutex)(&chip->table_lock);
	ret = rtl8372n_wait_flush(priv);
	if (ret)
		return ret;

	if (all) {
		ret = rtl8372n_write_checked(priv, RTL8373_L2_CTRL_ADDR,
					     RTL8373_L2_CTRL_LINKDOWN_AGEOUT_MASK, 1);
		if (ret)
			goto restore;
		/* Drain any link-down flush that raced the disable. */
		ret = rtl8372n_wait_flush(priv);
		if (ret)
			goto restore;
	}

	ret = rtl8372n_write_checked(priv, RTL8373_L2_TBL_FLUSH_MODE_ADDR,
				     RTL8373_L2_TBL_FLUSH_MODE_FLUSH_TYPE_MASK |
				     RTL8373_L2_TBL_FLUSH_MODE_FLUSH_MODE_MASK,
				     all ? RTL8373_L2_TBL_FLUSH_MODE_FLUSH_TYPE_MASK : 0);
	if (!ret)
		ret = rtl837x_reg_write(priv, RTL8373_L2_TBL_FLUSH_CMD_ADDR,
					RTL8373_L2_TBL_FLUSH_CMD_FLUSH_ACT_MASK | ports);
	if (!all) {
		if (ret)
			return ret;
		ret = rtl8372n_wait_flush(priv);
		if (ret)
			return ret;
		/* A previous failed restore may have left ageing disabled. */
		return rtl8372n_write_checked(priv, RTL8373_L2_CTRL_ADDR,
					      RTL8373_L2_CTRL_LINKDOWN_AGEOUT_MASK, 0);
	}

restore:
	err = rtl8372n_flush_restore(priv);
	if (err)
		err = rtl8372n_flush_restore(priv);
	return ret ?: err;
}

/* The L2 indirect interface takes three 32-bit words. Bits 0..47
 * hold the MAC, 48..59 the VID or FID and 62..65 the port number.
 */
#define RTL8372N_LUT_VID	GENMASK(27, 16)
#define RTL8372N_LUT_L3		BIT(28)
#define RTL8372N_LUT_IVL	BIT(29)
#define RTL8372N_LUT_PORT_LO	GENMASK(31, 30)
#define RTL8372N_LUT_PORT_HI	GENMASK(1, 0)
#define RTL8372N_LUT_AGE	GENMASK(4, 2)
#define RTL8372N_LUT_AUTH	BIT(5)
#define RTL8372N_LUT_STATIC	BIT(16)
#define RTL8372N_LUT_NEXT_L2UCSPA	7

static int rtl8372n_lut_start(struct rtl837x_priv *priv, u32 ctrl)
{
	int ret;

	ret = rtl837x_ita_wait(priv);
	if (ret)
		return ret;

	return regmap_update_bits(priv->map, RTL8373_ITA_L2_CTRL_ADDR,
				  RTL8373_ITA_L2_CTRL_PORT_NUM_MASK |
				  RTL8373_ITA_L2_CTRL_READ_MTHD_MASK |
				  RTL8373_ITA_L2_CTRL_ENTRY_CLR_MASK, ctrl);
}

static int rtl8372n_lut_execute(struct rtl837x_priv *priv, u32 cmd, u32 *status)
{
	int ret;

	cmd |= FIELD_PREP(RTL8373_ITA_CTRL0_TLB_TYPE_MASK, TB_TARGET_L2) |
	       RTL8373_ITA_CTRL0_TLB_EXECUTE_MASK;
	ret = rtl837x_reg_write(priv, RTL8373_ITA_CTRL0_ADDR, cmd);
	if (ret)
		return ret;

	ret = rtl837x_ita_wait(priv);
	if (ret)
		return ret;

	return rtl837x_reg_read(priv, RTL8373_ITA_L2_CTRL_ADDR, status);
}

static int rtl8372n_lut_access(struct rtl837x_priv *priv, const u32 entry[3],
			       bool write)
{
	u32 cmd, status;
	int i, ret;

	/* Read method zero selects lookup by MAC and VLAN domain. */
	ret = rtl8372n_lut_start(priv, 0);
	if (ret)
		return ret;

	for (i = 0; i < 3; i++) {
		ret = rtl837x_reg_write(priv, RTL8373_ITA_WRITE_DATA0_ADDR(i), entry[i]);
		if (ret)
			return ret;
	}

	cmd = FIELD_PREP(RTL8373_ITA_CTRL0_TLB_ACT_MASK, write ? TB_OP_WRITE : TB_OP_READ);
	ret = rtl8372n_lut_execute(priv, cmd, &status);
	if (ret)
		return ret;
	if (!(status & RTL8373_ITA_L2_CTRL_ACT_STS_MASK))
		return write ? -ENOSPC : -ENOENT;

	return 0;
}

static int rtl8372n_fdb_update(struct dsa_switch *ds, int port,
			       const unsigned char *addr, u16 vid, bool add)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	u32 entry[3] = { get_unaligned_be32(addr + 2), get_unaligned_be16(addr), 0 };
	u32 low, mid, high;
	int ret;

	if (vid > RTL8372N_VLAN_MAX || !is_valid_ether_addr(addr))
		return -EINVAL;

	/* A filtering toggle does not replay static addresses. Keep both
	 * FID 0 and IVL keys installed, including host addresses on the CPU.
	 * Directed CPU traffic always looks up the separate, empty FID 15.
	 */
	if (vid)
		entry[1] |= RTL8372N_LUT_IVL | FIELD_PREP(RTL8372N_LUT_VID, vid);

	guard(mutex)(&chip->table_lock);
	ret = rtl8372n_wait_flush(priv);
	if (ret)
		return ret;

	if (add) {
		entry[1] |= FIELD_PREP(RTL8372N_LUT_PORT_LO, port & 3);
		entry[2] = FIELD_PREP(RTL8372N_LUT_PORT_HI, port >> 2) |
			   FIELD_PREP(RTL8372N_LUT_AGE, 6) | RTL8372N_LUT_STATIC;
	} else {
		/* DSA may retire the old owner after a MAC move. Never erase
		 * an autonomously learned replacement or a different port.
		 */
		ret = rtl8372n_lut_access(priv, entry, false);
		if (ret)
			return ret == -ENOENT ? 0 : ret;
		ret = rtl837x_reg_read(priv, RTL8373_ITA_READ_DATA0_ADDR(0), &low);
		if (ret)
			return ret;
		ret = rtl837x_reg_read(priv, RTL8373_ITA_READ_DATA0_ADDR(1), &mid);
		if (ret)
			return ret;
		ret = rtl837x_reg_read(priv, RTL8373_ITA_READ_DATA0_ADDR(2), &high);
		if (ret)
			return ret;
		if (low != entry[0] || (mid & ~RTL8372N_LUT_PORT_LO) != entry[1])
			return -EIO;
		if (!(high & RTL8372N_LUT_STATIC) ||
		    FIELD_GET(RTL8372N_LUT_PORT_LO, mid) != (port & 3) ||
		    FIELD_GET(RTL8372N_LUT_PORT_HI, high) != (port >> 2))
			return 0;
		/* Writing the key with zero age and static bit removes it. */
	}

	return rtl8372n_lut_access(priv, entry, true);
}

static int rtl8372n_port_fdb_add(struct dsa_switch *ds, int port,
				 const unsigned char *addr, u16 vid, struct dsa_db db)
{
	return rtl8372n_fdb_update(ds, port, addr, vid, true);
}

static int rtl8372n_port_fdb_del(struct dsa_switch *ds, int port,
				 const unsigned char *addr, u16 vid, struct dsa_db db)
{
	return rtl8372n_fdb_update(ds, port, addr, vid, false);
}

/* NEXT_L2UCSPA searches inclusively. Serialize a single transaction with
 * VLAN, flush and FDB work, then release the indirect window before cb().
 */
static int rtl8372n_lut_next(struct rtl837x_priv *priv, int port, u16 *cursor,
			     u32 entry[3])
{
	struct rtl8372n *chip = priv->chip_data;
	u32 ctrl, cmd, status, index;
	int i, ret;

	guard(mutex)(&chip->table_lock);
	ret = rtl8372n_wait_flush(priv);
	if (ret)
		return ret;

	ctrl = FIELD_PREP(RTL8373_ITA_L2_CTRL_READ_MTHD_MASK, RTL8372N_LUT_NEXT_L2UCSPA) |
	       FIELD_PREP(RTL8373_ITA_L2_CTRL_PORT_NUM_MASK, port);
	ret = rtl8372n_lut_start(priv, ctrl);
	if (ret)
		return ret;

	cmd = FIELD_PREP(RTL8373_ITA_CTRL0_TBL_ADDR_MASK, *cursor) |
	      FIELD_PREP(RTL8373_ITA_CTRL0_TLB_ACT_MASK, TB_OP_READ);
	ret = rtl8372n_lut_execute(priv, cmd, &status);
	if (ret)
		return ret;

	index = FIELD_GET(RTL8373_ITA_L2_CTRL_TBL_ADDR_MASK, status);
	if (!(status & RTL8373_ITA_L2_CTRL_ACT_STS_MASK) || index < *cursor)
		return 0;

	for (i = 0; i < 3; i++) {
		ret = rtl837x_reg_read(priv, RTL8373_ITA_READ_DATA0_ADDR(i), &entry[i]);
		if (ret)
			return ret;
	}
	*cursor = index + 1;
	return 1;
}

static int rtl8372n_port_fdb_dump(struct dsa_switch *ds, int port,
				  dsa_fdb_dump_cb_t *cb, void *data)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	bool mxl = priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q;
	u8 addr[ETH_ALEN] __aligned(2);
	u16 cursor = 0, vid;
	u32 entry[3];
	int ret;

	/* RTNL serializes dumps with changes to the active bridge ports. */
	if (chip->mxl_faults & BIT(port))
		return -EIO;
	if (mxl && !(chip->switched & BIT(port)))
		return 0;

	/* CTRL0 takes 13 bits, but L2_CTRL reports only 12 address bits.
	 * DSA resumes a page by counting callbacks from the start again.
	 */
	while (cursor <= FIELD_MAX(RTL8373_ITA_L2_CTRL_TBL_ADDR_MASK)) {
		ret = rtl8372n_lut_next(priv, port, &cursor, entry);
		if (ret < 0) {
			dev_err_ratelimited(ds->dev, "port %d: LUT read at %u failed (%d)\n",
					    port, cursor, ret);
			return ret;
		}
		if (!ret)
			break;

		cond_resched();
		if (entry[1] & RTL8372N_LUT_L3 ||
		    !(entry[2] & (RTL8372N_LUT_AGE | RTL8372N_LUT_AUTH | RTL8372N_LUT_STATIC)) ||
		    FIELD_GET(RTL8372N_LUT_PORT_LO, entry[1]) != (port & 3) ||
		    FIELD_GET(RTL8372N_LUT_PORT_HI, entry[2]) != (port >> 2))
			continue;

		/* Expose only the current lookup domain. Service VLANs and
		 * stale IVL entries from previous memberships have no Linux VID.
		 */
		vid = FIELD_GET(RTL8372N_LUT_VID, entry[1]);
		if (entry[1] & RTL8372N_LUT_IVL) {
			if (!vid || vid == RTL8372N_VLAN_MAX ||
			    (mxl && (!chip->mxl_filtering ||
				     !(chip->vlan[vid].member & BIT(port)))))
				continue;
		} else if (vid || (mxl && chip->mxl_filtering)) {
			continue;
		}

		put_unaligned_be16(entry[1], addr);
		put_unaligned_be32(entry[0], addr + 2);
		if (!is_valid_ether_addr(addr))
			continue;

		ret = cb(addr, vid, entry[2] & RTL8372N_LUT_STATIC, data);
		if (ret)
			return ret;
	}

	return 0;
}

static int rtl8372n_port_pre_bridge_flags(struct dsa_switch *ds, int port,
					  struct switchdev_brport_flags flags,
					  struct netlink_ext_ack *extack)
{
	struct rtl837x_priv *priv = ds->priv;

	/* A directed CPU frame is a lookup miss in the CPU FID. Removing
	 * its egress from a global flood mask would also drop that frame.
	 */
	if (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q &&
	    (flags.mask & ~flags.val & (BR_FLOOD | BR_BCAST_FLOOD | BR_MCAST_FLOOD))) {
		NL_SET_ERR_MSG_MOD(extack, "Directed S-VLAN delivery requires flooding");
		return -EINVAL;
	}

	if (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q)
		flags.mask &= ~BR_MCAST_FLOOD;
	if (flags.mask & ~RTL8372N_BR_FLAGS)
		return -EINVAL;

	return 0;
}

static int rtl8372n_port_bridge_flags(struct dsa_switch *ds, int port,
				      struct switchdev_brport_flags flags,
				      struct netlink_ext_ack *extack)
{
	static const struct {
		u32 flag;
		u32 reg;
	} flood[] = {
		{ BR_FLOOD, RTL8373_L2_UNKN_UC_FLD_PMSK_ADDR },
		{ BR_BCAST_FLOOD, RTL8373_L2_BC_FLD_PMSK_ADDR },
	};
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	bool changed[ARRAY_SIZE(flood)] = {};
	int i, ret;

	/* DSA also replays unsupported flags individually at join and leave. */
	if (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q) {
		if (flags.mask == BR_PORT_LOCKED && !flags.val)
			return 0;
		ret = rtl8372n_port_pre_bridge_flags(ds, port, flags, extack);
		if (ret)
			return ret;
		if (!(chip->switched & BIT(port)))
			return 0;
	} else if (flags.mask & ~RTL8372N_BR_FLAGS) {
		return -EOPNOTSUPP;
	}

	for (i = 0; i < ARRAY_SIZE(flood); i++) {
		if (!(flags.mask & flood[i].flag))
			continue;

		ret = regmap_update_bits_check(priv->map, flood[i].reg, BIT(port),
					       flags.val & flood[i].flag ? BIT(port) : 0,
					       &changed[i]);
		if (ret)
			goto rollback;
	}

	/* Only bridge user ports reach this callback. The CPU limit stays zero. */
	if (flags.mask & BR_LEARNING) {
		u32 reg = RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(port);
		u32 mask = RTL8373_L2_LRN_PORT_CONSTRT_CTRL_CONSTRT_NUM_MASK;
		u32 limit = flags.val & BR_LEARNING ? RTL8372N_LUT_ENTRIES : 0;

		ret = rtl8372n_write_checked(priv, reg, mask, limit);
		if (ret)
			ret = rtl8372n_write_checked(priv, reg, mask, limit);
		if (ret)
			goto rollback;
	}
	return 0;

rollback:
	while (--i >= 0) {
		if (changed[i] &&
		    regmap_update_bits(priv->map, flood[i].reg, BIT(port),
				       flags.val & flood[i].flag ? 0 : BIT(port)))
			dev_err(ds->dev, "port %d: cannot restore flood mask\n", port);
	}
	return ret;
}

static int rtl8372n_set_egress_mode(struct rtl837x_priv *priv, int port, bool filtering)
{
	/* VLAN-aware user ports must honor the VLAN table's untag mask.
	 * Leave the conduit and VLAN-unaware ports transparent.
	 */
	return rtl837x_reg_bits_write(priv, RTL8373_VLAN_PORT_EGR_TAG_ADDR(port),
				      RTL8373_VLAN_PORT_EGR_TAG_MODE_MASK(port),
				      filtering ? RTL8372N_EGRESS_ORIGINAL :
						  RTL8372N_EGRESS_KEEP_FORMAT);
}

/* Change only the ingress policy. TX service VLANs and the CPU isolation
 * mask stay fixed even while the switch joins or leaves a Linux bridge.
 * Block departing users in both directions before changing learning.
 */
static int rtl8372n_mxl_program(struct dsa_switch *ds, u16 old, u16 next)
{
	struct rtl837x_priv *priv = ds->priv;
	u16 cpu = dsa_cpu_ports(ds);
	struct dsa_port *dp;
	int ret;

	if (old & ~next) {
		dsa_switch_for_each_user_port(dp, ds) {
			u16 bit = BIT(dp->index);
			u16 peers = (next & bit) ? (next & ~bit) : 0;

			if (!(old & bit))
				continue;
			ret = rtl8372n_port_set_isolation(priv, dp->index, cpu | peers);
			if (ret)
				return ret;
		}
	}

	dsa_switch_for_each_user_port(dp, ds) {
		int port = dp->index;
		bool enable = next & BIT(port);
		u16 vid = dsa_tag_8021q_standalone_vid(dp);

		if (!((old ^ next) & BIT(port)))
			continue;
		if (!enable) {
			ret = rtl837x_reg_write(priv, RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(port), 0);
			if (ret)
				return ret;
		}
		ret = rtl8372n_set_fid(priv, port, enable ? 0 : RTL8372N_CPU_FID);
		if (ret)
			return ret;
		if (enable)
			vid += RTL8372N_RX_PORT_OFFSET;
		ret = rtl837x_reg_bits_write(priv, RTL8373_VS_PORT_DFLT_SVID_ADDR(port),
					     RTL8373_VS_PORT_DFLT_SVID_PORT_DFLT_SVID_MASK(port),
					     vid);
		if (ret)
			return ret;
		if (enable && dp->learning) {
			ret = rtl837x_reg_write(priv, RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(port),
						 RTL8372N_LUT_ENTRIES);
			if (ret)
				return ret;
		}
	}

	if (old & ~next) {
		ret = rtl8372n_flush_ports(priv, old & ~next, false);
		if (ret)
			return ret;
	}

	if (next & ~old) {
		dsa_switch_for_each_user_port(dp, ds) {
			u16 bit = BIT(dp->index);

			if (!(next & bit))
				continue;
			ret = rtl8372n_port_set_isolation(priv, dp->index, cpu | (next & ~bit));
			if (ret)
				return ret;
		}
	}
	return 0;
}

static int rtl8372n_set_stp_state(struct dsa_switch *ds, int port, u8 state);

/* The 4K table is shared by C-VLANs and service VLANs. Never use a
 * service row as a customer row, even if its current members agree.
 * C-VLAN filtering is global. Only a standalone user that is down can
 * do without its transparent path. Its two SVIDs are still reserved.
 * Return the bridge port mask, or zero to keep forwarding in software.
 */
static u16 rtl8372n_mxl_vlan_ready(struct dsa_switch *ds)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	struct dsa_port *dp;
	u16 bridged = 0, proto, vid;
	int rules = 0;

	/* A failed user setup can leave service rows on an unused port. */
	if (dsa_user_ports(ds) != chip->tagged_ports)
		return 0;
	dsa_switch_for_each_user_port(dp, ds) {
		vid = dsa_tag_8021q_standalone_vid(dp);
		if (!dp->user || !netdev_uses_dsa(dsa_port_to_conduit(dp)) ||
		    vlan_uses_dev(dp->user) || chip->vlan[vid].member ||
		    chip->vlan[vid + RTL8372N_RX_PORT_OFFSET].member)
			return 0;
		if (!dp->bridge) {
			if (netif_running(dp->user))
				return 0;
			continue;
		}
		if (br_vlan_get_proto(dsa_port_bridge_dev_get(dp), &proto) ||
		    proto != ETH_P_8021Q)
			return 0;
		bridged |= BIT(dp->index);
	}

	for (vid = 1; vid < RTL8372N_VLAN_MAX; vid++) {
		if (chip->vlan[vid].blocked || (chip->vlan[vid].member & ~bridged))
			return 0;
		rules += hweight16(chip->vlan[vid].member);
		if (rules > RTL837x_C2SIDXMAX + 1)
			return 0;
	}
	return rules ? bridged : 0;
}

static int rtl8372n_mxl_port_vlan(struct rtl837x_priv *priv, int port, bool enable)
{
	struct rtl8372n *chip = priv->chip_data;
	u16 pvid = enable ? chip->pvid[port] : 0;
	int ret;

	ret = rtl8372n_write_checked(priv, RTL8373_VLAN_PORT_PB_VLAN_ADDR(port),
				  RTL8373_VLAN_PORT_PB_VLAN_PVID_MASK(port), pvid);
	if (ret)
		return ret;
	ret = rtl8372n_write_checked(priv, RTL8373_VLAN_PORT_AFT_ADDR(port),
				  RTL8373_VLAN_PORT_AFT_CTAG_ACCEPT_TYPE_MASK(port),
				  enable && !pvid);
	if (ret)
		return ret;
	ret = rtl8372n_write_checked(priv, RTL8373_VLAN_PORT_IGR_FLTR_ADDR(port),
				  RTL8373_VLAN_PORT_IGR_FLTR_IGR_FLTR_ACT_MASK(port), enable);
	if (ret)
		return ret;
	ret = rtl8372n_write_checked(priv, RTL8373_PORT_BASED_FID_EN_ADDR, BIT(port), !enable);
	if (ret)
		return ret;

	/* Linux has already applied the egress policy to directed CPU TX. */
	ret = rtl8372n_write_checked(priv, RTL8373_VLAN_PORT_EGR_KEEP_ADDR(port),
				  RTL8373_VLAN_PORT_EGR_KEEP_PMSK_MASK(port),
				  enable ? dsa_cpu_ports(priv->ds) : 0);
	if (ret)
		return ret;
	return rtl8372n_write_checked(priv, RTL8373_VLAN_PORT_EGR_TAG_ADDR(port),
				   RTL8373_VLAN_PORT_EGR_TAG_MODE_MASK(port),
				   enable ? RTL8372N_EGRESS_ORIGINAL : RTL8372N_EGRESS_KEEP_FORMAT);
}

/* Close all rows before modifying a PVID, VLAN member or tag action.
 * A stale C2S match would mark an unswitched frame as already forwarded.
 * Keep the count until the corresponding match is confirmed inactive.
 */
static int rtl8372n_mxl_vlan_stop(struct dsa_switch *ds)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	struct dsa_port *dp;
	int port, ret;
	u16 vid;

	if (!chip->mxl_filtering)
		return 0;
	dsa_switch_for_each_user_port(dp, ds) {
		port = dp->index;
		ret = rtl8372n_write_checked(priv, RTL8373_PORT_ISO_PORT_PMSK_ADDR(port),
					  RTL8373_PORT_ISO_PORT_PMSK_PMSK_MASK, dsa_cpu_ports(ds));
		if (ret)
			return ret;
		ret = rtl837x_reg_write(priv, RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(port), 0);
		if (ret)
			return ret;
	}
	while (chip->c2s_count) {
		u32 reg = RTL8373_VLAN_C2S_ENTRY_ADDR(chip->c2s_count - 1);

		ret = rtl8372n_write_checked(priv, reg + 4, RTL8372N_C2S_MATCH, 0);
		if (ret)
			return ret;
		chip->c2s_count--;
	}
	ret = rtl8372n_write_checked(priv, RTL8373_VLAN_CTRL_ADDR, GENMASK(2, 0),
				  chip->vlan_ctrl);
	if (ret)
		return ret;
	dsa_switch_for_each_user_port(dp, ds) {
		ret = rtl8372n_mxl_port_vlan(priv, dp->index, false);
		if (ret)
			return ret;
	}
	dsa_switch_for_each_cpu_port(dp, ds) {
		port = dp->index;
		ret = rtl8372n_write_checked(priv, RTL8373_VLAN_PORT_PB_VLAN_ADDR(port),
					  RTL8373_VLAN_PORT_PB_VLAN_PVID_MASK(port), 0);
		if (ret)
			return ret;
	}
	for (vid = 1; vid < RTL8372N_VLAN_MAX; vid++) {
		struct rtl837x_vlan_4k row = { .vid = vid };

		if (!chip->vlan[vid].member)
			continue;
		ret = priv->ops->set_vlan_4k(priv, &row);
		if (ret)
			return ret;
	}
	ret = rtl8372n_flush_ports(priv, chip->tagged_ports, false);
	if (ret)
		return ret;
	chip->mxl_filtering = false;
	chip->switched = 0;
	return 0;
}

static bool rtl8372n_mxl_cpu_only(struct dsa_port *dp)
{
	struct rtl837x_priv *priv = dp->ds->priv;
	int port = dp->index;
	u32 val;

	if (rtl837x_reg_bits_read(priv, RTL8373_PORT_ISO_PORT_PMSK_ADDR(port),
				   RTL8373_PORT_ISO_PORT_PMSK_PMSK_MASK, &val) ||
	    val != dsa_cpu_ports(dp->ds))
		return false;
	if (rtl837x_reg_bits_read(priv, RTL8373_VS_PORT_DFLT_SVID_ADDR(port),
				   RTL8373_VS_PORT_DFLT_SVID_PORT_DFLT_SVID_MASK(port), &val) ||
	    val != dsa_tag_8021q_standalone_vid(dp))
		return false;
	if (rtl837x_reg_bits_read(priv, RTL8373_PORT_BASED_FID_EN_ADDR, BIT(port), &val) || !val ||
	    rtl837x_reg_bits_read(priv, RTL8373_PORT_BASED_FID_ADDR(port),
				   RTL8373_PORT_BASED_FID_FID_MASK(port), &val) ||
	    val != RTL8372N_CPU_FID)
		return false;

	return !rtl837x_reg_bits_read(priv, RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(port),
				       RTL8373_L2_LRN_PORT_CONSTRT_CTRL_CONSTRT_NUM_MASK, &val) &&
	       !val;
}

/* Start with the two-member standalone SVIDs and closed isolation rows.
 * Only a match on both the ingress port and a configured customer VID
 * can select switched RX. This also protects the service rows themselves
 * from customer frames carrying one of their VIDs.
 */
static int rtl8372n_mxl_vlan_start(struct dsa_switch *ds)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	u16 cpu = dsa_cpu_ports(ds), cpu_pvid = 0;
	struct dsa_port *dp;
	int port, ret;
	u16 bridged, vid;

	if (chip->mxl_failed)
		return 0;
	bridged = rtl8372n_mxl_vlan_ready(ds);
	/* A down port can join an already filtered bridge before VLAN replay. */
	if (chip->mxl_filtering) {
		if (chip->switched == bridged)
			return 0;
		ret = rtl8372n_mxl_vlan_stop(ds);
		if (ret)
			return ret;
	}
	if (!bridged)
		return 0;
	dsa_switch_for_each_user_port(dp, ds) {
		if (!rtl8372n_mxl_cpu_only(dp))
			return -EIO;
		if (!cpu_pvid && (bridged & BIT(dp->index)))
			cpu_pvid = dsa_tag_8021q_standalone_vid(dp) + RTL8372N_RX_PORT_OFFSET;
	}
	ret = rtl837x_reg_bits_read(priv, RTL8373_VLAN_CTRL_ADDR, GENMASK(2, 0),
				     &chip->vlan_ctrl);
	if (ret)
		return ret;
	chip->mxl_filtering = true;
	for (vid = 1; vid < RTL8372N_VLAN_MAX; vid++) {
		const struct rtl8372n_vlan *v = &chip->vlan[vid];
		struct rtl837x_vlan_4k row = {
			.vid = vid, .member = v->member | cpu, .untag = v->untag,
		}, check;

		if (!v->member)
			continue;
		ret = priv->ops->set_vlan_4k(priv, &row);
		if (ret)
			return ret;
		ret = priv->ops->get_vlan_4k(priv, vid, &check);
		if (ret)
			return ret;
		if (check.member != row.member || check.untag != row.untag)
			return -EIO;
		dsa_switch_for_each_user_port(dp, ds) {
			u32 reg;

			if (!(v->member & BIT(dp->index)))
				continue;
			reg = RTL8373_VLAN_C2S_ENTRY_ADDR(chip->c2s_count++);
			ret = rtl8372n_write_checked(priv, reg, RTL8373_VLAN_C2S_ENTRY_SVID_ASSIGN_MASK,
						  dsa_tag_8021q_standalone_vid(dp) +
						  RTL8372N_RX_PORT_OFFSET);
			if (ret)
				return ret;
			ret = rtl8372n_write_checked(priv, reg + 4, RTL8372N_C2S_MATCH,
						  FIELD_PREP(RTL8372N_C2S_VID, vid) | BIT(dp->index));
			if (ret)
				return ret;
		}
	}

	/* An untagged CPU TX needs a C-VLAN containing every user. Each RX
	 * service row already has that mask. The outer TX SVID still selects
	 * exactly one user, and the CPU lookup stays in non-learning FID 15.
	 */
	dsa_switch_for_each_cpu_port(dp, ds) {
		port = dp->index;
		ret = rtl8372n_write_checked(priv, RTL8373_VLAN_PORT_PB_VLAN_ADDR(port),
					  RTL8373_VLAN_PORT_PB_VLAN_PVID_MASK(port), cpu_pvid);
		if (ret)
			return ret;
	}
	dsa_switch_for_each_user_port(dp, ds) {
		if (!(bridged & BIT(dp->index)))
			continue;
		ret = rtl8372n_mxl_port_vlan(priv, dp->index, true);
		if (ret)
			return ret;
	}
	/* Classify priority tags by PVID and reject VID 4095 via an empty row. */
	ret = rtl8372n_write_checked(priv, RTL8373_VLAN_CTRL_ADDR, GENMASK(2, 0),
				  RTL8373_VLAN_CTRL_CVLAN_FILTER_MASK |
				  RTL8373_VLAN_CTRL_VID4095_TYPE_MASK);
	if (ret)
		return ret;
	dsa_switch_for_each_user_port(dp, ds) {
		port = dp->index;
		if (!(bridged & BIT(port)))
			continue;
		if (dp->learning) {
			ret = rtl837x_reg_write(priv, RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(port),
						 RTL8372N_LUT_ENTRIES);
			if (ret)
				return ret;
		}
		ret = rtl8372n_write_checked(priv, RTL8373_PORT_ISO_PORT_PMSK_ADDR(port),
					  RTL8373_PORT_ISO_PORT_PMSK_PMSK_MASK,
					  cpu | (bridged & ~BIT(port)));
		if (ret)
			return ret;
	}
	chip->switched = bridged;
	return 0;
}

/* If rollback itself fails, close all isolation rows AND select the
 * two-port SVIDs. Attempt both even when one register is inaccessible.
 * Do not reopen the matrix with unknown hardware state.
 */
static void rtl8372n_mxl_fallback(struct dsa_switch *ds)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	struct net_device *conduit = NULL;
	u16 old_faults = chip->mxl_faults;
	struct dsa_port *dp;
	u16 failed = 0;

	chip->mxl_failed = true;
	if (rtl8372n_mxl_vlan_stop(ds) && rtl8372n_mxl_vlan_stop(ds))
		chip->mxl_faults |= chip->tagged_ports;
	dsa_switch_for_each_user_port(dp, ds) {
		int port = dp->index;

		if (rtl8372n_port_set_isolation(priv, port, dsa_cpu_ports(ds)))
			failed |= BIT(port);
		if (rtl837x_reg_bits_write(priv, RTL8373_VS_PORT_DFLT_SVID_ADDR(port),
					   RTL8373_VS_PORT_DFLT_SVID_PORT_DFLT_SVID_MASK(port),
					   dsa_tag_8021q_standalone_vid(dp)))
			failed |= BIT(port);
		if (rtl837x_reg_write(priv, RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(port), 0))
			failed |= BIT(port);
		if (rtl8372n_set_fid(priv, port, RTL8372N_CPU_FID))
			failed |= BIT(port);
	}
	if (rtl8372n_flush_ports(priv, chip->tagged_ports, true))
		chip->mxl_faults |= chip->tagged_ports;

	/* A reported MDIO error can follow a completed write. Conversely,
	 * a stale SVID can still mark a CPU-only RX as already forwarded.
	 * Verify the effective state before relying on Linux forwarding.
	 */
	dsa_switch_for_each_user_port(dp, ds) {
		if (!rtl8372n_mxl_cpu_only(dp))
			chip->mxl_faults |= BIT(dp->index);
		if (!(chip->mxl_faults & BIT(dp->index)))
			continue;
		if (rtl8372n_set_stp_state(ds, dp->index, BR_STATE_DISABLED))
			dev_err(ds->dev, "port %d: unable to confirm hardware isolation\n", dp->index);
		if (dp->user) {
			netif_device_detach(dp->user);
			netif_carrier_off(dp->user);
			if (!(old_faults & BIT(dp->index)))
				conduit = dsa_port_to_conduit(dp);
		}
	}
	chip->switched = 0;

	/* Linkwatch defers detached users indefinitely. A switchdev error
	 * also stops later offload notifiers. Queue one change on the shared
	 * conduit so they see the final bridge state after RTNL rollback.
	 */
	if (conduit && netdev_uses_dsa(conduit))
		linkwatch_fire_event(conduit);

	dev_err(ds->dev, "S-VLAN switching disabled after MDIO failure, write errors %#x, detached %#x\n",
		failed, chip->mxl_faults);
}

static void rtl8372n_port_fast_age(struct dsa_switch *ds, int port)
{
	struct rtl837x_priv *priv = ds->priv;
	int ret = rtl8372n_flush_ports(priv, BIT(port), false);

	if (ret)
		ret = rtl8372n_flush_ports(priv, BIT(port), false);
	if (ret && priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q)
		rtl8372n_mxl_fallback(ds);
	if (ret)
		dev_err(ds->dev, "port %d: dynamic FDB flush failed (%d)\n", port, ret);
}

static int rtl8372n_mxl_switch(struct dsa_switch *ds, u16 next)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	int ret;

	if (chip->mxl_failed)
		return next & chip->mxl_faults ? -EIO : 0;
	ret = rtl8372n_mxl_program(ds, chip->switched, next);
	if (ret) {
		if (rtl8372n_mxl_program(ds, next, chip->switched))
			rtl8372n_mxl_fallback(ds);
		return ret;
	}
	chip->switched = next;
	return 0;
}

/* A failed VLAN delete is still committed by the bridge. Never restore
 * a removed member. Retry teardown, then require verified CPU isolation
 * on every port before relying on the bridge to enforce the new policy.
 */
static int rtl8372n_mxl_vlan_quiesce(struct dsa_switch *ds)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	int ret;

	ret = rtl8372n_mxl_vlan_stop(ds);
	if (ret && rtl8372n_mxl_vlan_stop(ds)) {
		rtl8372n_mxl_fallback(ds);
		if (chip->mxl_faults)
			return ret;
	}
	return 0;
}

static int rtl8372n_mxl_vlan_enable(struct dsa_switch *ds)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	int ret;

	ret = rtl8372n_mxl_vlan_start(ds);
	if (ret && !rtl8372n_mxl_vlan_stop(ds))
		ret = rtl8372n_mxl_vlan_start(ds);
	if (ret) {
		rtl8372n_mxl_fallback(ds);
		if (chip->mxl_faults)
			return ret;
	}
	return 0;
}

/* Neither a TPID change nor a per-VLAN state change is delivered by
 * DSA's port_vlan_filtering callback. Withdraw the matrix synchronously
 * before the bridge commits either change. Recheck the committed TPID
 * on the next bridge VLAN or filtering event.
 */
static int rtl8372n_mxl_vlan_event(struct notifier_block *nb, unsigned long event, void *ptr)
{
	struct rtl8372n *chip = container_of(nb, struct rtl8372n, vlan_nb);
	struct switchdev_notifier_port_attr_info *info = ptr;
	const struct switchdev_attr *attr;
	struct dsa_port *dp;
	int ret;

	if (event != SWITCHDEV_PORT_ATTR_SET)
		return NOTIFY_DONE;
	attr = info->attr;
	if (attr->id != SWITCHDEV_ATTR_ID_BRIDGE_VLAN_PROTOCOL &&
	    attr->id != SWITCHDEV_ATTR_ID_PORT_VLAN_STATE)
		return NOTIFY_DONE;
	if (attr->id == SWITCHDEV_ATTR_ID_PORT_VLAN_STATE &&
	    (!attr->u.vlan_state.vid || attr->u.vlan_state.vid >= RTL8372N_VLAN_MAX))
		return NOTIFY_DONE;

	dsa_switch_for_each_user_port(dp, chip->ds) {
		if (attr->id == SWITCHDEV_ATTR_ID_BRIDGE_VLAN_PROTOCOL) {
			if (!dsa_port_offloads_bridge_dev(dp, attr->orig_dev))
				continue;
			ret = rtl8372n_mxl_vlan_quiesce(chip->ds);
		} else {
			struct rtl8372n_vlan *v = &chip->vlan[attr->u.vlan_state.vid];

			if (dp->user != attr->orig_dev || !(v->member & BIT(dp->index)))
				continue;
			if (attr->u.vlan_state.state != BR_STATE_FORWARDING) {
				ret = rtl8372n_mxl_vlan_quiesce(chip->ds);
				v->blocked |= BIT(dp->index);
			} else {
				v->blocked &= ~BIT(dp->index);
				ret = chip->ds->vlan_filtering ?
					rtl8372n_mxl_vlan_enable(chip->ds) : 0;
			}
		}
		info->handled = true;
		return notifier_from_errno(ret);
	}
	return NOTIFY_DONE;
}

/* A rejected VLAN link has no matching unlink notification. After the
 * RTNL writer finishes, vlan_uses_dev() reflects only committed uppers.
 */
static void rtl8372n_mxl_upper_recheck(struct work_struct *work)
{
	struct rtl837x_priv *priv = container_of(work, struct rtl837x_priv, upper_recheck);
	struct rtl8372n *chip = priv->chip_data;

	guard(rtnl)();
	if (priv->ds->vlan_filtering && !chip->mxl_filtering)
		rtl8372n_mxl_vlan_enable(priv->ds);
}

static int rtl8372n_connect_tag_protocol(struct dsa_switch *ds, enum dsa_tag_protocol proto)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	int ret;

	/* Registration takes RTNL. DSA has dropped it after the initial
	 * change_tag_protocol callback. Live tag changes are unsupported.
	 */
	if (ds->setup || proto != DSA_TAG_PROTO_MXL862_8021Q)
		return 0;
	INIT_WORK(&priv->upper_recheck, rtl8372n_mxl_upper_recheck);
	chip->ds = ds;
	chip->vlan_nb.notifier_call = rtl8372n_mxl_vlan_event;
	chip->vlan_nb.priority = INT_MIN;
	ret = register_switchdev_blocking_notifier(&chip->vlan_nb);
	if (ret)
		chip->ds = NULL;
	return ret;
}

static int rtl8372n_vlan_filtering(struct dsa_switch *ds, int port,
				   bool filtering, struct netlink_ext_ack *extack)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	bool old = dsa_port_is_vlan_filtering(dsa_to_port(ds, port));
	int ret;

	if (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q) {
		struct dsa_port *dp;
		u16 users = 0;

		/* DSA notifies once for the whole switch. Pass through closed
		 * isolation rows before changing lookup and admission policy.
		 */
		ret = rtl8372n_mxl_vlan_quiesce(ds);
		if (ret)
			return ret;
		dsa_switch_for_each_user_port(dp, ds)
			if (dp->bridge)
				users |= BIT(dp->index);
		ret = rtl8372n_mxl_switch(ds, filtering ? 0 : users);
		if (ret && filtering) {
			/* A later switch can fail after this one opened its
			 * unfiltered matrix. During rollback the bridge still
			 * reports the proposed value and cannot retry our error.
			 */
			dp = dsa_to_port(ds, port);
			if (dp->bridge && !br_vlan_enabled(dsa_port_bridge_dev_get(dp))) {
				rtl8372n_mxl_fallback(ds);
				if (!chip->mxl_faults)
					return 0;
			}
		}
		if (ret || !filtering)
			return ret;
		return rtl8372n_mxl_vlan_enable(ds);
	}

	ret = rtl837x_reg_bits_write(priv, RTL8373_VLAN_PORT_IGR_FLTR_ADDR(port),
				     RTL8373_VLAN_PORT_IGR_FLTR_IGR_FLTR_ACT_MASK(port),
				     filtering);
	if (ret)
		return ret;

	ret = rtl8372n_set_egress_mode(priv, port, filtering);
	if (ret)
		goto restore_ingress;

	ret = rtl837x_reg_bits_write(priv, RTL8373_PORT_BASED_FID_EN_ADDR,
				      BIT(port), !filtering);
	if (ret)
		goto restore_egress;

	ret = rtl8372n_drop_untagged(priv, port, filtering && !chip->pvid[port]);
	if (!ret) {
		if (old != filtering)
			rtl8372n_port_fast_age(ds, port);
		return 0;
	}

	if (rtl837x_reg_bits_write(priv, RTL8373_PORT_BASED_FID_EN_ADDR, BIT(port), !old))
		dev_err(priv->dev, "port %d: cannot restore FID mode\n", port);
restore_egress:
	if (rtl8372n_set_egress_mode(priv, port, old))
		dev_err(priv->dev, "port %d: cannot restore egress mode\n", port);
restore_ingress:
	if (rtl837x_reg_bits_write(priv, RTL8373_VLAN_PORT_IGR_FLTR_ADDR(port),
				    RTL8373_VLAN_PORT_IGR_FLTR_IGR_FLTR_ACT_MASK(port),
				    old))
		dev_err(priv->dev, "port %d: cannot restore ingress filter\n", port);
	return ret;
}

static int rtl8372n_port_vlan_change(struct dsa_switch *ds, int port,
				     const struct switchdev_obj_port_vlan *vlan,
				     bool add)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	struct rtl837x_vlan_4k old, next;
	u16 pvid = chip->pvid[port];
	u16 vid = vlan->vid;
	int ret;

	ret = priv->ops->get_vlan_4k(priv, vid, &old);
	if (ret)
		return ret;

	next = old;
	next.untag &= ~BIT(port);
	if (add) {
		next.member |= BIT(port);
		if (vlan->flags & BRIDGE_VLAN_INFO_UNTAGGED)
			next.untag |= BIT(port);
	} else {
		next.member &= ~BIT(port);
		if (!next.member) {
			next.untag = 0;
			next.fid = 0;
		}
	}

	ret = priv->ops->set_vlan_4k(priv, &next);
	if (ret)
		return ret;

	if (add && (vlan->flags & BRIDGE_VLAN_INFO_PVID))
		pvid = vid;
	else if (pvid == vid)
		pvid = 0;
	if (pvid != chip->pvid[port]) {
		ret = rtl8372n_set_pvid(priv, port, pvid);
		if (ret) {
			if (priv->ops->set_vlan_4k(priv, &old))
				dev_err(priv->dev, "port %d: cannot restore VLAN %u\n", port, vid);
			return ret;
		}
	} else if (add) {
		return 0;
	}

	if (dsa_is_user_port(ds, port))
		rtl8372n_port_fast_age(ds, port);
	return 0;
}

/* S-tag uppers do not always trigger ndo_vlan_rx_add_vid. On unlink
 * vlan_uses_dev() already reflects the remaining devices under RTNL.
 */
static int rtl8372n_port_prechangeupper(struct dsa_switch *ds, int port,
					struct netdev_notifier_changeupper_info *info)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	int ret;

	if (priv->tag_proto != DSA_TAG_PROTO_MXL862_8021Q ||
	    !ds->vlan_filtering || !is_vlan_dev(info->upper_dev))
		return 0;
	if (!info->linking)
		return rtl8372n_mxl_vlan_enable(ds);
	if (!chip->mxl_filtering)
		return 0;

	ret = rtl8372n_mxl_vlan_quiesce(ds);
	if (!ret)
		schedule_work(&priv->upper_recheck);
	return ret;
}

static int rtl8372n_mxl_vlan_change(struct dsa_switch *ds, int port,
				    const struct switchdev_obj_port_vlan *vlan, bool add)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	u16 vid = vlan->vid;
	struct rtl8372n_vlan *v = &chip->vlan[vid];
	int ret;

	/* CPU membership is implicit. VLAN uppers have no bridge object. */
	if (!dsa_is_user_port(ds, port) || !vlan->obj.orig_dev ||
	    !vid || vid == RTL8372N_VLAN_MAX)
		return 0;
	ret = rtl8372n_mxl_vlan_quiesce(ds);
	if (ret)
		return ret;

	if (add)
		v->member |= BIT(port);
	else
		v->member &= ~BIT(port);
	if (!add || !vlan->changed) {
		v->blocked &= ~BIT(port);
		if (add && vlan->non_forwarding)
			v->blocked |= BIT(port);
	}
	if (add && (vlan->flags & BRIDGE_VLAN_INFO_UNTAGGED))
		v->untag |= BIT(port);
	else
		v->untag &= ~BIT(port);
	if (add && (vlan->flags & BRIDGE_VLAN_INFO_PVID))
		chip->pvid[port] = vid;
	else if (chip->pvid[port] == vid) {
		u16 old;

		/* DEL also undoes a failed ADD before the bridge commits
		 * its replacement PVID. Preserve the old access VLAN then.
		 */
		chip->pvid[port] = 0;
		if (!add && !br_vlan_get_pvid(vlan->obj.orig_dev, &old) &&
		    old && (chip->vlan[old].member & BIT(port)))
			chip->pvid[port] = old;
	}
	if (!ds->vlan_filtering)
		return 0;
	return rtl8372n_mxl_vlan_enable(ds);
}

static int rtl8372n_vlan_add(struct dsa_switch *ds, int port,
			     const struct switchdev_obj_port_vlan *vlan,
			     struct netlink_ext_ack *extack)
{
	struct rtl837x_priv *priv = ds->priv;

	if (vlan->vid > RTL8372N_VLAN_MAX) {
		NL_SET_ERR_MSG_MOD(extack, "VLAN ID not valid");
		return -EINVAL;
	}
	if (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q)
		return rtl8372n_mxl_vlan_change(ds, port, vlan, true);

	return rtl8372n_port_vlan_change(ds, port, vlan, true);
}

static int rtl8372n_vlan_del(struct dsa_switch *ds, int port,
			     const struct switchdev_obj_port_vlan *vlan)
{
	struct rtl837x_priv *priv = ds->priv;

	if (vlan->vid > RTL8372N_VLAN_MAX)
		return -EINVAL;
	if (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q)
		return rtl8372n_mxl_vlan_change(ds, port, vlan, false);

	return rtl8372n_port_vlan_change(ds, port, vlan, false);
}

static void
rtl8372n_port_bridge_leave(struct dsa_switch *ds, int port,
			    struct dsa_bridge bridge);

static int
rtl8372n_port_bridge_join(struct dsa_switch *ds, int port,
			   struct dsa_bridge bridge,
			   bool *tx_fwd_offload,
			   struct netlink_ext_ack *extack)
{
	struct rtl837x_priv *priv = ds->priv;
	struct dsa_port *dp;
	unsigned int port_bitmap = 0;
	int ret;

	if (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q) {
		struct rtl8372n *chip = priv->chip_data;

		/* A second bridge cannot share FID 0. Keep its ports CPU-only
		 * even if another DSA tree already allocated a bridge number.
		 */
		dsa_switch_for_each_user_port(dp, ds)
			if (dp->bridge && !dsa_port_offloads_bridge(dp, &bridge))
				return -EOPNOTSUPP;
		if (br_vlan_enabled(bridge.dev))
			return ds->vlan_filtering ? rtl8372n_mxl_vlan_enable(ds) : 0;
		return rtl8372n_mxl_switch(ds, chip->switched | BIT(port));
	}

	/* Loop over all other ports than the current one */
	dsa_switch_for_each_user_port(dp, ds) {
		/* Current port handled last */
		if (dp->index == port)
			continue;
		/* Not on this bridge */
		if (!dsa_port_offloads_bridge(dp, &bridge))
			continue;
		/* Join this port to each other port on the bridge */
		ret = rtl8372n_port_add_isolation(priv, dp->index, BIT(port));
		if (ret)
			goto rollback;

		port_bitmap |= BIT(dp->index);
	}
	dev_dbg(priv->dev, "[%s]: port(%d) isolate(0x%04x)\n", __func__,
						  port, port_bitmap);

	/* Set the bits for the ports we can access */
	if (!port_bitmap)
		return 0;

	ret = rtl8372n_port_add_isolation(priv, port, port_bitmap);
	if (!ret)
		return 0;

rollback:
	rtl8372n_port_bridge_leave(ds, port, bridge);
	return ret;
}

static void
rtl8372n_port_bridge_leave(struct dsa_switch *ds, int port,
			    struct dsa_bridge bridge)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	struct dsa_port *dp;
	unsigned int port_bitmap = 0;
	int ret;
	dev_dbg(priv->dev, "[%s]: %d\n", __func__,
							  port);

	if (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q) {
		u16 next, vid;

		/* Leave cannot be refused. Never roll back to the old peers. */
		rtl8372n_mxl_vlan_quiesce(ds);
		for (vid = 1; vid < RTL8372N_VLAN_MAX; vid++) {
			chip->vlan[vid].member &= ~BIT(port);
			chip->vlan[vid].untag &= ~BIT(port);
			chip->vlan[vid].blocked &= ~BIT(port);
		}
		chip->pvid[port] = 0;
		next = chip->switched & ~BIT(port);
		ret = rtl8372n_mxl_program(ds, chip->switched, next);
		if (ret && rtl8372n_mxl_program(ds, chip->switched, next))
			rtl8372n_mxl_fallback(ds);
		else
			chip->switched = next;
		if (rtl8372n_flush_ports(priv, BIT(port), true) &&
		    rtl8372n_flush_ports(priv, BIT(port), true))
			rtl8372n_mxl_fallback(ds);
		/* On join rollback DSA clears dp->bridge after this callback. */
		if (ds->vlan_filtering && !dsa_to_port(ds, port)->bridge)
			rtl8372n_mxl_vlan_enable(ds);
		return;
	}

	/* Loop over all other ports than this one */
	dsa_switch_for_each_user_port(dp, ds) {
		/* Current port handled last */
		if (dp->index == port)
			continue;
		/* Not on this bridge */
		if (!dsa_port_offloads_bridge(dp, &bridge))
			continue;
		/* Remove this port from any other port on the bridge */
		ret = rtl8372n_port_remove_isolation(priv, dp->index,
					  BIT(port));
		if (ret)
			dev_err(priv->dev, "failed to leave port %d\n", port);

		port_bitmap |= BIT(dp->index);
	}

	/* A failed join also comes here, without DSA resetting bridge flags. */
	if (rtl837x_reg_write(priv, RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(port), 0))
		dev_err(ds->dev, "port %d: cannot stop learning\n", port);
	/* DSA has stopped FDB replay for this port. Do not leave static
	 * entries behind when reusing a port in another bridge.
	 */
	ret = rtl8372n_flush_ports(priv, BIT(port), true);
	if (ret)
		ret = rtl8372n_flush_ports(priv, BIT(port), true);
	if (ret)
		dev_err(ds->dev, "port %d: bridge FDB flush failed (%d)\n", port, ret);

	/* Clear the bits for the ports we can not access, leave ourselves */
	if (port_bitmap && rtl8372n_port_remove_isolation(priv, port, port_bitmap))
		dev_err(priv->dev, "port %d: cannot restore isolation\n", port);
}

static int rtl8372n_port_enable(struct dsa_switch *ds, int port,
			       struct phy_device *phy)
{
	struct rtl837x_priv *priv = ds->priv;
	int ret;

	/* DSA sets standalone ports forwarding after this callback, including
	 * SerDes ports which need no PHY power write.
	 */
	if (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q && dsa_is_user_port(ds, port)) {
		struct rtl8372n *chip = priv->chip_data;

		if (chip->mxl_faults & BIT(port))
			return -EIO;
		if (!dsa_to_port(ds, port)->bridge) {
			ret = rtl8372n_mxl_vlan_quiesce(ds);
			if (ret)
				return ret;
		}
	}
	if (IS_SERDES_PORT(port))
		return 0;

	return priv->ops->phy_write_c45(priv, port, 31, 0xa610, 0x2058);
}

static void rtl8372n_port_disable(struct dsa_switch *ds, int port)
{
	struct rtl837x_priv *priv = ds->priv;

	if (!IS_SERDES_PORT(port) &&
	    priv->ops->phy_write_c45(priv, port, 31, 0xa610, 0x2858)) {
		dev_err(priv->dev, "Cannot power down PHY on port %d\n", port);
		return;
	}

	/* ndo_stop runs after netif_running() clears and DSA blocks ingress. */
	if (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q && ds->vlan_filtering &&
	    dsa_is_user_port(ds, port) && !dsa_to_port(ds, port)->bridge)
		rtl8372n_mxl_vlan_enable(ds);
}

enum RTL8373_MSTP_STATE
{
    MSTP_DISABLE = 0,
    MSTP_BLOCKING,
    MSTP_LEARNING,
    MSTP_FORWARDING,
    MSTP_END
};

#define RTL8373_STP_STATE(port, state) \
	((state) << ((port) * 2))
#define RTL8373_STP_STATE_MASK(port) \
	RTL8373_STP_STATE((port), GENMASK(1, 0))

static int rtl8372n_set_stp_state(struct dsa_switch *ds, int port, u8 state)
{
	struct rtl837x_priv *priv = ds->priv;
	u32 val;
	int first_error = 0;

	dev_dbg(priv->dev, "[%s]: port(%d) stp_status(%d)\n", __func__,
						  port, state);

	switch (state) {
	case BR_STATE_DISABLED:
		val = MSTP_DISABLE;
		break;
	case BR_STATE_BLOCKING:
	case BR_STATE_LISTENING:
		val = MSTP_BLOCKING;
		break;
	case BR_STATE_LEARNING:
		val = MSTP_LEARNING;
		break;
	case BR_STATE_FORWARDING:
		val = MSTP_FORWARDING;
		break;
	default:
		dev_err(priv->dev, "[%s]: unknown bridge state requested\n", __func__);
		return -EINVAL;
	}

	/* Set the same status for the port on all the FIDs */
	for (int i = 0; i <= RTL837x_FIDMAX; i++) {
		int ret = rtl837x_reg_bits_write(priv, RTL8373_MSPT_STATE_ADDR(i),
						 RTL8373_STP_STATE_MASK(port), val);

		if (ret && !first_error)
			first_error = ret;
	}
	return first_error;
}

static void rtl8372n_port_stp_state_set(struct dsa_switch *ds, int port, u8 state)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;
	struct dsa_port *dp = dsa_to_port(ds, port);
	int ret;

	/* DSA requests standalone forwarding on bridge leave even if the
	 * user is down. Keep idle ports blocked until dsa_port_enable_rt().
	 */
	if (chip->mxl_faults & BIT(port) ||
	    (priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q && dsa_is_user_port(ds, port) &&
	     !dp->bridge && dp->user && !netif_running(dp->user)))
		state = BR_STATE_DISABLED;
	ret = rtl8372n_set_stp_state(ds, port, state);

	if (ret && priv->tag_proto == DSA_TAG_PROTO_MXL862_8021Q) {
		ret = rtl8372n_set_stp_state(ds, port, state);
		if (ret)
			rtl8372n_mxl_fallback(ds);
	}
	if (ret)
		dev_err(ds->dev, "Cannot set STP state on port %d (%d)\n", port, ret);
}

static int rtl8372n_setup(struct dsa_switch *ds)
{
    int ret;
    struct rtl837x_priv *priv = ds->priv;
	struct device_node *np = priv->dev->of_node;
	struct rtl8372n *chip_data = priv->chip_data;
	struct dsa_port *cpu_dp = NULL;
	struct dsa_port *dp;
	u32 downports_mask = 0;

	int cpu_dp_cnt = 0;
	dsa_switch_for_each_port(dp, ds) {
		if (dsa_port_is_cpu(dp)) {
			cpu_dp = dp;
			cpu_dp_cnt++;
		}
	}

	// TODO: muilt CPU port support
	if (cpu_dp_cnt > 1)
	{
		dev_err(priv->dev,"We only support one cpu port now\n");
		return -ENODEV;
	}

	if (!cpu_dp) {
		dev_err(priv->dev,"No CPU port found\n");
		return -ENODEV;
	}

	mutex_init(&chip_data->table_lock);

	/* The shared SVL/IVL database has no bridge identifier. DSA keeps
	 * additional bridges in software and their ports CPU-only.
	 */
	ds->max_num_bridges = 1;
	ds->assisted_learning_on_cpu_port = true;

	chip_data->pcs[3].pcs.ops = &rtl8372n_sds_pcs_ops;
#if LINUX_VERSION_CODE < KERNEL_VERSION(6,18,0)
	chip_data->pcs[3].pcs.neg_mode = true;
#endif
	chip_data->pcs[3].priv = priv;
	chip_data->pcs[3].index = 3;

	chip_data->pcs[8].pcs.ops = &rtl8372n_sds_pcs_ops;
	chip_data->pcs[8].pcs.poll = true;
#if LINUX_VERSION_CODE < KERNEL_VERSION(6,18,0)
	chip_data->pcs[8].pcs.neg_mode = true;
#endif
	chip_data->pcs[8].priv = priv;
	chip_data->pcs[8].index = 8;

    dev_info(priv->dev,"Start init RTL8372N Switch\n");

	// set port 3 and port 8 as serdes port
	ret = rtl837x_reg_bits_write(priv, RTL8373_SMI_MAC_TYPE_CTRL_ADDR,
			 RTL8373_SMI_MAC_TYPE_CTRL_MAC_PORT8_TYPE_MASK | RTL8373_SMI_MAC_TYPE_CTRL_MAC_PORT3_TYPE_MASK,
			 0
			);
	if (ret)
		return ret;

	// set port4-7 polling internal resolution reg
	ret = rtl837x_reg_bits_write(priv, RTL8373_SMI_PORT_POLLING_SEL_ADDR,
			 RTL8373_SMI_PORT_POLLING_SEL_SMI_POLLING_SEL4_MASK | RTL8373_SMI_PORT_POLLING_SEL_SMI_POLLING_SEL5_MASK |
			  RTL8373_SMI_PORT_POLLING_SEL_SMI_POLLING_SEL6_MASK | RTL8373_SMI_PORT_POLLING_SEL_SMI_POLLING_SEL7_MASK,
			 0b1111
			);
	if (ret)
		return ret;

	// enable SMI0/1/2 MDC clock output
	ret = rtl837x_reg_bits_write(priv, RTL8373_SMI_CTRL_ADDR,
			 RTL8373_SMI_CTRL_SMI0_MDC_EN_MASK | RTL8373_SMI_CTRL_SMI1_MDC_EN_MASK | RTL8373_SMI_CTRL_SMI2_MDC_EN_MASK,
			 0b111
			);
	if (ret)
		return ret;

	if (of_property_read_bool(np, "sds0-rx-swap"))
	{
		ret = rtl837x_sds_reg_bits_write(priv, 0, 0, 0, 0x200, 1); //#SDS0RX PN swap
		if (ret)
			return ret;
		ret = rtl837x_sds_reg_bits_write(priv, 0, 6, 2, 0x2000, 1);
		if (ret)
			return ret;
	}

	if (of_property_read_bool(np, "sds0-tx-swap"))
	{
		ret = rtl837x_sds_reg_bits_write(priv, 0, 0, 0, 1 << 8, 1); //#SDS0RTX PN swap
		if (ret)
			return ret;
		ret = rtl837x_sds_reg_bits_write(priv, 0, 6, 2, 1 << 14, 1);
		if (ret)
			return ret;
	}

	if (of_property_read_bool(np, "sds1-rx-swap"))
	{
		ret = rtl837x_sds_reg_bits_write(priv, 1, 0, 0, 0x200, 1); //#SDS1RX PN swap
		if (ret)
			return ret;
		ret = rtl837x_sds_reg_bits_write(priv, 1, 6, 2, 0x2000, 1);
		if (ret)
			return ret;
	}

	if (of_property_read_bool(np, "sds1-tx-swap"))
	{
		ret = rtl837x_sds_reg_bits_write(priv, 1, 0, 0, 1 << 8, 1); //#SDS1TX PN swap
		if (ret)
			return ret;
		ret = rtl837x_sds_reg_bits_write(priv, 1, 6, 2, 1 << 14, 1);
		if (ret)
			return ret;
	}

	ret = rtl837x_sds_reset_R(priv, 1);
	if (ret)
		return ret;
	msleep(5);
	ret = rtl837x_sds_reset_R(priv, 0);
	if (ret)
		return ret;
	msleep(5);

	/*
	  What The Fuck Is This??????? 
	  I can't understand this register design.

	  We have two PCB routing

	  RJ45 port pin mapping:
	    white Orange ->  0+
	          Orange ->  0-
	    white Green  ->  1+
	          Blue   ->  2+
	    white Blue   ->  2-
	          Green  ->  1-
	    white Brown  ->  3+
	          Brown  ->  3-
	  Chip side:
	  	A+ A- B+ B- C+ C- D+ D-

	  Case 1: No phy-mdi-reverse and no phy-tx-polarity-swap (normal connection)
	    A+ → 0+   A- → 0-   (Pair A → RJ45 Pair 0)
	    B+ → 1+   B- → 1-   (Pair B → RJ45 Pair 1)
	    C+ → 2+   C- → 2-   (Pair C → RJ45 Pair 2)
	    D+ → 3+   D- → 3-   (Pair D → RJ45 Pair 3)
	  Case 2: With phy-mdi-reverse and phy-tx-polarity-swap
	    A+ → 3+   A- → 3-   (Pair A → RJ45 Pair 3)
	    B+ → 2+   B- → 2-   (Pair B → RJ45 Pair 2)
	    C+ → 1-   C- → 1+   (Pair C → RJ45 Pair 1, with polarity REVERSED)
	    D+ → 0-   D- → 0+   (Pair D → RJ45 Pair 0, with polarity REVERSED)
	*/

    // ##MDI reverse configuration for Demo Tap UP RJ45, RTL8366U/RTL8373N/RTL8372N
	if (of_property_read_bool(np, "phy-mdi-reverse")) {
		ret = rtl837x_reg_bits_write(priv, RTL8373_CFG_PHY_MDI_REVERSE_ADDR,
				  RTL8373_CFG_PHY_MDI_REVERSE_P0_MDI_REVERSE_MASK | RTL8373_CFG_PHY_MDI_REVERSE_P1_MDI_REVERSE_MASK |
				   RTL8373_CFG_PHY_MDI_REVERSE_P2_MDI_REVERSE_MASK | RTL8373_CFG_PHY_MDI_REVERSE_P3_MDI_REVERSE_MASK,
				  0xC
				);
		if (ret)
			return ret;
	}

	if (of_property_read_bool(np, "phy-tx-polarity-swap")) {
		ret = rtl837x_reg_bits_write(priv, RTL8373_CFG_PHY_TX_POLARITY_SWAP_ADDR,
				 RTL8373_CFG_PHY_TX_POLARITY_SWAP_P0_TX_POLARITY_SWAP_MASK | RTL8373_CFG_PHY_TX_POLARITY_SWAP_P1_TX_POLARITY_SWAP_MASK |
				  RTL8373_CFG_PHY_TX_POLARITY_SWAP_P2_TX_POLARITY_SWAP_MASK | RTL8373_CFG_PHY_TX_POLARITY_SWAP_P3_TX_POLARITY_SWAP_MASK,
				 0x596A
				); //#TX_POLARITY_SWAP
		if (ret)
			return ret;
	}

	//  puts "Power down PHY 4~7"
	ret = rtl837x_phys_write_c45(priv, 0xF0, 31, 0xa610, 0x2858);
	if (ret)
		return ret;

	//## ---------------------------Patch MAC--------------------------
	//#cfg_FWD_INVLD_MAC_CTRL_EN,cfg_FWD_UNKN_OPCODE_EN
	ret = rtl837x_reg_bits_write(priv, RTL8373_MAC_L2_GLOBAL_CTRL0_ADDR,
			 RTL8373_MAC_L2_GLOBAL_CTRL0_FWD_UNKN_OPCODE_EN_MASK | RTL8373_MAC_L2_GLOBAL_CTRL0_FWD_INVLD_MAC_CTRL_EN_MASK,
			 0b11
			);
	if (ret)
		return ret;

	for(int i=3; i<9; i++)
	{
		ret = rtl837x_reg_bits_write(priv, RTL8373_MAC_L2_PORT_CTRL_ADDR(i),
		 RTL8373_MAC_L2_PORT_CTRL_RX_CHK_CRC_EN_MASK, 1
		);
		if (ret)
			return ret;
		ret = rtl837x_reg_bits_write(priv, RTL8373_MAC_L2_PORT_CTRL_ADDR(i),
		 RTL8373_MAC_L2_PORT_CTRL_CLOCK_SWITCH_MASK, 1
		);
		if (ret)
			return ret;
	}

	// #RS_LINK_FAULT_INDI_OFF=1 disable link fault flag, resolve port4-port7 linkdown dsc expand issue
	ret = rtl837x_reg_bits_write(priv, RTL8373_RS_LAYER_CONFIG_ADDR,
		 RTL8373_RS_LAYER_CONFIG_RS_LINK_FAULT_INDI_OFF_MASK, 1
		);
	if (ret)
		return ret;

	for(int i=0; i<10; i++)
    {
		ret = rtl837x_reg_write(priv, RTL8373_FC_PORT_ACT_CTRL_ADDR(i), 0x1050);
		if (ret)
			return ret;
    }

	ret = rtl837x_reg_bits_write(priv, RTL8373_DW8051_CFG_ADDR,
			 RTL8373_DW8051_CFG_DW8051_READY_MASK, 1
			);
	if (ret)
		return ret;

#if defined(RTL837X_PHY_PATCH)
	if (priv->chip_ver == 2) {
		ret = patch_phys_v008(priv, 0xf0);
		if (ret)
			return ret;
	}
#endif

	//  puts "Power up PHY 4~7"
	ret = rtl837x_phys_write_c45(priv, 0xF0 ,31,0xa610,0x2058);
	if (ret)
		return ret;
    //RTL8372/RTL8372N/RTL8366U set polling mask 0x1f8, port 3/8 from serdes need config bit8=1
	ret = rtl837x_reg_bits_write(priv, RTL8373_SMI_GLB_CTRL_ADDR,
		 RTL8373_SMI_GLB_CTRL_SMI_POLLING_MASK_MASK, 0x1f8
		);
	if (ret)
		return ret;
	msleep(5);

	ret = of_extra_init(ds);
	if (ret)
		return ret;

    ret = rtl8372n_setup_mdio(priv);
	if(ret){
		dev_err(priv->dev, "rtl8372n_setup_mdio Fail, error:%d\n", ret);
		return ret;
	}

	// Reset vlan table
	ret = rtl837x_reg_bits_write(priv, RTL8373_VLAN_CTRL_ADDR, RTL8373_VLAN_CTRL_TABLE_RST_MASK, 1);
	if (ret)
		return ret;

	dsa_switch_for_each_port(dp, ds) {
		int port = dp->index;

		ret = rtl8372n_set_stp_state(ds, port, BR_STATE_DISABLED);
		if (ret)
			return ret;

		/* Start with all port completely isolated */
		ret = rtl8372n_port_set_isolation(priv, port, 0);
		if (ret)
			return ret;

		/* Only DSA bridge flags may enable learning on a user port. */
		ret = rtl837x_reg_write(priv, RTL8373_L2_LRN_PORT_CONSTRT_CTRL_ADDR(port), 0);
		if (ret)
			return ret;
		if (dsa_port_is_unused(dp))
			continue;

		ret = rtl8372n_set_egress_mode(priv, port, false);
		if (ret)
			return ret;
		if (dsa_port_is_user(dp)) {
			/* Start in the shared, VLAN-unaware FID. */
			ret = rtl8372n_set_fid(priv, port, 0);
			if (ret)
				return ret;
			ret = rtl837x_reg_bits_write(priv, RTL8373_PORT_BASED_FID_EN_ADDR,
						      BIT(port), 1);
			if (ret)
				return ret;

			/* The VLAN table reset does not program per-port PVIDs. */
			ret = rtl8372n_set_pvid(priv, port, 0);
			if (ret)
				return ret;
		}

		// Accept untaged Frame
		ret = rtl8372n_drop_untagged(priv, port, false);
		if (ret)
			return ret;
		// Disable Ingress filter
		ret = rtl837x_reg_bits_write(priv, RTL8373_VLAN_PORT_IGR_FLTR_ADDR(port),
			  RTL8373_VLAN_PORT_IGR_FLTR_IGR_FLTR_ACT_MASK(port), 0
			);
		if (ret)
			return ret;

		// Disable port EEE feature
		ret = rtl837x_reg_bits_write(priv, RTL8373_EEE_CTRL_ADDR(port), 
				  RTL8373_EEE_CTRL_EEE_PORT_TX_EN_MASK | RTL8373_EEE_CTRL_EEE_PORT_RX_EN_MASK,
				  0
				);
		if (ret)
			return ret;

		// Enable backpressure
		ret = rtl837x_reg_bits_write(priv, RTL8373_MAC_PORT_CTRL_ADDR(port),
				  RTL8373_MAC_PORT_CTRL_BKPRES_EN_MASK, 1
				);
		if (ret)
			return ret;

		if (!dsa_port_is_user(dp))
			continue;
		/* Forward only to the CPU */
		ret = rtl8372n_port_set_isolation(priv, dp->index,
						   BIT(cpu_dp->index));
		if (ret)
			return ret;

		downports_mask |= BIT(dp->index);
	}

	ret = rtl8372n_port_set_isolation(priv, cpu_dp->index,
						downports_mask);
	if (ret)
		return ret;

	/* An address learned outside the ingress isolation matrix must be
	 * treated as unknown. Keep forwarding when a hash bucket or learning
	 * limit is full. The initial flush enables active-low link-down ageing.
	 */
	ret = regmap_update_bits(priv->map, RTL8373_L2_CTRL_ADDR,
				 RTL8373_L2_CTRL_CFG_LOOKUP_HIT_ISO_ACT_MASK |
				 RTL8373_L2_CTRL_HASH_FULL_ACT_MASK,
				 RTL8373_L2_CTRL_CFG_LOOKUP_HIT_ISO_ACT_MASK);
	if (ret)
		return ret;

	ret = regmap_update_bits(priv->map, RTL8373_L2_PORT_AGE_CTRL_ADDR(0),
				 downports_mask, 0);
	if (ret)
		return ret;
	ret = rtl8372n_flush_ports(priv, downports_mask | BIT(cpu_dp->index), true);
	if (ret)
		return ret;

	ret = rtl837x_reg_bits_write(priv, RTL8373_L2_LRN_PORT_CONSTRT_ACT_ADDR,
				      RTL8373_L2_LRN_PORT_CONSTRT_ACT_LRN_ACT_MASK, 0);
	if (ret)
		return ret;
	ret = rtl837x_reg_bits_write(priv, RTL8373_L2_LRN_CONSTRT_ACT_ADDR,
				      RTL8373_L2_LRN_CONSTRT_ACT_LRN_ACT_MASK, 0);
	if (ret)
		return ret;
	ret = rtl837x_reg_bits_write(priv, RTL8373_L2_LRN_CONSTRT_CTRL_ADDR,
				      RTL8373_L2_LRN_CONSTRT_CTRL_CONSTRT_NUM_MASK,
				      RTL8372N_LUT_ENTRIES);
	if (ret)
		return ret;

	// Enable vlan egrFilter
	ret = rtl837x_reg_bits_write(priv, RTL8373_VLAN_CTRL_ADDR,
			  RTL8373_VLAN_CTRL_CVLAN_FILTER_MASK, 1
			);
	if (ret)
		return ret;

	// Disable vlan leaky
	ret = rtl837x_reg_bits_write(priv, RTL8373_MIR_CTRL_ADDR,
			  RTL8373_MIR_CTRL_MIR_TX_VLAN_LKY_MASK | RTL8373_MIR_CTRL_MIR_RX_VLAN_LKY_MASK,
			  0
			);
	if (ret)
		return ret;

	// Disable isolate leaky
	ret = rtl837x_reg_bits_write(priv, RTL8373_MIR_CTRL_ADDR,
			  RTL8373_MIR_CTRL_MIR_TX_ISOLATE_LKY_MASK | RTL8373_MIR_CTRL_MIR_RX_ISOLATE_LKY_MASK,
			  0
			);
	if (ret)
		return ret;

	/* DSA applies any DT protocol override after setup under RTNL. */
	priv->tag_proto = DSA_TAG_PROTO_RTL8_4;
	ret = rtl837x_reg_write(priv, RTL8373_VS_UPLINK_PORT_ADDR, 0);
	if (ret)
		return ret;

	return rtl8372n_set_tag_rtl(ds);
}

static void rtl8372n_teardown(struct dsa_switch *ds)
{
	struct rtl837x_priv *priv = ds->priv;
	struct rtl8372n *chip = priv->chip_data;

	/* DSA also calls teardown if registration fails after setup. */
	if (chip->ds) {
		unregister_switchdev_blocking_notifier(&chip->vlan_nb);
		cancel_work_sync(&priv->upper_recheck);
		chip->ds = NULL;
	}
	guard(rtnl)();
	if (priv->tag_proto == DSA_TAG_PROTO_RTL8_4) {
		if (rtl8372n_teardown_tag_rtl(ds))
			dev_err(priv->dev, "cannot disable RTL8_4 CPU tagging\n");
	} else {
		rtl8372n_mxl_vlan_quiesce(ds);
		rtl8372n_teardown_tag_8021q(ds);
		priv->tag_proto = DSA_TAG_PROTO_RTL8_4;
	}
}

static const struct dsa_switch_ops rtl8372n_switch_ops_mdio = {
	.get_tag_protocol = rtl8372n_get_tag_protocol,
	.change_tag_protocol = rtl8372n_change_tag_protocol,
	.connect_tag_protocol = rtl8372n_connect_tag_protocol,
	.setup = rtl8372n_setup,
	.teardown = rtl8372n_teardown,

	.phylink_get_caps = rtl8372n_phylink_get_caps,

	.get_strings = rtl8372n_get_strings,
	.get_ethtool_stats = rtl8372n_get_ethtool_stats,
	.get_sset_count = rtl8372n_get_sset_count,
	.get_eth_phy_stats = rtl8372n_get_phy_stats,
	.get_eth_mac_stats = rtl8372n_get_mac_stats,
	.get_eth_ctrl_stats = rtl8372n_get_ctrl_stats,

	.port_vlan_filtering = rtl8372n_vlan_filtering,
	.port_vlan_add = rtl8372n_vlan_add,
	.port_vlan_del = rtl8372n_vlan_del,

	.port_stp_state_set = rtl8372n_port_stp_state_set,
	.port_pre_bridge_flags = rtl8372n_port_pre_bridge_flags,
	.port_bridge_flags = rtl8372n_port_bridge_flags,
	.port_fast_age = rtl8372n_port_fast_age,
	.port_fdb_add = rtl8372n_port_fdb_add,
	.port_fdb_del = rtl8372n_port_fdb_del,
	.port_fdb_dump = rtl8372n_port_fdb_dump,

	.port_prechangeupper = rtl8372n_port_prechangeupper,
	.port_bridge_join = rtl8372n_port_bridge_join,
	.port_bridge_leave = rtl8372n_port_bridge_leave,

	.port_enable = rtl8372n_port_enable,
	.port_disable = rtl8372n_port_disable
};

static const struct rtl837x_ops rtl8372n_ops = {
	.detect		= rtl8372n_detect,
	.get_vlan_4k	= rtl8372n_get_vlan_4k,
	.set_vlan_4k	= rtl8372n_set_vlan_4k,
	.get_mib_counter = rtl8372n_get_mib_counter,
	.enable_vlan	= rtl8372n_enable_vlan,

	.phy_read_c22   = rtl837x_phy_read_c22,
	.phy_write_c22  = rtl837x_phy_write_c22,
    .phy_read_c45   = rtl837x_phy_read_c45,
    .phy_write_c45  = rtl837x_phy_write_c45,
};

const struct rtl837x_variant rtl8372n_variant = {
	.ds_ops_mdio = &rtl8372n_switch_ops_mdio,
	.ops = &rtl8372n_ops,
	.def_tag_proto = DSA_TAG_PROTO_RTL8_4,
	.pl_mac_ops = &rtl8372n_phylink_mac_ops,
	.have_8224 = false,
	.chip_data_sz = sizeof(struct rtl8372n),
};
EXPORT_SYMBOL_GPL(rtl8372n_variant);
