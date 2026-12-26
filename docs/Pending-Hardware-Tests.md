# Pending Hardware Tests for TL-7DR7299 v1

**All board tests are pending.** Run the MXL hardware VLAN tests on
an MT7988A + RTL8372N board with ImmortalWrt 25.12 and Linux 6.12.123.
Record the installed `kmod-dsa-rtl837x` package version before testing.

Use one run ID per image and configuration. Mark each case **Pass**, **Fail**,
**Blocked** or **Inconclusive** and attach an evidence ID. Leave untested cases
pending. Repeat failures after restoring the baseline.

## Images and setup

Run `sha256sum -c SHA256SUMS` in the selected profile directory.
Both profiles use the same image names. Record the FIT hash and check
`dsa-tag-protocol` before each run.

Use an isolated board with independent console and recovery access. Start with
one unfiltered bridge, untagged clients and a separate WAN peer. Record link
rates, MTU, SFP type, bridge members, VLANs, STP, HNAT and WED settings.
Use separate external hosts for traffic and an independent observer for
unintended delivery. Keep captures and raw debugfs files private.

| Port | Interface or chip port | Directed TX / CPU-only RX VID | Switched RX VID |
| --- | --- | --- | --- |
| LAN1, LAN2 | MTK 2, 3 via `eth0` / GDMA1 | MTK tag | MTK tag |
| WAN | `eth1` / GDMA2 | — | — |
| LAN3 | RTL 4 via `eth2` / GDMA3 | 3076 | 3082 |
| LAN4 | RTL 5 | 3077 | 3083 |
| LAN5 | RTL 6 | 3078 | 3084 |
| LAN6 | RTL 7 | 3079 | 3085 |
| SFP | RTL 8 | 3080 | 3086 |

The VID columns apply to MXL. RTL port 3 is the CPU port. Run the following
on a healthy board only, before arming any fault. Put the matching
[`hnat-25.12.awk`](../scripts/hnat-25.12.awk) in the working directory.

```sh
uname -r
cat /sys/class/net/eth2/dsa/tagging
bridge -V
bridge link show
bridge vlan show
H=/sys/kernel/debug/hnat
cat "$H/hnat_stats"
awk -f hnat-25.12.awk "$H/all_entry"
```

For the unfiltered MXL baseline with HNAT enabled, expect `hooks=1`, `fdb_notifier=1`,
`GDMA1=PPE0`, `GDMA2=PPE1`, `GDMA3=PPE2` and BIND views for PPE0–2.
Record any boot or RTNL warnings. Repeat comparison runs with HNAT disabled
and on RTL8_4. RTL8_4 retains five-port local switching with software routing
on the RTL ports. Seven-port HNAT and cross-chip PPE are MXL expectations.

## Sampling under load

Run `iperf3 -s` on a test peer. From another external host replace
`PEER` with the peer address and run both directions. Repeat with IPv6.
Use a documented offered rate for UDP and a bidirectional UDP exchange
when checking reverse tuples. Keep endpoints and settings fixed across runs.

```sh
iperf3 -c "$PEER" -P 4 -O 5 -t 30
iperf3 -c "$PEER" -P 4 -O 5 -t 30 -R
```

Record idle and loaded CPU use, packet and byte deltas, throughput,
retransmissions, loss, latency and negotiated rates. Compare receiver
captures with switch counters. Observe the CPU link independently where
possible since hardware forwarding and tag stripping can hide frames.
Outside the fault window, take the same readings before and after each run.

```sh
cat /proc/uptime
grep '^cpu ' /proc/stat
for p in eth0 eth1 eth2 lan1 lan2 lan3 lan4 lan5 lan6 sfp; do
  for key in rx_bytes tx_bytes rx_packets tx_packets; do
    printf '%s %s ' "$p" "$key"
    cat "/sys/class/net/$p/statistics/$key"
  done
done
```

On the router, define these helpers **before** fault injection. Use a fresh
private directory per run. The snapshots contain addresses. Save only
redacted summaries with the results and remove the private copies after use.

