"""Compare the published 25.12 pins without running code from the baseline."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys

SHA = r"[0-9a-f]{40}"
STAGE = "scripts/stage-25.12.py"
PINS = "configs/review-25.12.conf"
OFFICIAL = "immortalwrt/immortalwrt"
RELEASE = "openwrt-25.12"
LEDE = "coolsnowwolf/lede"
KERNEL = "https://cdn.kernel.org/pub/linux/kernel/v6.x/"
# Name, repository, branch, pin file and pattern, optional path to compare.
SOURCES = [
    ("Linux 6.12", None, None, "scripts/kernel-25.12.sh", r"LINUX_VERSION-6\.12 = \.(\d+)", None),
    ("ImmortalWrt packages", OFFICIAL, RELEASE, PINS, f"official=({SHA})", "package"),
    ("ImmortalWrt kernel", OFFICIAL, RELEASE, PINS, f"official=({SHA})", "target/linux"),
    ("Wi-Fi 7", "chasey-dev/immortalwrt-mt798x-rebase", "25.12-dev-wifi7", STAGE, f'BASE = "({SHA})"', None),
    ("Board", LEDE, "master", STAGE, f'BOARD = f"{{LEDE}}/({SHA})"', "target/linux/mediatek"),
    ("Switch", LEDE, "master", STAGE, f'SWITCH = f"{{LEDE}}/({SHA})"', "package/kernel/rtl837x-dsa"),
    ("PCS", "FROZENJJ/openwrt-7dr7299", "HEAD", STAGE, f'PCS = "FROZENJJ/openwrt-7dr7299/({SHA})"',
     "patches/6.12/rtl837x-phylink-get-state.patch"),
    ("RTL837x", "airjinkela/rtl837x-dsa-driver", "HEAD", PINS, f"rtl837x=({SHA})", None),
    ("RTL8261D", "RuijieNetworksCommunity/rtl8261-phy-driver", "HEAD",
     "immortalwrt/package/kernel/rtl8261d/Makefile", f"PKG_SOURCE_VERSION:=({SHA})", None),
]
for feed in ("luci", "packages"):
    SOURCES.append(("LuCI" if feed == "luci" else "Packages", f"immortalwrt/{feed}", RELEASE,
                    "configs/feeds-25.12.conf",
                    rf"src-git {feed} https://github\.com/immortalwrt/{feed}\.git\^({SHA})", None))


def pin(file, pattern):
    root = Path("baseline").resolve()
    source = (root / file).resolve()
    if not source.is_relative_to(root):
        raise ValueError("pin outside baseline")
    data = source.read_text(encoding="utf-8")
    matches = re.findall(f"^{pattern}$", data, re.M)
    if len(matches) != 1:
        raise ValueError("missing or ambiguous pin")
    return matches[0]


def fetch(url):
    result = subprocess.run(
        ["curl", "-q", "-fs", "--max-time", "10", "--retry", "1", "--retry-max-time", "12",
         "--max-filesize", "1048576", url], stdout=subprocess.PIPE,
    )
    if result.returncode:
        raise OSError(f"curl exit {result.returncode}")
    return json.loads(result.stdout)


def commit(repo, ref, path=None):
    url = f"https://api.github.com/repos/{repo}/commits?per_page=1"
    if ref != "HEAD":
        url += f"&sha={ref}"
    if path:
        url += f"&path={path}"
    sha = fetch(url)[0]["sha"]
    if not re.fullmatch(SHA, sha):
        raise ValueError("invalid commit")
    return sha


def observe(scenario, reviewed, repo, branch, path):
    if scenario != "live":
        if not repo and scenario == "unavailable":
            raise OSError("simulated unavailable upstream")
        if not repo and scenario == "update":
            return "6.12." + str(int(reviewed.split(".")[-1]) + 1), True
        return reviewed, False

    if not repo:
        releases = fetch("https://www.kernel.org/releases.json")["releases"]
        latest = max(int(m[1]) for release in releases
                     if (m := re.fullmatch(r"6\.12\.(\d+)", release["version"])))
        observed = f"6.12.{latest}"
        return observed, observed != reviewed

    observed = commit(repo, branch)
    changed = observed != reviewed
    if path and changed:
        changed = commit(repo, reviewed, path) != commit(repo, observed, path)
    return observed, changed


def main():
    scenario = os.environ["SCENARIO"]
    baseline = os.environ["BASELINE"]
    print("# 25.12 upstream review")
    print(f"\nChecked {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    if scenario not in ("live", "update", "identical", "unavailable"):
        sys.exit("Invalid scenario")
    if scenario != "live":
        print(f"\n**Simulation: {scenario}. No live sources checked.**")
    if not re.fullmatch(SHA, baseline) or not Path("baseline", PINS).is_file():
        print("\nIncomplete: 25.12 baseline or review pins unavailable.")
        return 1
    print(f"\nBaseline: 25.12 at `{baseline}`")
    print("\nRevision changes require human review. They do not establish missing fixes or security impact.")
    print("For scoped rows, status compares the latest commit touching the path at each revision.")
    print("\nComponent | Reviewed | Observed | Status")
    print("---|---|---|---")
    changed = incomplete = False
    for name, repo, branch, file, pattern, path in SOURCES:
        if repo:
            name += f" ({repo} @ {branch})"
            if path:
                name += f" `{path}`"
        reviewed = "—"
        try:
            reviewed = pin(file, pattern)
            if not repo:
                reviewed = "6.12." + reviewed
            observed, drift = observe(scenario, reviewed, repo, branch, path)
        except (OSError, ValueError, IndexError, KeyError, TypeError, RecursionError) as exc:
            incomplete = True
            if reviewed == "—":
                reason = f"missing or invalid baseline pin in {file}"
            elif isinstance(exc, OSError):
                reason = str(exc)
            else:
                reason = "invalid or empty upstream response"
            print(f"{name} | {reviewed} | — | Incomplete: {reason}")
            continue
        if repo:
            url = f"https://github.com/{repo}"
            link = f"{url}/compare/{reviewed}...{observed}" if reviewed != observed else f"{url}/commit/{observed}"
        else:
            link = KERNEL + "ChangeLog-" + observed
        changed |= drift
        status = "Needs review" if drift else "Unchanged"
        print(f"{name} | {reviewed} | [{observed}]({link}) | {status}")
    if incomplete:
        print("\nIncomplete: one or more required checks failed.")
        return 1
    print("\nChanges detected" if changed else "\nNo changes")


if __name__ == "__main__":
    sys.exit(main())
