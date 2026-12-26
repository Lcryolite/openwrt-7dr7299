# TL-7DR7299 v1 DSA, MXL and HNAT engineering review

The MT7988A and RTL8372N make independent forwarding decisions. Check
switch learning, PPE bindings and delivery at the peer separately. A WAN
binding alone cannot establish that a local or cross-chip flow is offloaded.

## Forwarding domains

| Traffic on one unfiltered bridge | Intended decision | Evidence needed |
| --- | --- | --- |
| LAN3–6 and SFP to each other | RTL8372N learns in FID 0. Ingress SVIDs 3082–3086 identify switched copies. | Learned unicast reaches one peer. User MIBs advance while `eth2` remains near idle. |
| LAN1–2 to LAN3–6 or SFP, either way | Linux selects the first egress. PPE0 or PPE2 may bind learned, untagged IPv4/IPv6 TCP or UDP. | Match both directions, both MACs, the unchanged tuple and TTL or Hop Limit. |
| Any LAN port to `eth1` WAN | MTK tag on GDMA1, directed SVID 3076–3080 on GDMA3, WAN on GDMA2/PPE1. | Verify each direction of NAT or routing separately. Inspect the actual return port. |

The CPU uses FID 15 and a two-member service VLAN for each directed TX,
including lookup misses. An eligible VLAN-aware bridge uses independent
customer VLAN learning on the RTL8372N. Shared GMACs use the CPU for
routing and cross-chip forwarding while bridge filtering is active.
See [the packet paths](../25.12-review.md#packet-paths) and the
[board checks](../Pending-Hardware-Tests.md).

## Recovery and stale PPE entries

A failed VLAN update can leave a user port isolated in software while
the PPE still holds an older translation. `rtl8372n_mxl_fallback()`
detaches a port when it cannot verify the isolation registers. That
prevents new bindings. Retiring existing bindings requires a refresh.

### Why notifications can be missed

1. [DSA propagates a VLAN callback error][dsa-vlan] through the
   [switchdev helper][sw-attr] and its [blocking notifier][dsa-notify].
   [A hard error][errno-stop] [stops lower priority callbacks][chain-stop].
   The HNAT notifier `hnat_dsa_nb` runs at priority `INT_MIN` and can
   miss the failed request.
   [The bridge restores its flag][vlan-rollback]. [Bridge netlink][br-change]
   and [rtnetlink][rtnl-change] return before the normal success notification.
2. [Detach clears PRESENT][detach]. [Carrier loss queues linkwatch][carrier]
   if carrier was up. The [ordinary worker requeues an absent device][defer].
   It therefore misses the [NETDEV_CHANGE delivery][state-change] that
   would reach `nf_hnat_netdevice_event()`, `hnat_refresh_dsa()` and
   `hnat_refresh_conduit()`.
   That last function selects PDMA and clears bindings touching GDMA3
   across all PPEs. A different event can still run it.

On the first unverified detach the driver queues a linkwatch event on
the shared conduit. After RTNL rollback the ordinary netdevice handler
can retire affected GDMA3 entries on every PPE while preserving unrelated
WAN traffic. [The recovery test](../../tests/rtl837x_recovery.py) exercises
the notifier chain and linkwatch queue with simulated registers and PPE
entries. Measure notification latency and wire isolation on the board.

[Single-device GETLINK][getlink],
[reading sysfs carrier][sys-carrier] or [ethtool's standard link query][et-link]
can [synchronize the queued event][sync]. Read HNAT debugfs first during a
controlled fault test. Record polling by network management services.
A carrier read belongs in the positive control.

## Matching the two directions of a flow

Use `ports=1`, `cross=1` and `pairs=1` in the
[HNAT decoder](../../scripts/hnat-25.12.awk) on the same two snapshots.
The following synthetic records contribute to opposite directional totals.

| Synthetic record | `cross=1` output |
| --- | --- |
| PPE0 slot 112, LAN2 → SFP, IPv4 TCP | `GDMA1 GDMA3 sfp 10 2000` |
| PPE2 slot 101, LAN3 → LAN1, IPv6 UDP | `GDMA3 GDMA1 lan1 10 2000` |

These records cannot describe the same connection. The pair check
requires the expected PPE, reversed MACs and transport tuples, and a
unique candidate in each direction. A keepalive samples ingress. Confirm
the actual port and unchanged headers with peer captures.

## Observing switch learning

Use `bridge fdb show dev lan3 self` to inspect the switch FDB and
`bridge fdb show dev lan3 master` for the Linux bridge. Compare
`l2_learned_entries` and `mxl_c2s_entries` with traffic counters using
`ethtool -S lan3` when available. The C2S count reports programmed
matches, so forwarding still needs independent measurement.

[Air's per-port iterator][air-dump] and [table result handling][air-table]
illustrate the inclusive search. `rtl8372n_port_fdb_dump()` serializes
indirect accesses and checks cursor wrap, membership and the learning
domain. [DSA pagination][self] can restart the scan. FID 0 appears as
VID 0 on the unfiltered bridge. With filtering active, only customer
VIDs belonging to the port appear.

The [RTL8372N datasheet, section 8.2][sheet] documents 4096 entries.
The driver uses a learning limit of 4160. The request address is 13 bits
wide and the returned address is 12 bits wide. Verify the last address
on hardware before assuming the entire learning limit is enumerable.

## Synchronization and ownership

### Bridge state under RCU

Linux [bridge forwarding][forward] enters [Netfilter under RCU][nf].
[br_port_get_stp_state()][stp] uses [ASSERT_RTNL()][rtnl]. Keep that
getter in `hnat_dsa_bridge_ok()`, which runs on the control path.
For packets, `hnat_dsa_bridge_port()` calls `br_fdb_learned_on_rcu()`.
Patch 5435 reads `READ_ONCE(p->state)` after
[br_port_get_check_rcu()][port-rcu], as in the
[newer bridge implementation][zte]. The
[HNAT tests](../../tests/hnat_mxl.py) check both endpoints, port state,
entry expiry, MAC moves and the handling of locked and local entries.

### HNAT hook activation

[MediaTek 4ee9f964][mt-gate] addresses packets crossing PRE_ROUTING before
its hook becomes live and then reaching POST_ROUTING. Linux [registers
hooks individually][register]. `hnat.c` follows the
[enable barrier][mt-enable] and uses release publication. The matching
[early gate][mt-post] in `hnat_nf_hook.c` uses an acquire load.
This covers an ordering gap that checking a generation sampled only
in POST_ROUTING could miss.

Check registration failure, an in-flight PRE_ROUTING miss and deferred
WDMA during probe, warm reset and debugfs toggles. A grace period need
not drain packets already queued outside its read-side section.

### PPE ownership

[A reported nftables offload failure][bib-report] illustrates the need to
reserve the PPE for one owner. [Patch 999-eth-91][owner] skips generic
PPE setup for built-in or modular vendor HNAT. Ethernet and WED still
share the TC command handler. [A device-tree guard][bib-guard] checks for
`mediatek,mtk-hnat`, while `mt7988a.dtsi` declares `mediatek,mtk-hnat_v5`.
[Linux requires the full string][of].

Patch 5436 mirrors the initialization condition with
`IS_ENABLED(CONFIG_NET_MEDIATEK_HNAT)` in `mtk_flow_offload_cmd()`.
This applies even when runtime HNAT is off.
[OpenWrt patch 701][ignore] tolerates unsupported devices during
flowtable setup. A successful `nft` check cannot establish ownership,
and a [debugfs check][bib-fw] can miss early boot.

### Switch readback

[Linux DSA fast age][fast-age] invokes a void callback, then reports a
flush to the bridge. `rtl8372n_port_fast_age()` retries a failed dynamic
flush. Like [ViKing's readback][verify], `rtl8372n_mxl_cpu_only()`
checks the isolation mask, default SVID, port FID enable, FID and
learning limit. A stale switched SVID can mark a CPU-only copy as
forwarded. [The bridge can suppress another copy in the same hardware
domain][mark]. Patch 5434 also checks whether the user is detached.

## Peer implementations and reuse limits

| Candidate | Reuse decision |
| --- | --- |
| [chasey-dev #128][issue] and [the tester's follow-up][comment] | MXL enabled PPE binding on a 25.12 self-build. Reassigning a LAN port to WAN also changed prefix matching. [037ba08][detector] is in the project history. `hnat_dsa_bridge_ok()` still excludes a split conduit. Keep `eth1` as the default WAN. |
| [FROZENJJ preview][frozen], [hxchtiewei][hx], [bibibloom][bib-build] | The recipes pin the [same older switch package][lede]. The preview explicitly leaves hardware validation open. The HNAT startup and firewall work does not establish simultaneous local switching. |
| [MedyMa][medy] and [DHDAXCW][dhd] | Shared `swconfig` port map with untagged `eth2`. Their [board port][sw-port] lacks a reported boot test. Useful as a topology comparison. Switching to it would lose the current per-port DSA model. |
| [ViKing 6.18][vi-kernel] | Keep its restore checks. [Patch 982][vi-ppe] requires two different RTL837x 802.1ad conduits and excludes PPPoE. [Patch 190][vi-host] detects peer Realtek trees. Our peer is MTK. [Patch 210][vi-acl] takes the ACL engine for CPU steering. Preserve our directed TX tags and assisted learning. |
| [Air 0.1.0][air-release] | Reuse the dump algorithm only. This revision targets 6.18+, changes reset polarity conventions and removes the internal PHY patch. [SFP link confirmation][sfp] covers a separate PCS setting already implemented. |
| MediaTek 6.12 | [PPPQ][pppq] queue mapping, [FDB notifications][roam] and [DSCP relearning][dscp] have equivalents in `mtk_eth_soc.c:5097`, `hnat.c:772–869` and `hnat_nf_hook.c:4351`. Reapplying whole patches would discard board-specific changes. |

Keep upstream attribution when adapting code. The
[MediaTek source][mt-enable], [ViKing package][vi-pkg] and
[Air driver][air-dump] carry their own licensing terms.

## Measuring FDB maintenance cost

Linux [signals a move before changing the FDB destination][move].
`hnat_roam_switchdev_event()` queues work and `hnat_delete_mac_entries()`
starts a generation-protected scan later (`hnat.c:446–478,772–845`).
The worker already batches multiple MACs. Measure event-to-worker
delay separately from table scan time. An entry seen only by the Realtek
switch can move without Linux generating a notification.

If scans dominate, evaluate [MediaTek's per-PPE bitmap][bitmap] against
the existing batched walk. Retain the batch and locked recheck. Cover all
BIND writers through `hnat_foe_entry_commit()`, hardware aging, reuse,
allocation failure, warm reset and teardown. Compare the deleted set against
a full scan in tests before measuring latency. A bitmap cannot discover a
silent hardware move.

[dsa-vlan]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/dsa/port.c#L795-L822
[sw-attr]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/switchdev/switchdev.c#L934-L990
[dsa-notify]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/dsa/user.c#L3730-L3768
[errno-stop]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/include/linux/notifier.h#L196-L202
[chain-stop]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/kernel/notifier.c#L73-L104
[vlan-rollback]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/bridge/br_vlan.c#L888-L908
[br-change]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/bridge/br_netlink.c#L1323-L1329
[rtnl-change]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/core/rtnetlink.c#L3809-L3813
[detach]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/core/dev.c#L3295-L3307
[carrier]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/sched/sch_generic.c#L661-L675
[defer]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/core/link_watch.c#L225-L253
[state-change]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/core/dev.c#L1447-L1458
[getlink]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/core/rtnetlink.c#L3975-L3982
[sys-carrier]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/core/net-sysfs.c#L201-L221
[et-link]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/ethtool/ioctl.c#L59-L66
[sync]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/core/link_watch.c#L256-L273
[forward]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/bridge/br_forward.c#L63-L69
[nf]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/include/linux/netfilter.h#L225-L274
[stp]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/bridge/br_stp.c#L73-L85
[rtnl]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/include/linux/rtnetlink.h#L57-L59
[port-rcu]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/bridge/br_private.h#L936-L939
[zte]: https://github.com/huxiangjs/ZX279133-Linux-Kernel/blob/a71881ba44954382a1c5f0b25d693473d12a6748/net/bridge/br_stp.c#L87-L93
[mt-gate]: https://github.com/mediatek/mtk-openwrt-feeds/commit/4ee9f9640bc0793fb148ff8d56f8cd076f57dc09
[register]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/netfilter/core.c#L598-L616
[mt-enable]: https://github.com/mediatek/mtk-openwrt-feeds/blob/4ee9f9640bc0793fb148ff8d56f8cd076f57dc09/autobuild/unified/global/logan_common/25.12/files/target/linux/mediatek/files-6.12/drivers/net/ethernet/mediatek/mtk_hnat/hnat.c#L1646-L1694
[mt-post]: https://github.com/mediatek/mtk-openwrt-feeds/blob/4ee9f9640bc0793fb148ff8d56f8cd076f57dc09/autobuild/unified/global/logan_common/25.12/files/target/linux/mediatek/files-6.12/drivers/net/ethernet/mediatek/mtk_hnat/hnat_nf_hook.c#L4148-L4166
[bib-report]: https://github.com/bibibloom/openwrt-7dr7299/blob/858044a00200efc46cc1b25641a4d098a1e581ee/HNAT-FW4-GUARD.md#L12-L29
[owner]: https://github.com/Lcryolite/openwrt-7dr7299/blob/3ca09ea01303fec79050b1c47aec8b944cc27a83/target/linux/mediatek/patches-6.12/999-eth-91-mtk_eth_soc-add-mtkhnat-driver-support.patch#L165-L180
[bib-guard]: https://github.com/bibibloom/openwrt-7dr7299/blob/858044a00200efc46cc1b25641a4d098a1e581ee/patches/6.12/999-ppe-46-mtk_ppe-offload-refuse-hw-offload-when-mtkhnat-active.patch#L47-L65
[of]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/include/linux/of.h#L896-L898
[ignore]: https://github.com/Lcryolite/openwrt-7dr7299/blob/3ca09ea01303fec79050b1c47aec8b944cc27a83/target/linux/generic/pending-6.12/701-netfilter-nf_tables-ignore-EOPNOTSUPP-on-flowtable-d.patch#L20-L28
[bib-fw]: https://github.com/bibibloom/openwrt-7dr7299/blob/858044a00200efc46cc1b25641a4d098a1e581ee/patches/firewall4/015-7dr7299-firewall4-hnat-guard.patch#L25-L40
[fast-age]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/dsa/port.c#L38-L66
[verify]: https://github.com/VIKINGYFY/immortalwrt/blob/5670379077cfb33e56e15f68000625b8cff81773/package/kernel/rtl837x/patches/200-use-native-bridge-vlan-and-service-tags.patch#L1535-L1630
[mark]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/bridge/br_switchdev.c#L60-L74
[air-dump]: https://github.com/airjinkela/rtl837x-dsa-driver/blob/8816694e38e60e24a5ba57923b76c0dc54285586/src/rtl8372n.c#L2335-L2363
[air-table]: https://github.com/airjinkela/rtl837x-dsa-driver/blob/8816694e38e60e24a5ba57923b76c0dc54285586/src/rtl837x_table.c#L121-L145
[self]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/dsa/user.c#L514-L576
[sheet]: https://datasheet.lcsc.com/datasheet/pdf/06d2403c9bb7b51a2817b2227d27ee2e.pdf?productCode=C46546780#page=28
[issue]: https://github.com/chasey-dev/immortalwrt-mt798x-rebase/issues/128
[comment]: https://github.com/chasey-dev/immortalwrt-mt798x-rebase/issues/128#issuecomment-6523687559
[detector]: https://github.com/chasey-dev/immortalwrt-mt798x-rebase/commit/037ba08c3a1ce680338f815e261e4ebc6bfa5d91
[frozen]: https://github.com/FROZENJJ/openwrt-7dr7299/releases/tag/6.12.116-vantage-no-docker-preview-20261124
[hx]: https://github.com/hxchtiewei/openwrt-7dr7299-6.12/blob/ed6477203f90f3ac0caeec6fe3fba5415758b626/scripts/prepare-6.12.sh#L6-L37
[bib-build]: https://github.com/bibibloom/openwrt-7dr7299/blob/858044a00200efc46cc1b25641a4d098a1e581ee/scripts/prepare-6.12.sh#L6-L39
[lede]: https://github.com/coolsnowwolf/lede/blob/d72da634462e60f63b7391e3bea867bfdae6f4a8/package/kernel/rtl837x-dsa/Makefile#L9-L27
[medy]: https://github.com/MedyMa/immortalwrt-mt798x-25.12/blob/601ad708c28b5e3d5e721db9cb23ec0a97848a74/target/linux/mediatek/filogic/base-files/etc/board.d/02_network#L239-L243
[dhd]: https://github.com/DHDAXCW/immortalwrt-mt798x-25.12/blob/796e56588ffd4e66480b6c0c42db6d2cd0f2e7e6/target/linux/mediatek/filogic/base-files/etc/board.d/02_network#L239-L243
[sw-port]: https://github.com/MedyMa/immortalwrt-mt798x-25.12/commit/2a8b592ece736c4d4587072e360e2b86659cd96a
[vi-kernel]: https://github.com/VIKINGYFY/immortalwrt/blob/5670379077cfb33e56e15f68000625b8cff81773/target/linux/mediatek/Makefile#L11
[vi-ppe]: https://github.com/VIKINGYFY/immortalwrt/blob/5670379077cfb33e56e15f68000625b8cff81773/target/linux/mediatek/patches-6.18/982-net-ethernet-mtk-offload-rtl837x-bridge-and-wan.patch#L91-L111
[vi-host]: https://github.com/VIKINGYFY/immortalwrt/blob/5670379077cfb33e56e15f68000625b8cff81773/package/kernel/rtl837x/patches/190-preserve-fdb-mdb-identities-and-learn-bridge-hosts.patch#L180-L216
[vi-acl]: https://github.com/VIKINGYFY/immortalwrt/blob/5670379077cfb33e56e15f68000625b8cff81773/package/kernel/rtl837x/patches/210-steer-service-tagged-host-egress.patch#L94-L110
[air-release]: https://github.com/airjinkela/rtl837x-dsa-driver/commit/8816694e38e60e24a5ba57923b76c0dc54285586
[sfp]: https://github.com/airjinkela/rtl837x-dsa-driver/issues/10#issuecomment-7331594929
[pppq]: https://github.com/mediatek/mtk-openwrt-feeds/commit/da4e3560a3e34e6bc5865195598596c0612a2ce0
[roam]: https://github.com/mediatek/mtk-openwrt-feeds/commit/6bfc95b742fba10ba7bbce1f4372220551ec42c2
[dscp]: https://github.com/mediatek/mtk-openwrt-feeds/commit/73c90fec0108dbe00a64e74a72d3410f815e8c76
[vi-pkg]: https://github.com/VIKINGYFY/immortalwrt/blob/5670379077cfb33e56e15f68000625b8cff81773/package/kernel/rtl837x/Makefile#L9-L28
[move]: https://github.com/gregkh/linux/blob/013075f5de70b3c9e3d12bd3fd15e18faad91552/net/bridge/br_fdb.c#L924-L935
[bitmap]: https://github.com/mediatek/mtk-openwrt-feeds/commit/80305a5a00055049fd3b286fd25425f0e716001f