```sh
umask 077
H=/sys/kernel/debug/hnat
D=$(mktemp -d) || exit 1
sample_hnat() {
  cat /proc/uptime > "$D/$1.start" || return 1
  cat "$H/hnat_stats" > "$D/$1.stats" || return 1
  cat "$H/all_entry" > "$D/$1.entries" || return 1
  cat /proc/uptime > "$D/$1.end"
}
compare_hnat() {
  awk -f hnat-25.12.awk "$D/$1.entries" "$D/$2.entries" || return 1
  for view in ports cross pairs; do
    awk -v "$view=1" -f hnat-25.12.awk "$D/$1.entries" "$D/$2.entries" || return 1
  done
}
sample_hnat before && sleep 5 && sample_hnat loaded && compare_hnat before loaded
```

Use matching PPE, slot, tuple, tag and action across samples. Confirm both
packet and byte increases and peer delivery. A reused slot, missing accounting
or ambiguous keepalive sample needs a repeat. A GMAC ingress is shared.
Isolate one source at a time for attribution. A missing delta alone cannot
prove deletion. Inspect individual snapshots for old and replacement entries.

## P0 — Failed VLAN change and PPE cleanup

Use MXL with HNAT enabled on a dedicated, controlled fault fixture.
Record the injected operation and
the observed failed readback. A successful VLAN toggle or a rejected request
without a failed rollback does not reproduce this fault. If the fixture is
unavailable, mark the affected cases **Blocked**.

1. Establish bidirectional LAN1 ↔ SFP traffic and independent LAN2 ↔ WAN NAT.
   Include RTL ↔ WAN and RTL ↔ WDMA traffic where available. Save the two
   healthy samples above. Identify the exact old BIND slots on PPE0–2.
2. Record background polling. Keep unrelated configuration and traffic stable.
   Trigger a filtering update failure, a failed rollback and an MDIO error
   or a write that reports success without taking effect. Verify that fallback
   cannot confirm isolation and detaches the affected user. Record fault time
   from the fixture or console without issuing a link query.
3. **Capture HNAT first.** Until these samples finish, avoid GETLINK, carrier
   reads, `ip link`, `bridge`, `ethtool`, cable changes and other configuration
   events. Record any automatic polling that could invalidate the run.

```sh
sample_hnat fault0 && sleep 1 && sample_hnat fault1 && sleep 5 && sample_hnat fault2
for n in fault0 fault1 fault2; do
  cat "$D/$n.start" "$D/$n.stats" "$D/$n.end"
  awk -f hnat-25.12.awk "$D/$n.entries"
done
compare_hnat loaded fault2
compare_hnat fault1 fault2
dmesg | grep -E 'S-VLAN switching disabled|DSA forwarding|failed to restore VLAN|RTNL|lockdep'
```

Measure the time to PDMA and the last stale BIND separately. Report the
observed time bounds and sampling overhead. The sample intervals are not
latency guarantees. Mark missing or failed samples inconclusive. Retry with
tighter, non-intrusive timing if necessary.

- [ ] **P0.1** GDMA3 selects PDMA autonomously. Every old GDMA3 ingress and
  egress BIND, including cross-chip and WAN directions, disappears from every
  PPE where present. Check late WDMA completions and pending translation state
  where observable. Continued traffic cannot rebind a detached port.
- [ ] **P0.2** GDMA1 ↔ WAN keeps the same active bindings and positive deltas.
  Confirm delivery at both endpoints without an intervening global purge.
  Verify failed-port isolation on the wire, including floods and directed TX.
- [ ] **P0.3** Repeat with zero, one and two native ports processed first.
  Compare native PVIDs, ingress and egress tagging, especially CPU-link VID 1,
  and WAN delivery against baseline. A normal successful rollback leaves
  forwarding intact without an unnecessary detach.
- [ ] **P0.4** Repeat with carrier already down, multiple failed ports, repeated
  faults and conduit shutdown before notification. After removal and reprobe,
  confirm no stuck references, deadlocks, recursive notification or stale work.
  Only eligible ports may resume after healthy reinitialization.

## P1 — Hardware FDB and learning

Run on both profiles outside the P0 observation window. Learn known peer MACs
before dumping. Repeat after a move, aging, a static add/delete and recovery.

