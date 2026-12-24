#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../immortalwrt"
seed=../configs/tl-7dr7299-v1.clean.config
if [[ -d files && -n "$(find files -mindepth 1 -print -quit)" ]]; then
  echo "Clean builds require a checkout without a files/ overlay." >&2
  exit 1
fi

case "${1:-}" in
  configure)
    cat defconfig/mt7988_mt7992.config "$seed" > .config
    make defconfig
    while read -r line; do
      if [[ $line == CONFIG_*=y ]] && ! grep -Fqx "$line" .config; then
        echo "Missing clean build requirement: $line" >&2
        exit 1
      fi
    done < "$seed"
    packages=$(sed -n 's/^CONFIG_PACKAGE_\(.*\)=[ym]$/\1/p' .config)
    ;;
  verify)
    packages=$(cut -d ' ' -f1 "${2:?Expected image manifest}")
    grep -Fxq 'luci-theme-bootstrap' <<< "$packages"
    ;;
  *) echo "Usage: $0 configure | verify MANIFEST" >&2; exit 2 ;;
esac

if grep -Fxf <(sed -n 's/^# CONFIG_PACKAGE_\(.*\) is not set$/\1/p' "$seed") <<< "$packages"; then
  echo "Excluded packages detected in clean build." >&2
  exit 1
fi
echo "Clean build checks passed."
