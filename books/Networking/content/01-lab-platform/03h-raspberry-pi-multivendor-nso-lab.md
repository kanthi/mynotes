---
title: A Multi-Vendor Network Lab on Raspberry Pi 5
---

# A Multi-Vendor Network Lab on Raspberry Pi 5

A small single-board computer can host a useful network automation lab when the goal is to exercise control-plane behavior rather than forward production traffic. One practical design combines Juniper cRPD, Arista cEOS, Containerlab, and Cisco Network Services Orchestrator (NSO) on a Raspberry Pi 5 with 8 GB of memory. NSO configures both routers through NETCONF, while the routers form an eBGP session over a separate data link.

This is a compact integration test: two different network operating systems, a controller, a YANG-based service, and a route exchange all run on one ARM64 host. It also exposes an important portability lesson. An image may support ARM64 and still depend on details of the host kernel, page size, storage stack, or cgroup configuration.

## What the lab proves

The demonstrated result is deliberately narrow and useful. After deploying the topology, the operator defines both endpoints of an eBGP service in NSO and commits once. NSO pushes the corresponding configuration to cRPD and cEOS. The routers establish eBGP, exchange their loopback routes, and can ping one another's loopback addresses. Removing the service from NSO and committing again removes the peering configuration from both devices.

This checks several integration boundaries at once:

- Containerlab can create the nodes and connect their data interfaces.
- Both vendor images can start on the Raspberry Pi's ARM64 host.
- The management network can carry NETCONF sessions from NSO to both routers.
- NSO's device models and service model can translate one intent into vendor-specific configuration.
- The resulting control plane installs routes that support end-to-end reachability.

It does not establish production readiness, vendor support, throughput, or the maximum stable topology size. Treat it as a repeatable technology-verification environment.

## Components and topology

The tested host was a Raspberry Pi 5 Model B, revision 1.0, with four Cortex-A76 cores, 8 GB RAM, and a 32 GB microSD card. It ran Raspberry Pi OS based on Debian 12 (Bookworm), Docker 29.10.1, and Containerlab 0.83.0. The tested network software was cRPD 26.2R1.7, cEOS 4.37.0F, and NSO 6.7.3.

| Node | Image | Management address | Role |
| --- | --- | --- | --- |
| `nsodev` | `cisco-nso-build:6.7.3` | `172.20.20.9` | Build environment for NSO packages and NEDs; left idle during the lab run |
| `nso01` | `cisco-nso-prod:6.7.3` | `172.20.20.10` | Production NSO runtime and controller |
| `crpd01` | `arm64v8/crpd:26.2R1.7` | `172.20.20.11` | Juniper routing node, AS 65001 |
| `ceos01` | `ceos:4.37.0F` | `172.20.20.12` | Arista routing node, AS 65002 |

All four nodes attach to Containerlab's management network, `172.20.20.0/24`. NSO reaches the routers on this network using NETCONF. A second, direct virtual link carries the routing adjacency:

```text
Management and NETCONF: 172.20.20.0/24

nsodev .9       nso01 .10       crpd01 .11       ceos01 .12
NSO build       NSO runtime     cRPD             cEOS
                                  AS 65001         AS 65002
                                  lo 192.0.2.1/32  lo 192.0.2.2/32

Data link:      crpd01 eth1 10.0.0.1/30 ─── 10.0.0.2/30 ceos01 Ethernet1
```

The addresses on the loopbacks and the point-to-point link are seeded as initial device configuration. The BGP peering itself is managed through NSO. Keeping bootstrap connectivity separate from controller-managed protocol configuration gives the controller a path to reach devices before it configures the service.

An abbreviated Containerlab topology expresses the node images and management addresses. The actual lab also needs the vendor kinds, link definition, and any image-specific startup settings required by the selected releases:

