# Decode MT7988 BIND entries from /sys/kernel/debug/hnat/all_entry.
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
  routed = downloads || wan
  if ((routed && (ports || cross || pairs)) || (downloads && wan) ||
      (ports && (cross || pairs)) || (cross && pairs)) {
    print "Select only one of ports, cross, pairs, downloads or wan" > "/dev/stderr"
    exit 2
  }
  # Routed and cross-switch totals must also reject non-BIND duplicates.
  all_states = routed || cross
  if (pairs)
    cross = 1
  if ((ports || cross || routed) && !delta) {
    print "Flow deltas require -v interval=1..60 or two snapshots" > "/dev/stderr"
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
  if (ports || cross)
    nports = split("lan1 lan2 lan3 lan4 lan5 lan6 sfp" (ports ? " GDMA1 GDMA3" : ""), names, " ")
  else if (downloads)
    print "ppe slot type prot ingress egress port delta_packets delta_bytes customer_vid"
  else if (wan)
    print "down_port type prot up_sample up_ppe up_slot down_ppe down_slot up_packets up_bytes down_packets down_bytes"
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

# The driver prints IPv6 addresses as four zero-padded 32-bit words.
function endpoint(value, kind, v6,    field, word, i) {
  if (split(value, field, "[(]" kind "=") != 2 || field[2] !~ /^[0-9]+[)]$/ ||
      field[2] + 0 > 65535 || split(field[1], word, v6 ? ":" : "[.]") != 4)
    return 0
  for (i = 1; i <= 4; i++) {
    if ((v6 && (length(word[i]) != 8 || word[i] !~ /^[0-9a-f]+$/)) ||
        (!v6 && (word[i] !~ /^(0|[1-9][0-9]*)$/ || word[i] + 0 > 255)))
      return 0
  }
  return v6 ? word[1] !~ /^ff/ : word[1] + 0 < 224
}

function lan_source(src) {
  return (src == 1 && f["ppe"] == 0) || (src == 15 && f["ppe"] == 2)
}

function mxl_tag(dst) {
  return dst == 15 && f["sp_tag"] ~ /^0x0081$/ && f["vlan1"] ~ /^(307[6-9]|3080)$/
}

function directed_tag(dst, vpm) {
  return (!vpm && mxl_tag(dst)) ||
         (dst == 1 && vpm && f["sp_tag"] ~ /^0x0[48]00$/ && f["vlan1"] ~ /^0$/)
}

