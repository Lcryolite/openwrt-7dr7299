#!/usr/bin/env bash
set -euo pipefail

project=$(cd "$(dirname "$0")/.." && pwd)
cd "${1:?usage: packages-25.12.sh SOURCE_DIR OFFICIAL_COMMIT}"
official=${2:?Pass the reviewed ImmortalWrt commit}
hostapd=package/network/services/hostapd
packages=()

# Tree IDs cover the recipes, source hashes, integration files and complete patch series.
check_object() {
  if [[ $(git rev-parse "$official:$1") != "$2" ]]; then
    echo "Unreviewed Git object at $official:$1" >&2
    exit 1
  fi
  packages+=("$1")
}
check_object package/libs/libpcap 6f93f4b70b24e59b8aec7b8a878d9f4778847dfc
check_object package/libs/mbedtls 8c6072588c57740dd026180197a8e68625fc24d8
check_object package/libs/openssl bd6e62223b463aeacd6aea4a94d36c2922f6f5fc
check_object package/libs/uclient 7466997dd24e5bde2ce4ba2a368b42880caef66d
check_object package/libs/ustream-ssl ccc43adca1e9e51fa344a3ab9ea06d7812f15446
check_object package/libs/zlib 141afb17b37d7bd600d65cc85a2917f349d7141b
check_object package/network/ipv6/odhcp6c f6619cf7c7aace962277fcabc03c12b3eeb3c6dc
check_object package/network/services/dnsmasq 6238564685c708dc77018e40b27a801e0c3eee47
check_object package/network/services/dropbear a3bc5350f2824721b4d7f7e5871dc7d94752ec12
check_object package/network/services/odhcpd 3cea0d13d4a05b73ddacf99e4ae4cb9ce63c793e
check_object package/network/services/uhttpd 0b673b21e1f69efcae1ef015285f91aeb12f47fe
check_object package/system/ca-certificates db706b429807490a2e6c4271ab18228c18d0eb55
check_object package/system/procd e5c2d15d86d5bc3d41ab45168aa028bbf65d5645
check_object package/utils/busybox d144bd88e1354c9d2b6c530213b6735df0bd1405
check_object package/utils/ucode 7f59f29c6ee1861b515378424871aac3e034a886
check_object package/base-files/files/sbin/sysupgrade c9ce5a3f535c7b49f416f29e3f9a8ac7c6b35a02
check_object package/base-files/files/etc/uci-defaults/11_network-migrate-bridges 9584c02526bfb0c4ff6506c1415303093896b355

# Keep the MTK nl80211, FT and MLO integration and both AP-MLD cache fixes.
# Take the official VLAN, PMKSA, SAE, mesh, RADIUS and FT fixes individually.
check_object "$hostapd/patches/008-VLAN-step-the-station-s-own-group-state-machine.patch" 4ea001c4471c6eeecb2d912a0fe449fe47b09543
check_object "$hostapd/patches/040-Require-network_ctx-and-AKMP-match-for-accepting-PMK.patch" 3c05eaf121df939f3c9206e879695f40d60ac51a
check_object "$hostapd/patches/041-SAE-Fix-crash-due-to-NULL-pointer-dereference-in-H2E.patch" 1b67bb5d620810bd4b981eab73544ff2de5e78b4
check_object "$hostapd/patches/042-mesh-Reject-AMPE-MIC-element-with-length-AES_BLOCK_S.patch" 819c134eff873a581f7ec97abcb3ec09ac2b9353
check_object "$hostapd/patches/043-RADIUS-Fix-Message-Authenticator-attribute-validatio.patch" b393507fba704eb1ce405f6eefa19f3e2176509c
check_object "$hostapd/patches/927-FT-use-the-VLAN-ID-of-the-PSK-with-ft_psk_generate_local.patch" babbccc4416aa2449a36ff77bc46978960222cbb
# Drop the vendor revert of post-authorization association pruning.
packages+=("$hostapd/patches/050-Fix-OpenWrt-13156.patch")

# Reject unexpected changes, including ignored files, before replacing anything.
changes=$(git status --porcelain --ignored -- "${packages[@]}" "$hostapd" \
  package/mtk/applications/{hnat-detect,mtwifi-cfg-ucode})
if [[ -n $changes ]]; then
  echo 'Expected clean vendor package directories' >&2
  exit 1
fi
grep -Fxq 'PKG_RELEASE:=7' "$hostapd/Makefile"
git restore --source="$official" --staged --worktree -- "${packages[@]}"
git diff --exit-code --stat "$official" -- "${packages[@]}"
sed -i 's/^PKG_RELEASE:=7$/PKG_RELEASE:=11/' "$hostapd/Makefile"
patch -f -F0 -p1 < "$project/patches/25.12/001-hnat-detect-filter-rtl8-4-endpoints.patch"
patch -f -F0 -p1 < "$project/patches/25.12/002-mtwifi-enable-ht40-coexistence-by-default.patch"