```yaml
name: bgp
topology:
  nodes:
    nsodev:
      kind: linux
      image: cisco-nso-build:6.7.3
      mgmt-ipv4: 172.20.20.9
    nso01:
      kind: linux
      image: cisco-nso-prod:6.7.3
      mgmt-ipv4: 172.20.20.10
    crpd01:
      kind: juniper_crpd
      image: arm64v8/crpd:26.2R1.7
      mgmt-ipv4: 172.20.20.11
    ceos01:
      kind: arista_ceos
      image: ceos:4.37.0F
      mgmt-ipv4: 172.20.20.12
  links:
    - endpoints: ["crpd01:eth1", "ceos01:eth1"]
```

This excerpt is a topology outline, not a complete drop-in deployment file. In particular, locally built NSO images, device bootstrap configuration, licenses, NED packages, and image-specific settings must already be available and correctly configured.

## The Raspberry Pi kernel requirement

The main host-specific issue was the memory page size. The default Raspberry Pi 5 kernel image, `kernel_2712.img`, uses 16 KiB pages. Containers share the host kernel, so they inherit that page size. With the tested 16 KiB kernel, the network images did not finish starting. Switching to the Raspberry Pi OS `kernel8.img`, which uses 4 KiB pages, allowed the tested cRPD and cEOS images to start.

Check the current page size and confirm the alternate kernel exists before changing boot settings:

```bash
getconf PAGESIZE
ls -l /boot/firmware/kernel8.img
```

If the first command reports `16384`, the host is using 16 KiB pages. Before changing boot configuration, make recoverable copies of `/boot/firmware/config.txt` and `/boot/firmware/cmdline.txt`. If the Pi fails to boot, the boot partition can be mounted from another computer and those originals restored.

The configuration changes used for this class of setup are:

1. Remove `overlayroot=tmpfs` from the single-line kernel command line if it is present.
2. Add `cgroup_enable=memory` to that same command line if `memory` is absent from `/sys/fs/cgroup/cgroup.controllers`.
3. Add `kernel=kernel8.img` under the `[all]` section in `/boot/firmware/config.txt`.
4. Reboot, then verify the kernel and page size before deploying containers.

```bash
uname -a
getconf PAGESIZE
cat /sys/fs/cgroup/cgroup.controllers
findmnt /
```

For the reported setup, the kernel name ended in `-v8`, the page size was `4096`, the cgroup controller list included `memory`, and the root filesystem remained writable ext4.

### Why disable the tmpfs root overlay?

Overlay-root can be useful on devices that must tolerate abrupt power loss or minimize writes to removable storage. In this Docker setup, however, putting the root filesystem on a tmpfs overlay conflicts with Docker's own overlay-based container storage. The relevant constraint is the interaction of the two overlay layers, not Containerlab itself. If the host needs overlay-root for another reason, choose and test a compatible Docker storage design before building the lab around this procedure.

### Why enable the cgroup memory controller?

The host can run containers without exposing per-container memory accounting through the expected cgroup interface. Enabling the memory controller makes it possible to inspect individual container usage with `docker stats`; it improves measurement rather than enabling routing functionality.

## Deploying and configuring the lab

With images present and the host prepared, Containerlab starts the four nodes together. In the reported run, deployment took roughly one to two minutes. Verify that all nodes are running before troubleshooting controller connectivity. This separates image startup failures from later NETCONF or service-model issues.

Before configuring BGP, confirm the prerequisites:

- `nso01` can reach both management addresses.
- NETCONF is enabled on each router and the credentials match NSO's device records.
- NSO has the compatible NED packages installed for the exact cRPD and cEOS versions.
- Both routers have their interface and loopback bootstrap addresses.
- The NSO service package that models the peering is loaded and points to the expected device names.

The service takes the local AS, router ID, loopback prefix, neighbor address, and peer AS for each endpoint. A single NSO transaction describes both ends and commits them together. Conceptually, the service input is:

```text
Peering: p2p-1

crpd01:
  AS: 65001
  router ID: 192.0.2.1
  loopback: 192.0.2.1/32
  neighbor: 10.0.0.2, peer AS 65002

ceos01:
  AS: 65002
  router ID: 192.0.2.2
  loopback: 192.0.2.2/32
  neighbor: 10.0.0.1, peer AS 65001
```

