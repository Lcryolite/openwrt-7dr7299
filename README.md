# ImmortalWrt for TP-Link TL-7DR7299 v1

> **25.12 evaluation branch** — Read the [driver assessment and staging instructions](docs/25.12-compatibility.md). No 25.12 image has been built or tested here. The inherited source tree and commands below target 24.10. Both legacy Actions jobs skip this branch.

## 24.10 reference
This build targets the MediaTek Filogic A73 profile and Linux 6.6. It includes MTK Wi-Fi 7, nftables fullcone, ksmbd, MaoFan, Bootstrap, Nikki, OxiDNS and Tailscale.

## Build on GitHub

Open **Actions → Build TL-7DR7299 v1 → Run workflow** on the `24.10` branch. The job runs only on manual dispatch. Download the artifact within 14 days and run `sha256sum -c SHA256SUMS` inside the extracted directory. The bundle contains a sysupgrade ITB, the package manifest and build configuration. It never flashes a router or publishes a release.

## Clean backup image

Run [Build TL-7DR7299 v1 (Clean)](.github/workflows/clean.yml) manually for a separate Bootstrap image with LuCI, firewall4, SSH, MTK Wi-Fi 7 and HNAT/WED drivers. The TurboACC UI depends on FullCone and BBR and is excluded. The clean job uses pinned feeds directly and skips the custom Go overlay and OxiDNS download. It checks both the resolved configuration and the package manifest against [the clean profile](configs/tl-7dr7299-v1.clean.config).

Use a fresh checkout without a root filesystem overlay. For local builds, run `(cd immortalwrt && ./scripts/feeds update -a && ./scripts/feeds install -a)`, then `./scripts/clean.sh configure` and `JOBS=4 ./scripts/build.sh`. Do not run the customized preparation script for this profile.

The clean image omits MaoFan, proxy services, Tailscale, file sharing and USB storage integration. Old DNS forwarding rules may break name resolution if you restore settings that depend on OxiDNS. The external database instructions below apply only to the customized build.

## Build locally

Use a clean Linux checkout with the packages listed in [the workflow](.github/workflows/firmware.yml) and Go 1.26.2 on PATH. Run these commands from the repository root.

```bash
./scripts/prepare.sh
./scripts/gen-config.sh
JOBS=4 ./scripts/build.sh
```

Run preparation once. It installs pinned feeds, replaces the Go package definitions and verifies the OxiDNS release archive. Regenerating the configuration replaces `immortalwrt/.config`. Output goes to `immortalwrt/bin/targets/mediatek/filogic_a73/`.

## First boot

Use Ethernet. Wireless starts disabled on a clean install. Set the administrator password and configure Wi-Fi encryption before enabling the radios. Supply your own SSH public key and service configuration. This image contains no personal USB UUID or subscription.

### USB data for the customized build

Configure an enabled ext4 mount named `geodata` in `/etc/config/fstab`. Set its UUID to your partition UUID, target to `/mnt/data` and options to `rw,noatime,nosuid,nodev,noexec`. Keep the writable overlay on internal storage. Prepare the following under `/mnt/data/router-data/`.

| USB directory | Contents |
| --- | --- |
| `nikki/` | `geoip.metadb` and `GeoSite.dat` |
| `oxidns/` | `geosite.dat`, `adguard.txt` and `awavenue.txt` |
| `oxidns-state/` | Private directory for `queries.db`, SQLite sidecars and `cache.dump`. Created on first use. |

Keep OxiDNS configured to use `/srv/oxidns/queries.db`, `/srv/oxidns/cache.dump` and `/etc/oxidns/rules/`. The startup guard links both directories to USB so atomic rule updates stay on the disk. Stop OxiDNS before migrating existing state. Copy the database and sidecars together, verify the copies, then move the local originals out of the way. Nonempty local state, conflicting rules or an invalid mount block startup. Protect the query history as private data.

When the sole dnsmasq upstream is `127.0.0.1#5335`, the monitor checks the mount, OxiDNS and Mihomo processes and UDP port 5335 every five seconds. On failure, dnsmasq uses WAN resolvers until the checks pass again. Queries during fallback bypass local filtering. The checks do not test upstream connectivity.

## History and credits

[Lcryolite](https://github.com/Lcryolite) maintains the `24.10` device builds. Local contributions include integrating the vendor driver fixes, selecting the RF front ends, adding nftables FullCone and MaoFan, coordinating USB databases with DNS fallback, protecting storage during upgrades, and creating the two independently verified build profiles.

The 6.6 Ethernet backports preserve Felix Fietkau's [LLC VLAN fix](https://github.com/immortalwrt/immortalwrt/commit/9de2da13bf5ee895e8acf5a83f910bbdef46f0d1) and his [backport of Sandeep Haemoon's RX DMA fix](https://github.com/immortalwrt/immortalwrt/commit/8bd78f483e8425358fa51354652a74933a2c9d62). Lcryolite adapted them to the vendor tree alongside Tianling Shen's kernel compression change, Hauke Mehrtens's Dropbear updates and John Audia's dnsmasq backport. Each commit records its upstream source.

The merge retains [Ecattea's port](https://github.com/Ecattea/openwrt-7dr7299/commit/7bc973d4a58943e49360321a5da25c08ff6116f7), including WoChen5770 and jiebao, and [padavanonly's ImmortalWrt tree](https://github.com/padavanonly/immortalwrt-mt798x-mtwifi/commit/60d2c1ed1fad0dcdabfecb6137a721b109aaa89c). The device patches are already applied under `immortalwrt/`. The older build workflows and documents are archived for reference.

Additional upstream projects include [Nikki](https://github.com/nikkinikki-org/OpenWrt-nikki/tree/2f47af550bc2562f103b4966f494e456b0e0b931), [LuCI for OxiDNS](https://github.com/svenshi/luci-app-oxidns/tree/42f83ad080a30edc613047079747289dee28d726), [OxiDNS](https://github.com/svenshi/oxidns/releases/tag/v1.7.1), [Tailscale Community](https://github.com/Tokisaki-Galaxy/luci-app-tailscale-community/tree/f808529b991d3c33c5239d5b468104f22a81d569) and [MaoFan](https://github.com/huladabang/luci-theme-maofan).
