#!/usr/bin/env bash
set -euo pipefail

project=$(cd "$(dirname "$0")/.." && pwd)
mkdir "${1:?Pass a new build directory}"
cd "$1"
base=$(sed -n 's/^BASE = "\([0-9a-f]*\)"$/\1/p' "$project/scripts/stage-25.12.py")
[[ $base =~ ^[0-9a-f]{40}$ ]]
git init -q
git fetch --depth=1 https://github.com/chasey-dev/immortalwrt-mt798x-rebase.git "$base"
git checkout -q --detach FETCH_HEAD
[[ $(git rev-parse HEAD) == "$base" ]]
python3 "$project/scripts/stage-25.12.py" "$PWD" .git/board
cp -R .git/board/. .
official=$(sed -n 's/^official=//p' "$project/configs/review-25.12.conf")
[[ $official =~ ^[0-9a-f]{40}$ ]]
bash "$project/scripts/kernel-25.12.sh" "$PWD" "$official"
bash "$project/scripts/packages-25.12.sh" "$PWD" "$official"
cp "$project/configs/feeds-25.12.conf" feeds.conf
./scripts/feeds update -a || ./scripts/feeds update -a
./scripts/feeds install -a
bash "$project/scripts/profile-25.12.sh" "$PWD"