# Return a routed flow key in upload order. Only the download action
# identifies a user port. A single tag carries no customer VID.
function routed_id(info, action, src, dst, layers, tuple, macs,    v6, vpm, sides, ip, mac, i, id) {
  if (f["type"] !~ /^(IPV4_HNAPT|IPV6_5T_ROUTE)$/ || f["prot"] !~ /^(6|17)$/)
    return ""
  if (downloads && layers == 2) {
    if (f["vlan2"] !~ /^[1-9][0-9]*$/ || f["vlan2"] > 3071)
      return ""
  } else if (layers != (src == 2 ? 1 : 0) || f["vlan2"] !~ /^0$/)
    return ""
  v6 = f["type"] == "IPV6_5T_ROUTE"
  vpm = int(info / 262144) % 2
  if (src == 2) {
    if (f["ppe"] != 1 || "ka_dsa_port" in f || (downloads && dst != 15) || !directed_tag(dst, vpm))
      return ""
  } else if (!wan || !lan_source(src) || dst != 2 || vpm || f["vlan1"] !~ /^0$/ ||
             f["sp_tag"] != (v6 ? "0x86dd" : "0x0800"))
    return ""
  # Require TTL without tunnel removal, then check pkt_type, BIND, udp and sta
  # against the text fields. Exclude multicast and WDMA.
  if (int(info / 2097152) % 4 != 2 ||
      int(info / 8388608) != 64 + (v6 ? 5 : 0) + (f["prot"] == 17 ? 128 : 0) ||
      int(info / 4096) % 2 || int(action / 8192) % 2 || int(action / 524288) % 2 ||
      f["dscp"] !~ /^[0-9]+$/ || f["dscp"] != int(action / 16777216))
    return ""
  if (split(macs, mac, "->dmac=") != 2 || split(tuple, sides, "=>NSIP=") != (v6 ? 1 : 2))
    return ""
  for (i = 1; i <= 2; i++) {
    if (length(mac[i]) != 17 || mac[i] !~ /^[0-9a-f][02468ace](:[0-9a-f][0-9a-f])+$/ ||
        mac[i] == "00:00:00:00:00:00")
      return ""
  }
  for (i = 1; i <= (v6 ? 1 : 2); i++) {
    if (split(sides[i], ip, i == 1 ? "->DIP=" : "->NDIP=") != 2 ||
        !endpoint(ip[1], "sp", v6) || !endpoint(ip[2], "dp", v6))
      return ""
    # IPv4 reply tuples reverse both endpoints and the pre/post-NAT order.
    if (wan) {
      sub(/\(sp=/, "(", ip[1])
      sub(/\(dp=/, "(", ip[2])
      id = (src == 2 ? ip[2] SUBSEP ip[1] SUBSEP id : id ip[1] SUBSEP ip[2] SUBSEP)
    }
  }
  return f["type"] SUBSEP f["prot"] SUBSEP id
}

# Match only unchanged five-tuples with one directed egress tag. NETSYS_V3
# sets info1.vpm for MTK special tags and clears info1.ttl for bridging.
function cross_flow(info, action, src, dst, tuple,    sides) {
  if (f["type"] !~ /^(IPV4_HNAPT|IPV6_5T_ROUTE)$/ || f["prot"] !~ /^(6|17)$/ ||
      int(info / 4194304) % 2 || int(info / 4096) % 2 || int(action / 8192) % 2 ||
      f["vlan2"] != "0")
    return 0
  if (f["type"] == "IPV4_HNAPT") {
    if (split(tuple, sides, "=>NSIP=") != 2 ||
        !sub(/->NDIP=/, "->DIP=", sides[2]) || sides[1] != sides[2])
      return 0
  }
  return lan_source(src) && src != dst && directed_tag(dst, int(info / 262144) % 2)
}

# Match reversed endpoints locally. Egress tags identify the two ports.
# Sampled ingress may corroborate a match but never supplies the flow key.
function pair_flow(src, out, input, tuple, macs, packets, bytes,    ip, mac, a, b, id) {
  sub(/=>NSIP=.*/, "", tuple)
  if (split(tuple, ip, "->DIP=") != 2 || split(macs, mac, "->dmac=") != 2 ||
      !sub(/\(sp=/, "(", ip[1]) || !sub(/\(dp=/, "(", ip[2]))
    return
  a = ip[1] "/" mac[1]
  b = ip[2] "/" mac[2]
  id = f["type"] SUBSEP f["prot"] SUBSEP (src == 1 ? a SUBSEP b : b SUBSEP a)
  if (++directions[id, src] > 1)
    return
  family[id] = f["type"]
  proto[id] = f["prot"]
  target[id, src] = out
  sample[id, src] = input
  counts[id, src] = packets " " bytes
}

# Reject every slot named by conflicting PPE/index fields, in either order.
function reject_slots(first,    i, p, tables) {
  for (i = 1; i <= NF; i++)
    if ($i ~ /^ppe=[012]$/)
      tables[substr($i, 5)] = 1
  for (i = 1; i <= NF; i++)
    if ($i ~ /^index=[0-9]+$/)
      for (p in tables)
        seen[first, p, substr($i, 7)] = 2
}

function unique_slot(key) {
  return seen[1, key] == 1 && seen[0, key] == 1 && !(key in ambiguous)
}

function record(first,    i, key, flow, packets, bytes, input, tuple, macs, action, n, malformed, id, original) {
  if ((downloads && $0 !~ /(^|[|])ppe=1([|]|$)/) || (!all_states && $0 !~ /[|]state=BIND[|]type=IPV[46]_/))
    return
  split("", f)
  for (i = 1; i <= NF; i++) {
    n = split($i, pair, "=")
    if ((all_states || ports) && pair[1] in f) {
      reject_slots(first)
      return
    }
    if (routed && ((n != 2 && pair[1] !~ /^(SIP|smac)$/) ||
        pair[1] !~ /^(packets|bytes|ka_dsa_port|addr|ppe|index|state|type|prot|SIP|smac|sp_tag|info1|info2|vlan1|vlan2|dscp)$/))
      malformed = 1
    f[pair[1]] = pair[2]
    if ((cross || routed) && pair[1] == "SIP")
      tuple = substr($i, 5)
    if ((pairs || routed) && pair[1] == "smac")
      macs = substr($i, 6)
    # Keep entire tuple fields, including embedded "=" in ports and translations.
    if (delta && pair[1] !~ /^(packets|bytes|addr|info1)$/ && !((cross || wan) && pair[1] == "ka_dsa_port"))
      flow = flow "|" $i
  }
  key = f["ppe"] SUBSEP f["index"]
  if (all_states || ports) {
    if (f["ppe"] !~ /^[012]$/ || f["index"] !~ /^(0|[1-9][0-9]*)$/ || f["index"] >= 32767)
      return
    # Count even unusable records so a repeated slot invalidates the sample.
    if (++seen[first, key] > 1 || malformed || f["state"] != "BIND" ||
        length(f["info1"]) > 10 || length(f["info2"]) > 10 ||
        f["packets"] > 9007199254740991 || f["bytes"] > 9007199254740991)
      return
  }
  if (f["info1"] !~ /^0x[0-9a-f]+$/ || f["info2"] !~ /^0x[0-9a-f]+$/ ||
      f["ppe"] !~ /^[012]$/ || f["index"] !~ /^[0-9]+$/ ||
      f["type"] !~ /^IPV[46]_[A-Z0-9_]+$/)
    return

  # NETSYS_V3 hnat_bind_info_blk and hnat_info_blk2.
  info = hex(f["info1"])
  action = hex(f["info2"])
  src = int(info / 256) % 16
  dst = int(action / 512) % 16
  layers = int(info / 16384) % 8
  ppp = int(info / 131072) % 2
  if (cross && (layers != 1 || ppp || !cross_flow(info, action, src, dst, tuple)))
    return
  if (routed) {
    if (ppp || (id = routed_id(info, action, src, dst, layers, tuple, macs)) == "")
      return
    if (wan) {
      # Competing slots for one original five-tuple make the direction ambiguous.
      original = first SUBSEP (src == 2) SUBSEP f["type"] SUBSEP f["prot"] SUBSEP tuple
      sub(/=>NSIP=.*/, "", original)
      if (original in owner) {
        ambiguous[owner[original]] = 1
        return
      }
      owner[original] = key
    }
  }
  packets = f["packets"] ~ /^[0-9]+$/ ? f["packets"] : "-"
  bytes = f["bytes"] ~ /^[0-9]+$/ ? f["bytes"] : "-"
  if (delta) {
    if (packets == "-" || bytes == "-" || !("SIP" in f))
      return
    # The low byte of info1 is a hardware timestamp.
    flow = flow "|" sprintf("%.0f", int(info / 256))
    if (first) {
      previous[key] = flow
      if (pairs || wan)
        previous_sample[key] = ingress(src, f["ka_dsa_port"])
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
  out = label(dst)
  if (layers >= 1 && layers <= 2 && mxl_tag(dst))
    out = f["vlan1"] == 3080 ? "sfp" : "lan" (f["vlan1"] - 3073)
  else if (dst == 1 && layers && f["sp_tag"] ~ /^0x0[48]0[012]$/)
    out = f["sp_tag"] ~ /^0x04/ ? "lan1" : "lan2"
  input = ingress(src, f["ka_dsa_port"])
  if ((pairs || wan) && previous_sample[key] != input)
    input = ""
  if (downloads) {
    rows[key] = "1 " f["index"] " " f["type"] " " f["prot"] " GDMA2 GDMA3 " out " " \
                packets " " bytes " " (layers == 2 ? f["vlan2"] : "-")
  } else if (wan) {
    if (src == 2) {
      down[id] = key
      target[key] = out
      family[key] = f["type"] " " f["prot"]
    } else {
      up[id] = key
      sample[key] = input
    }
    gmac[key] = (src == 2 ? dst : src)
    location[key] = f["ppe"] " " f["index"]
    counts[key] = packets " " bytes
  } else if (pairs) {
    pair_flow(src, out, input, tuple, macs, packets, bytes)
  } else if (cross || (ports && src == 2 && f["ppe"] == 1 && out ~ /^(lan[1-6]|sfp)$/)) {
    target[key] = out
    pkts[key] = packets
    octets[key] = bytes
  } else if (!ports) {
    print f["ppe"], f["index"], f["type"], input, out, layers, ppp, packets, bytes
  } else if (dst == 2 && lan_source(src)) {
    # Keep counters without an observed DSA port on the shared GMAC.
    sub(/^GDMA[13]\//, "", input)
    sampled[key] = input
    pkts[key] = packets
    octets[key] = bytes
  }
}

{ record(0) }

END {
  # Wait for the complete second sample before crediting any slot.
  if (nports && !pairs)
    for (slot in target)
      if (unique_slot(slot)) {
        down_pkts[target[slot]] += pkts[slot]
        down_bytes[target[slot]] += octets[slot]
      }
  if (downloads) {
    for (slot in rows)
      if (unique_slot(slot))
        print rows[slot]
  } else if (wan) {
    for (id in down) {
      if (!(id in up))
        continue
      u = up[id]
      d = down[id]
      if (gmac[u] != gmac[d] || !unique_slot(u) || !unique_slot(d))
        continue
      ok = (sample[u] == label(gmac[u]) "/" target[d])
      print target[d], family[d], (ok ? "consistent" : "inconclusive"), location[u], location[d], counts[u], counts[d]
    }
  } else if (pairs && nports) {
    print "native rtl type prot samples to_rtl_packets to_rtl_bytes to_native_packets to_native_bytes"
    for (id in family) {
      if (directions[id, 1] != 1 || directions[id, 15] != 1)
        continue
      native = target[id, 15]
      rtl = target[id, 1]
      ok = (sample[id, 1] == "GDMA1/" native && sample[id, 15] == "GDMA3/" rtl)
      print native, rtl, family[id], proto[id], (ok ? "consistent" : "inconclusive"), counts[id, 1], counts[id, 15]
    }
  } else if (cross && nports) {
    print "ingress egress port delta_packets delta_bytes"
    for (i = 1; i <= nports; i++) {
      name = names[i]
      printf "%s %s %.0f %.0f\n", (i <= 2 ? "GDMA3 GDMA1" : "GDMA1 GDMA3"), name, down_pkts[name], down_bytes[name]
    }
  } else if (nports) {
    for (slot in sampled)
      if (unique_slot(slot)) {
        up_pkts[sampled[slot]] += pkts[slot]
        up_bytes[sampled[slot]] += octets[slot]
      }
    print "port sampled_up_packets sampled_up_bytes down_packets down_bytes"
    for (i = 1; i <= nports; i++) {
      name = names[i]
      printf "%s %.0f %.0f %.0f %.0f\n", name, up_pkts[name], up_bytes[name], down_pkts[name], down_bytes[name]
    }
  }
}
