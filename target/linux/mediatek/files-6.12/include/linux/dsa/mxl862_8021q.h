/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef _NET_DSA_MXL862_8021Q_H
#define _NET_DSA_MXL862_8021Q_H

/* Encode switched RX from RTL8372N ports 4..8 in unused port IDs 10..14.
 * Keep the switch ID and VBID fields of the standalone VID intact.
 */
#define RTL8372N_RX_PORT_OFFSET	6

#endif
