"""Compare the published 25.12 pins without running code from the baseline."""

from datetime import datetime, timezone
from functools import cache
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
         "--max-filesize", "1048576", "--write-out", "%{http_code}", url], stdout=subprocess.PIPE,
    )
    body, status = result.stdout[:-3], result.stdout[-3:]
    if result.returncode == 22 and re.fullmatch(rb"[45][0-9]{2}", status):
        raise OSError(f"HTTP {int(status)}")
    if result.returncode:
        raise OSError(f"curl exit {result.returncode}")
    return json.loads(body)


@cache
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


def linux_version(scenario, reviewed):
    if scenario == "live":
        releases = fetch("https://www.kernel.org/releases.json")["releases"]
    elif scenario == "unavailable":
        raise OSError("simulated unavailable upstream")
    else:
        releases = [{"version": reviewed}]
        if scenario == "update":
            releases.append({"version": f"6.12.{int(reviewed.split('.')[-1]) + 1}"})
    latest = max(int(m[1]) for release in releases
                 if (m := re.fullmatch(r"6\.12\.(\d+)", release["version"])))
    return f"6.12.{latest}"


def revision(scenario, reviewed, repo, ref, path=None):
    if scenario == "live":
        return commit(repo, ref, path)
    # Simulate one official commit touching packages but leaving target/linux intact.
    if scenario == "update" and repo == OFFICIAL and ref != reviewed and path in (None, "package"):
        return "a" * 40
    return reviewed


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
        reviewed = evidence = "—"
        try:
            reviewed = pin(file, pattern)
            if not repo:
                reviewed = "6.12." + reviewed
                observed = linux_version(scenario, reviewed)
                link = KERNEL + "ChangeLog-" + observed
            else:
                observed = revision(scenario, reviewed, repo, branch)
                url = f"https://github.com/{repo}"
                link = f"{url}/compare/{reviewed}...{observed}" if reviewed != observed else f"{url}/commit/{observed}"
            evidence = f"[{observed}]({link})"
            drift = observed != reviewed
            if path and drift:
                before = revision(scenario, reviewed, repo, reviewed, path)
                after = revision(scenario, reviewed, repo, observed, path)
                drift = before != after
        except (OSError, ValueError, IndexError, KeyError, TypeError, RecursionError) as exc:
            incomplete = True
            if reviewed == "—":
                reason = f"missing or invalid baseline pin in {file}"
            elif isinstance(exc, OSError):
                reason = str(exc)
            else:
                reason = "invalid or empty upstream response"
            status = f"Incomplete: {reason}"
        else:
            changed |= drift
            status = "Needs review" if drift else "Unchanged"
        print(f"{name} | {reviewed} | {evidence} | {status}")
    if incomplete:
        print("\nIncomplete: one or more required checks failed.")
        return 1
    print("\nChanges detected" if changed else "\nNo changes")


if __name__ == "__main__":
    sys.exit(main())