After the commit, validate each layer instead of treating a successful commit as proof of end-to-end operation:

1. Check the NSO transaction result and device synchronization state.
2. Check that both routers report the eBGP neighbor as established.
3. Confirm that each router learned the other router's loopback route.
4. Ping `192.0.2.2` from the cRPD loopback and `192.0.2.1` from the cEOS loopback.
5. Remove the service from NSO, commit, and confirm that the adjacency goes down on both nodes.

This sequence verifies deployment, intended configuration, control-plane convergence, data-plane reachability, and teardown. The test demonstrated that both BGP configuration and removal could be managed by one NSO commit per change.

## Observed resource use

Measurements were taken after BGP had established and the lab had settled. Per-container memory came from `docker stats`; host memory came from `free -h`.

| Container | Memory | CPU at measurement |
| --- | ---: | ---: |
| cEOS (`ceos01`) | 1.541 GiB | 1.47% |
| NSO runtime (`nso01`) | 577.4 MiB | 0.18% |
| cRPD (`crpd01`) | 313.9 MiB | 0.17% |
| NSO build container (`nsodev`, idle) | 812 KiB | 0.00% |

The containers used about 2.4 GiB combined. The host reported approximately 3.1 GiB used and 4.6 GiB available. The difference between container totals and host usage is expected: the operating system, Docker, filesystem cache, and other host processes consume memory too. The Pi's reported SoC temperature was 51.6 °C, and `vcgencmd get_throttled` returned `0x0`, showing no recorded undervoltage or throttling at that observation point.

These are snapshots from one workload and one point in time, not fixed reservations. Startup peaks, route-table size, protocol activity, logging, NSO package load, and image release can change CPU and memory requirements. A container that is idle during measurement can have a very different footprint while building NEDs or compiling packages.

## Estimating a larger topology

One rough planning exercise reserved about 1.9 GiB for the operating system and host services, leaving around 6,000 MiB as a nominal container budget from the Pi's 7,955 MiB total. Applying the observed per-node figures suggests that one NSO runtime, two cEOS nodes, and six cRPD nodes could fit in roughly 5.5 GiB.

That is arithmetic, not a tested capacity claim. The reported experiment ran one cEOS, one cRPD, and one NSO runtime; it did not establish that the larger combination would boot reliably, converge routes, or remain stable under load. Memory peaks and the number of routes or protocol processes may shift the result. Grow the topology incrementally, leave headroom for startup and host activity, and measure the workload that matters to the verification scenario.

## Operational boundaries

Use this design for lightweight integration tests, training, service-model experiments, and repeatable control-plane demonstrations. Before relying on it, check image licensing and entitlement, confirm the images are available for the host architecture, and validate compatibility between image versions and NSO NEDs. Private or licensed images may need to be built or obtained separately; the example names do not grant redistribution rights.

The result demonstrates that a Raspberry Pi 5 can host this particular small multi-vendor lab with the specified images and kernel configuration. It does not promise that every cRPD or cEOS release works on every Raspberry Pi kernel, nor that a Pi is suitable for performance testing or production traffic. Record exact image tags and host settings with the topology so another run can be compared meaningfully.

## Key takeaways

- A Raspberry Pi 5 with 8 GB RAM hosted one cRPD node, one cEOS node, NSO runtime, and an idle NSO build container.
- NSO configured and removed an eBGP peering across both vendors through a single commit per operation; loopback routes and ping were verified.
- The tested images required a 4 KiB-page kernel; switching to `kernel8.img` addressed the observed startup failure with the default 16 KiB-page kernel.
- Disabling the tmpfs root overlay avoided conflict with Docker's overlay storage, while enabling cgroup memory accounting made container measurements visible.
- The measured host use was about 3.1 GiB, with about 4.6 GiB available after the topology settled. Larger node counts remain estimates until tested.
