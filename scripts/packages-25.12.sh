#!/usr/bin/env bash
set -euo pipefail

cd "${1:?usage: packages-25.12.sh SOURCE_DIR OFFICIAL_COMMIT}"
official=${2:?Pass the reviewed ImmortalWrt commit}
packages=(package/libs/openssl package/network/services/{dnsmasq,dropbear}
  package/base-files/files/{sbin/sysupgrade,etc/uci-defaults/11_network-migrate-bridges})

# Replace only clean vendor packages. Reject unexpected patches, including ignored files.
changes=$(git status --porcelain --ignored -- "${packages[@]}")
if [[ -n $changes ]]; then
  echo 'Expected clean vendor package directories' >&2
  exit 1
fi

# Tree IDs cover the recipes, source hashes, integration files and complete patch series.
check_object() {
  if [[ $(git rev-parse "$official:$1") != "$2" ]]; then
    echo "Unreviewed Git object at $official:$1" >&2
    exit 1
  fi
}
check_object package/libs/openssl bd6e62223b463aeacd6aea4a94d36c2922f6f5fc
check_object package/network/services/dnsmasq 6238564685c708dc77018e40b27a801e0c3eee47
check_object package/network/services/dropbear a3bc5350f2824721b4d7f7e5871dc7d94752ec12
check_object package/base-files/files/sbin/sysupgrade c9ce5a3f535c7b49f416f29e3f9a8ac7c6b35a02
check_object package/base-files/files/etc/uci-defaults/11_network-migrate-bridges 9584c02526bfb0c4ff6506c1415303093896b355

git restore --source="$official" --staged --worktree -- "${packages[@]}"
git diff --exit-code --stat "$official" -- "${packages[@]}"
