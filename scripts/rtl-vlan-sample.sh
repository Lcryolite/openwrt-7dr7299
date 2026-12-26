#!/bin/sh
# Capture one TL-7DR7299 snapshot for rtl-vlan-check.awk.
set -eu

invalid() {
  printf 'INCONCLUSIVE cannot get unique, valid counters on %s\n' "$port" >&2
  exit 2
}

counter_ok() {
  case "$1" in ''|*[!0-9]*) return 1 ;; esac
  # Match the checker's exact integer range.
  [ "${#1}" -le 16 ] && [ "$1" -le 9007199254740991 ]
}

snapshot=
for port in lan3 lan4 lan5 lan6 sfp eth2; do
  if [ "$port" = eth2 ]; then
    dir=/sys/class/net/eth2/statistics
    rx=$(cat "$dir/rx_packets") || invalid
    tx=$(cat "$dir/tx_packets") || invalid
  else
    stats=$(ethtool -S "$port") || invalid
    rx= tx=
    while read -r key value; do
      case "$key" in
        ifInUcastPkts:)
          [ -z "$rx" ] && [ -n "$value" ] || invalid
          rx=$value ;;
        ifOutUcastPkts:)
          [ -z "$tx" ] && [ -n "$value" ] || invalid
          tx=$value ;;
      esac
    done <<EOF
$stats
EOF
  fi
  counter_ok "$rx" && counter_ok "$tx" || invalid
  snapshot="${snapshot}$port $rx $tx
"
done
printf '%s' "$snapshot"
