# Decode routed MT7988 BIND entries from /sys/kernel/debug/hnat/all_entry.
# The vendor dump prints ntohs(sp_tag) on this little-endian board.
BEGIN {
  FS = "[|]"
  port[1] = "GDMA1"
  port[2] = "WAN"
  port[8] = "WDMA0"
  port[9] = "WDMA1"
  port[13] = "WDMA2"
  port[15] = "GDMA3"
  delta = (ARGC == 3 || interval != "")
  if (ports && !delta) {
    print "Port totals require -v interval=1..60 or two snapshots" > "/dev/stderr"
    exit 2
  }
  if (interval != "" && (ARGC != 2 || interval !~ /^[1-9][0-9]*$/ || interval > 60)) {
    print "Use -v interval=1..60 with one all_entry path" > "/dev/stderr"
    exit 2
  }
  if (delta) {
    while ((status = (getline < ARGV[1])) > 0)
      record(1)
    close(ARGV[1])
    if (status < 0) {
      print "Cannot read initial HNAT snapshot" > "/dev/stderr"
      exit 1
    }
    if (ARGC == 3)
      delete ARGV[1]
    else if (system("sleep " int(interval)) != 0)
      exit 1
  }
  if (ports)
    nports = split("lan1 lan2 lan3 lan4 lan5 lan6 sfp GDMA1 GDMA3", names, " ")
  else
    print "ppe slot type ingress egress layers pppoe_out", (delta ? "delta_packets delta_bytes" : "packets bytes")
}

function hex(s,    i, n) {
  for (i = 3; i <= length(s); i++)
    n = n * 16 + index("0123456789abcdef", substr(s, i, 1)) - 1
  return n
}

function label(p) {
  return p in port ? port[p] : "PSE" p
}

function ingress(src, p) {
  # A keepalive identifies a sampled ingress, not a per-user hardware key.
  if (src == 1 && p ~ /^[23]$/)
    return "GDMA1/lan" (p - 1)
  if (src == 15 && p ~ /^[4-8]$/)
    return "GDMA3/" (p == 8 ? "sfp" : "lan" (p - 1))
  return label(src)
}

function record(first,    i, key, flow, packets, bytes, input) {
  if ($0 !~ /[|]state=BIND[|]type=IPV[46]_/)
    return
  split("", f)
  for (i = 1; i <= NF; i++) {
    split($i, pair, "=")
    f[pair[1]] = pair[2]
    # Keep entire tuple fields, including embedded "=" in ports and translations.
    if (delta && pair[1] !~ /^(packets|bytes|addr|info1)$/)
      flow = flow "|" $i
  }
  if (f["info1"] !~ /^0x[0-9a-f]+$/ || f["info2"] !~ /^0x[0-9a-f]+$/ ||
      f["ppe"] !~ /^[012]$/ || f["index"] !~ /^[0-9]+$/ ||
      f["type"] !~ /^IPV[46]_[A-Z0-9_]+$/)
    return

  # NETSYS_V3 hnat_bind_info_blk and hnat_info_blk2.
  info = hex(f["info1"])
  packets = f["packets"] ~ /^[0-9]+$/ ? f["packets"] : "-"
  bytes = f["bytes"] ~ /^[0-9]+$/ ? f["bytes"] : "-"
  if (delta) {
    if (packets == "-" || bytes == "-" || !("SIP" in f))
      return
    key = f["ppe"] SUBSEP f["index"]
    # The low byte of info1 is a hardware timestamp.
    flow = flow "|" sprintf("%.0f", int(info / 256))
    if (first) {
      previous[key] = flow
      pkts[key] = packets
      octets[key] = bytes
      return
    }
    if (!(key in previous) || previous[key] != flow)
      return
    packets -= pkts[key]
    bytes -= octets[key]
    if (packets <= 0 || bytes <= 0)
      return
    packets = sprintf("%.0f", packets)
    bytes = sprintf("%.0f", bytes)
  }
  src = int(info / 256) % 16
  dst = int(hex(f["info2"]) / 512) % 16
  layers = int(info / 16384) % 8
  ppp = int(info / 131072) % 2
  out = label(dst)
  if (dst == 15 && layers >= 1 && layers <= 2 && f["sp_tag"] == "0x0081") {
    vid = f["vlan1"] % 4096
    if (vid >= 3076 && vid <= 3080)
      out = vid == 3080 ? "sfp" : "lan" (vid - 3073)
  } else if (dst == 1 && layers && f["sp_tag"] ~ /^0x[0-9a-f]+$/) {
    mask = int(hex(f["sp_tag"]) / 256)
    if (mask == 4 || mask == 8)
      out = mask == 4 ? "lan1" : "lan2"
  }
  input = ingress(src, f["ka_dsa_port"])
  if (!ports) {
    print f["ppe"], f["index"], f["type"], input, out, layers, ppp, packets, bytes
  } else if (dst == 2 && (src == 1 || src == 15)) {
    # Keep counters without an observed DSA port on the shared GMAC.
    sub(/^GDMA[13]\//, "", input)
    up_pkts[input] += packets
    up_bytes[input] += bytes
  } else if (src == 2 && (dst == 1 || dst == 15)) {
    down_pkts[out] += packets
    down_bytes[out] += bytes
  }
}

{ record(0) }

END {
  if (nports) {
    print "port sampled_up_packets sampled_up_bytes down_packets down_bytes"
    for (i = 1; i <= nports; i++) {
      name = names[i]
      printf "%s %.0f %.0f %.0f %.0f\n", name, up_pkts[name], up_bytes[name], down_pkts[name], down_bytes[name]
    }
  }
}