```sh
for p in lan3 lan4 lan5 lan6 sfp; do
  bridge fdb show dev "$p"
done
if command -v ethtool >/dev/null 2>&1; then
  ethtool -S lan3 | grep -E 'l2_learned_entries|mxl_c2s_entries|packets|bytes'
fi
dmesg | grep -E 'LUT read|S-VLAN switching disabled|failed to restore VLAN'
```

- [ ] **P1.1** Match dynamic `self` and `self static` to known MACs and their
  exact ports. A Linux `master` row alone is insufficient. Verify empty ports,
  aging, static persistence and removal. Exclude invalid, multicast, CPU and
  other-port entries. Record unavailable optional counters.
- [ ] **P1.2** Unfiltered MXL exposes FID 0 without a VID. With hardware VLAN
  filtering, expect only customer VIDs belonging to the queried port. Hide
  private FID 15 and service VIDs. On RTL8_4 verify unfiltered FID 0 and
  customer IVL VIDs, including 3076 and 3082 when used as customer VIDs.
- [ ] **P1.3** With both links up, move a peer from LAN3 to LAN4. Compare a
  silent move with a CPU-visible learning frame or gratuitous ARP. Record the
  hardware and Linux FDBs, old BIND retirement and first correct directed tag.
  Repeat with link loss and aging. Flag persistent delivery to the old port.
- [ ] **P1.4** Exercise a stable multi-page table with a known MAC inventory.
  Compare unique counts and membership across repeated dumps. Record dump time,
  CPU load, delays to link operations and forwarding loss. Repeat with concurrent
  learning, FDB updates, cancellation, flush and a fault between pages. A
  changing table can shift page boundaries. Check kernel errors even when
  `bridge` exits successfully. Verify a fresh dump after recovery.
- [ ] **P1.5** On an instrumented fixture check first/last hits, address 4095,
  wrap, misses, MDIO failures and busy timeouts. Compare learned counts and
  observable entries near capacity. The documented table has 4096 entries,
  the learning limit remains 4160, requests use 13 bits and results expose 12.
  Record independent evidence for any extra entries. Leave coverage beyond
  4095 **Inconclusive** until the hardware establishes how to address them.

## P2 — MXL hardware VLAN filtering

Use a single 802.1Q bridge with filtering enabled and no VLAN subinterfaces
on the RTL ports. Give LAN3 and LAN4 untagged PVID 100, LAN5 and LAN6
untagged PVID 200, and SFP tagged VIDs 100 and 200 without a PVID. Remove
default VID 1 from these five ports. Use LAN1 and LAN2 as cross-chip peers
on the same bridge. Repeat with filtering enabled before and after port join.

- [ ] **P2.1** Verify learned unicast stays local on each access pair and
  between access and trunk. Check MIB deltas against idle `eth2` traffic.
  Expect one copy per eligible flood recipient, tags only on the trunk,
  VID 0 classified by PVID and no untagged data admitted on SFP.
- [ ] **P2.2** Learn the same MAC on LAN3 and LAN5. Check separate `self`
  entries for 100 and 200. Move only the first peer to LAN4. Verify both
  return paths, including identical IP tuples. Send an unauthorized VID,
  VID 4095 and each service VID as a customer tag. Require no delivery
  to other users and no switched RX mark for these frames.
- [ ] **P2.3** Observe switched CPU copies on 3082–3086. Send directed CPU
  traffic to every port, including a lookup miss. Expect outer 3076–3080
  and exactly one intended recipient. Check untagged access and tagged trunk
  egress. Record stacked customer tag behavior separately.
- [ ] **P2.4** Count one C2S match per RTL port and customer VID. With
  optional ethtool, expect the shared `mxl_c2s_entries` count to be six
  in this layout and zero on fallback. Check 128
  matches, then 129. Expect Linux bridging with CPU-only RX on 3076–3080
  at overflow. Repeat separately with a standalone RTL port, an RTL VLAN
  subinterface, an 802.1ad bridge and a customer VID matching either service
  range. Block VLAN 100 on LAN3 while leaving the port in forwarding
  state. Require isolation and CPU-only RX. Restore the eligible setup
  and replay bridge VLANs to verify recovery.
