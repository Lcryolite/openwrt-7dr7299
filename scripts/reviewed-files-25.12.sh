#!/usr/bin/env bash
set -euo pipefail

# Run at the source root. Include file names so added and removed patches change the list.
export LC_ALL=C
find package/firmware/linux-firmware/{Makefile,mediatek.mk,misc.mk} \
  package/libs/{libpcap,mbedtls,openssl,uclient,ustream-ssl,zlib} \
  package/network/ipv6/odhcp6c package/network/services/{dnsmasq,dropbear,odhcpd,ppp,uhttpd} \
  package/system/{apk,ca-certificates,procd} package/utils/{busybox,ucode} \
  package/base-files/files/{sbin/sysupgrade,etc/uci-defaults/11_network-migrate-bridges} \
  package/kernel/mac80211/patches/build/310-backports-handle-sk_requests_wifi_status-upstream-backport.patch \
  package/network/services/hostapd/patches/{008-VLAN,040,041,042,043,927}-*.patch \
  target/linux/generic/{backport-6.12/625-*,pending-6.12/{150-,151-,736-06-}*}.patch \
  -type f -print0 | sort -z | xargs -0 sha256sum
