#!/usr/bin/env bash
set -euo pipefail

project=$(cd "$(dirname "$0")/.." && pwd)
seed=$project/configs/tl-7dr7299-v1.25.12.config
cd "${1:?Expected a prepared 25.12 source tree}"
profile=defconfig/low-mem-512m/mt7988-mt7992-be7200.config
radio=package/mtk/applications/mtwifi-cfg-ucode/files/lib/wifi/mtwifi.uc

# The vendor hotplug handler brings up new, unencrypted networks immediately.
# Disable only newly generated radios. Existing UCI settings take precedence.
if ! grep -Fqx '        "disabled": "1",' "$radio"; then
  sed -i '/^        "type": "mtwifi",$/a\        "disabled": "1",' "$radio"
fi
grep -A1 -Fx '        "type": "mtwifi",' "$radio" | grep -Fxq '        "disabled": "1",'

# Take only the SDK sections. The stock profile targets multiple other boards.
awk '
  /^# +MTK SDK KMODS +#/ { sdk = 1 }
  sdk && /^(CONFIG_|# CONFIG_)/ {
    key = $0
    sub(/^# /, "", key)
    sub(/[= ].*$/, "", key)
    if (!(key in settings)) order[++n] = key
    settings[key] = $0
  }
  END {
    if (!sdk) { print "Missing MTK SDK profile" > "/dev/stderr"; exit 1 }
    for (i = 1; i <= n; i++) print settings[order[i]]
  }
' "$profile" "$seed" > .config

make defconfig
awk '
  NR == FNR {
    if (/^CONFIG_/) required[$0] = 1
    if (/^# CONFIG_.* is not set$/) excluded[$2] = 1
    next
  }
  /^CONFIG_/ {
    delete required[$0]
    split($0, fields, "=")
    if (fields[1] in excluded) { print "Excluded setting:", $0; failed = 1 }
  }
  END {
    for (line in required) { print "Missing setting:", line; failed = 1 }
    exit failed
  }
' "$seed" .config
echo "Clean 25.12 profile checks passed."
