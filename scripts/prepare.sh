#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../immortalwrt"
if [[ -e feeds/packages || -e files/usr/bin/oxidns ]]; then
  echo "Use a fresh checkout to prepare feeds and OxiDNS." >&2
  exit 1
fi
./scripts/feeds update -a
mv feeds/packages/lang/golang feeds/golang-original
cp -a ../scripts/6.6/golang1.26 feeds/packages/lang/golang
./scripts/feeds update -i packages
./scripts/feeds install -a

archive=$(mktemp)
trap 'rm -f "$archive"' EXIT
curl -fLsS --retry 3 -o "$archive" \
  https://github.com/svenshi/oxidns/releases/download/v1.7.1/oxidns-aarch64-unknown-linux-musl.tar.gz
echo "2e58721f840c3a4f1b92ed953857f14a65d2e825f8072917c262f7e34e2f21bd  $archive" | sha256sum -c -
mkdir -p files/usr/bin files/usr/share/oxidns
tar -xzf "$archive" -C files/usr/bin oxidns
tar -xzf "$archive" -C files/usr/share/oxidns webui
test -x files/usr/bin/oxidns