- [ ] **P2.5** Change PVID and egress tagging, delete a member and toggle
  filtering under load. On the P0 fixture interrupt VLAN and C2S writes,
  including a failed rollback. Verify no stale match forwards to a removed
  member. Check CPU-only isolation or detachment on failed readback and
  fresh learning after reprobe.
- [ ] **P2.6** With shared bridge filtering enabled, verify GDMA1 and GDMA3
  select PDMA. Check retirement of old PPE entries and absence of new
  cross-chip or WAN bindings through those conduits while RTL local switching
  continues. Restore the unfiltered baseline and verify eligible rebinding.

## Coexistence and regression matrix

- [ ] **L2** Exercise all ten unordered RTL port pairs in both directions.
  Learned LAN3 ↔ LAN4 unicast should stay local with negligible additional
  `eth2` traffic above idle, including with HNAT off. Verify gateway delivery
  only to CPU, a directed miss only to its target, and a single copy per
  eligible broadcast recipient. Check BPDU, LLDP and IPv6 neighbor discovery.
- [ ] **Tags** Verify the VID table on the CPU link. Check no service-tag leaks,
  duplicate delivery or customer-tag loss. Include inner VIDs equal to service
  VIDs, full-size tagged frames and peer checksums with TX offload on and off.
- [ ] **Cross-chip** Run LAN1 and LAN2 against each of LAN3–6 and SFP.
  Test all 20 directed paths with IPv4/IPv6 TCP and UDP. Verify learned,
  untagged unicast, unchanged MACs, IPs, ports and TTL or Hop Limit. Require
  correlated reverse entries with positive deltas on PPE0 toward RTL and PPE2
  toward MTK. Record `pairs` sample quality. Floods, unknown destinations,
  same-chip traffic and filtered or customer-tagged traffic must not bind as
  cross-chip flows.
- [ ] **WAN** Rotate all seven LAN clients through both directions of IPv4 NAT,
  routed IPv6 and PPPoE. Keep the PPP unit and reconnect with a new SID.
  Confirm ifdown, retirement of old sessions and valid rebind. Repeat with
  simultaneous WED traffic on both radio bands.
- [ ] **Concurrent load** Run LAN3 ↔ LAN4, LAN1 ↔ SFP and LAN2 ↔ WAN together.
  Use the same two snapshots for all four reports. Verify local switching,
  both cross-chip directions and independent WAN delivery concurrently.
  Repeat with HNAT off and on RTL8_4. Record measured speed and CPU cost.
- [ ] **Isolation** Repeat the P2 access, trunk and isolation checks on RTL8_4.
  Restore the unfiltered baseline before checking split bridges on MXL.
  Test STP block/unblock and move an unused RTL port to another namespace.
  Split LAN1 and LAN2 across bridges while LAN3 routes to WAN. Then restore
  the bridge and split LAN3 and LAN4 while LAN1 routes to WAN. Only the split
  switch should lose HNAT. Check eligible relearning after rejoining.
- [ ] **Recovery** Cycle links and SFP, test FE recovery and multicast across
  LAN1, LAN3 and SFP. Check affected ingress cleanup, unrelated downstream
  delivery, isolation and WED recovery. Check hook state and interface mapping
  after a partial detector update and firewall reload. Record the rxppd
  bridge and `hnat_{ppd,wan,lan,lan2}_if` mappings before restoring hooks.

## Run record

Copy this block per run. Use one row per port pair, direction, protocol and
scenario. Preserve failures and inconclusive runs alongside retests.

| Run ID / time | FIT hash / active tag | Board and fixture | Bridge / HNAT / WED | Evidence location |
| --- | --- | --- | --- | --- |
| Pending | | | | |

| Case | Endpoints / direction / protocol | Observed FDB, VID, PPE and slot deltas | Throughput, CPU, loss or timing | Verdict / evidence ID |
| --- | --- | --- | --- | --- |
| Pending | | | | |

For P0 include the injection mode, processing order, carrier state, first PDMA
observation, last stale entry, first clean snapshot and WAN control continuity.
For P1 include expected and observed MAC counts, pagination, dump latency and
any kernel diagnostics. Record the baseline restored at the end of the run.
