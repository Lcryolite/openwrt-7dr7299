# Check a learned, one-way unicast burst with no replies on a quiet switch.
# Each snapshot has six rows: interface rx_packets tx_packets. For RTL
# ports use ethtool -S ifInUcastPkts and ifOutUcastPkts, not DSA software
# counters. For eth2 use the conduit RX and TX packet counters.
# Only the combined eth2 RX and TX delta has a noise allowance.
# awk -v src=lan3 -v dst=lan4 -v packets=1000 -v noise=0 -f rtl-vlan-check.awk before after

function invalid(reason) {
  print "INCONCLUSIVE", reason > "/dev/stderr"
  exit 2
}

# Reject counters beyond the exact integer range of a double.
function count_ok(value) {
  return value ~ /^[0-9]+$/ && value + 0 <= 9007199254740991
}

function snapshot(n,    status, p, seen, row) {
  while ((status = (getline < ARGV[n])) > 0) {
    row++
    p = $1
    if (NF != 3 || !(p in ports) || seen[p]++ || !count_ok($2) || !count_ok($3))
      invalid("invalid or duplicate counter row " row " in snapshot " n)
    if ($2 < rx[p] || $3 < tx[p])
      invalid("counter reset or wrap on " p)
    # The first snapshot stores the baseline. The second replaces it with deltas.
    rx[p] = $2 - rx[p]
    tx[p] = $3 - tx[p]
  }
  close(ARGV[n])
  if (status < 0)
    invalid("cannot read snapshot " n)
  for (p in ports)
    if (!(p in seen))
      invalid("missing port " p " in snapshot " n)
}

BEGIN {
  nusers = split("lan3 lan4 lan5 lan6 sfp", users, " ")
  for (i in users)
    ports[users[i]] = 1
  if (!length(noise))
    noise = 0
  if (ARGC != 3 || !(src in ports) || !(dst in ports) || src == dst ||
      !count_ok(packets) || !count_ok(noise) || noise + 0 >= packets + 0)
    invalid("need distinct RTL ports, two files and packets > noise >= 0")

  ports["eth2"] = 1
  snapshot(1)
  snapshot(2)
  for (i = 1; i <= nusers; i++) {
    p = users[i]
    printf "%s_tx=%.0f%s", p, tx[p], (i == nusers ? ORS : OFS)
    if (p != dst)
      other_tx += tx[p]
    if (p != src)
      other_rx += rx[p]
  }
  printf "src_rx=%.0f dst_tx=%.0f other_rx=%.0f other_tx=%.0f eth2_rx=%.0f eth2_tx=%.0f\n", \
         rx[src], tx[dst], other_rx, other_tx, rx["eth2"], tx["eth2"]
  if (rx[src] != packets || other_rx > 0)
    invalid("unexpected test load")
  if (tx[dst] != packets || other_tx > 0) {
    print "FAIL delivery or isolation"
    exit 1
  }
  cpu = rx["eth2"] + tx["eth2"]
  if (cpu > noise) {
    print "FAIL CPU link traffic"
    exit 1
  }
  if (cpu > 0)
    print "WARN eth2 traffic within allowance cannot rule out CPU leakage"
  print "PASS local forwarding counters"
  exit 0
}
