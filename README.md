# ImmortalWrt 25.12 for TP-Link TL-7DR7299 v1

**Experimental clean build · Linux 6.12.123 · MediaTek Filogic**

Run [Build TL-7DR7299 v1 (Clean)](.github/workflows/clean.yml) manually with
the `25.12` ref. The customized workflow remains disabled on this branch.
The build uses a separate checkout of chasey-dev's Wi-Fi 7 tree. The inherited
`immortalwrt/` directory provides the RTL8261D recipe only.

## What is included

The [profile](configs/tl-7dr7299-v1.25.12.config) selects LuCI Bootstrap,
APK, MT7992 Wi-Fi 7, HNAT/WED, RTL837x DSA and RTL8261D. The vendor firewall
and HNAT detector require nftables FullCone and dummy interfaces. No custom
proxy, DNS service, USB storage migration, iStore or MaoFan is included.

Use Ethernet for initial setup. Set a root password and configure wireless
security before enabling the radios. New wireless devices start disabled.
Do not restore a 24.10 network or extroot backup wholesale. Port names,
bridge membership, VLANs and DNS dependencies changed. Review the
[driver assessment](docs/25.12-compatibility.md) before hardware tests.

## Clean build review

See the [package decisions](docs/25.12-packages.md) and the
[kernel and upgrade backports](docs/25.12-review.md). Keep the
[reviewed upstream revisions](configs/review-25.12.conf) in sync with
the reviewed package trees and base-files scripts. Review changes before updating the pins.

The default branch hosts the read-only **Review 25.12 upstream revisions**
workflow. It reads the published `25.12` branch every Monday at 03:17 UTC.
Use **Run workflow** for a live comparison or a controlled `update`,
`identical` or `unavailable` scenario. Review the summary or download
`upstream-25.12`. An incomplete run fails and keeps its partial report.
Firmware builds and updates require separate decisions.

## Local build

Install the dependencies listed in the workflow and use a fresh build path.

```sh
bash scripts/prepare-25.12.sh ../7299-clean
make -C ../7299-clean -j8 download
make -C ../7299-clean -j4
bash scripts/verify-25.12.sh ../7299-clean ../7299-artifacts
```

For incremental driver work, update the patches in the prepared source
tree first. The vendor build shares a directory between `mt_wifi7` and
`mt_hwifi` and marks it `.no_autorebuild`. After changing the wireless
patches or the WARP interface, rebuild both packages together.

```sh
make -C ../7299-clean -j1 package/mtk/drivers/mt_hwifi/clean package/mtk/drivers/mt_wifi7/clean
make -C ../7299-clean -j4
```

The artifact contains the sysupgrade FIT, initramfs recovery FIT, package
manifest, build configuration, metadata and SHA-256 checksums. Run
`sha256sum -c SHA256SUMS` inside the extracted artifact. The workflow
does not publish a release or flash hardware. A successful build cannot
establish boot compatibility or hardware acceleration.

See [24.10](https://github.com/Lcryolite/openwrt-7dr7299/tree/24.10) for
the stable branch, customization scripts and USB database instructions.

## History and credits

Lcryolite maintains this port. The board integration follows FROZENJJ and
hxchtiewei. Generic patch refreshes come from
[ImmortalWrt 8ad73ba6](https://github.com/immortalwrt/immortalwrt/commit/8ad73ba681cad9344e94cd4ca2093d681fe28471).
The vendor patch adjustments retain the original patch headers.

[Lcryolite](https://github.com/Lcryolite) maintains the `24.10` device builds. Local contributions include integrating the vendor driver fixes, selecting the RF front ends, adding nftables FullCone and MaoFan, coordinating USB databases with DNS fallback, protecting storage during upgrades, and creating the two independently verified build profiles.

The 6.6 Ethernet backports preserve Felix Fietkau's [LLC VLAN fix](https://github.com/immortalwrt/immortalwrt/commit/9de2da13bf5ee895e8acf5a83f910bbdef46f0d1) and his [backport of Sandeep Haemoon's RX DMA fix](https://github.com/immortalwrt/immortalwrt/commit/8bd78f483e8425358fa51354652a74933a2c9d62). Lcryolite adapted them to the vendor tree alongside Tianling Shen's kernel compression change, Hauke Mehrtens's Dropbear updates and John Audia's dnsmasq backport. Each commit records its upstream source.

The merge retains [Ecattea's port](https://github.com/Ecattea/openwrt-7dr7299/commit/7bc973d4a58943e49360321a5da25c08ff6116f7), including WoChen5770 and jiebao, and [padavanonly's ImmortalWrt tree](https://github.com/padavanonly/immortalwrt-mt798x-mtwifi/commit/60d2c1ed1fad0dcdabfecb6137a721b109aaa89c). The device patches are already applied under `immortalwrt/`. The older build workflows and documents are archived for reference.

Additional upstream projects include [Nikki](https://github.com/nikkinikki-org/OpenWrt-nikki/tree/2f47af550bc2562f103b4966f494e456b0e0b931), [LuCI for OxiDNS](https://github.com/svenshi/luci-app-oxidns/tree/42f83ad080a30edc613047079747289dee28d726), [OxiDNS](https://github.com/svenshi/oxidns/releases/tag/v1.7.1), [Tailscale Community](https://github.com/Tokisaki-Galaxy/luci-app-tailscale-community/tree/f808529b991d3c33c5239d5b468104f22a81d569) and [MaoFan](https://github.com/huladabang/luci-theme-maofan).
