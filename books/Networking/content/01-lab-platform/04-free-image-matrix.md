---
title: Free Image Matrix & Resources
---

# Free Image Matrix & Resources

Selecting the right network operating system (NOS) image determines how many nodes fit on your host, whether your CPU architecture is supported natively, and which control-plane protocols you can validate. Modern lab topologies combine **container-native** NOS images (fast boot, shared kernel, low RAM) with **VM-wrapped** (`vrnetlab`) images only where full-kernel or proprietary ASIC emulation is mandatory.

## Image Selection Matrix

The table below covers the primary free, open-source, and registration-free/evaluation NOS and endpoint images used in 2025–2026 Containerlab and Netlab environments.

| Image / NOS | Containerlab `kind` | License / Access | Runtime Type | Architectures | Typical RAM / Node | Primary Protocol & API Strengths |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **FRRouting (`quay.io/frrouting/frr`)** | `linux` (or `frr`) | Apache-2.0 / GPLv2 (Free) | Native Container | `amd64`, `arm64` | 64–128 MB | BGP, OSPF, IS-IS, EVPN, BFD, MPLS, vtysh |
| **Nokia SR Linux (`ghcr.io/nokia/srlinux`)** | `nokia_srlinux` | Free container (no key for lab) | Native Container | `amd64`, `arm64` | 1.5–2.0 GB | EVPN-VXLAN, BGP, IS-IS, gNMI, JSON-RPC, NDK |
| **Arista cEOS-lab** | `arista_ceos` | Free with Arista account | Native Container | `amd64`, `arm64` (`cEOSarm`) | 1.5–2.5 GB | EOS CLI, eAPI, gNMI, EVPN-VXLAN, MLAG, MPLS |
| **SONiC (`docker-sonic-vs`)** | `sonic-vs` | Apache-2.0 (Open Source) | Native Container | `amd64` | 2.0–3.5 GB | Redis-backed SAI/SWSS, BGP, EVPN |
| **VyOS** | `vyosnetworks_vyos` / `vr-vyos` | Open-source rolling / LTS builds | VM (`vrnetlab`) or Container | `amd64` | 512 MB–1.0 GB | BGP, OSPF, WireGuard, IPsec, nftables, NAT |
| **BIRD 2 / GoBGP** | `linux` | GPLv2 / Apache-2.0 (Free) | Native Container | `amd64`, `arm64` | 16–64 MB | High-scale route reflectors, RPKI, BGPsec testing |
| **Network Multitool (`wbitt/network-multitool`)** | `linux` | MIT (Free) | Native Container | `amd64`, `arm64` | 16–32 MB | `iperf3`, `tcpdump`, `curl`, `dig`, `nmap`, `mtr` |
| **Cisco IOS-XR (`xrd-control-plane`)** | `cisco_xrd` | Free evaluation with Cisco.com | Native Container | `amd64` | 2.0–3.0 GB | Segment Routing (SR-MPLS/SRv6), BGP, IS-IS, gNMI |
| **Juniper cRPD** | `juniper_crpd` | Free eval / trial license | Native Container | `amd64`, `arm64` | 256–512 MB | Junos routing daemon (BGP/OSPF/IS-IS) without PFE |
| **Juniper vJunos-router / vJunos-switch** | `juniper_vjunosrouter` | Free evaluation download | VM (`vrnetlab` / KVM) | `amd64` (KVM) | 4.0–6.0 GB | Full Junos control + forwarding plane, EVPN |

> [!TIP]
> For Linux host endpoints, traffic generation, and packet capture, pair NOS nodes with `ghcr.io/srl-labs/network-multitool` or `alpine` rather than spinning up full router images just to run `ping` or `iperf3`.

## Container-Native vs. VM-Wrapped (`vrnetlab`) Images

- **Container-native images** (FRR, SR Linux, cEOS, XRd, cRPD) share the Linux host kernel. They boot in 5–30 seconds, expose interfaces directly via `veth` pairs, and allow `ip netns` / `tcpdump` inspection from the host.
- **VM-wrapped images** (`vrnetlab` wrapping vJunos, IOSv, CSR1000v, Cat8000v, or VyOS ISO) run QEMU/KVM inside a container. They require `/dev/kvm` for near-native speed, consume fixed guest memory reservations immediately at boot, and take 2–5 minutes to reach a login prompt.

> [!WARNING]
> Running `vrnetlab` KVM images inside a cloud VM without nested virtualization enabled forces QEMU into software TCG emulation. Boot times jump from 3 minutes to 20+ minutes and CPU usage pins at 100% per node.

## Host Capacity Planning and Sizing

Before launching a topology, budget memory and CPU using the following baseline formula:

$$\text{Required RAM} = \text{Host OS (2–4 GB)} + \sum_{i=1}^{N} \text{Node Peak Boot RAM}_i + 15\% \text{ Headroom}$$

Peak boot RAM is often 20–35% higher than steady-state RAM while control-plane daemons initialize Python/Go/C++ processes and load routing tables.

### Example Topology Budgets

| Lab Scale | Node Composition | Recommended Host Specs |
| :--- | :--- | :--- |
| **Small (Foundations)** | 4 FRR + 2 Linux hosts | 4 vCPU, 8 GB RAM (runs comfortably on a laptop) |
| **Medium (EVPN Fabric)** | 2 Spine + 4 Leaf (SR Linux or cEOS) + 4 hosts | 8–12 vCPU, 24–32 GB RAM |
| **Large (Multi-AS / ISP)** | 12–16 FRR/cRPD + 4 XRd/vJunos | 16–32 vCPU, 64+ GB RAM (or distribute with [Clabernetes](03g-clabernetes-c9s-runtime.md)) |

On Linux hosts running dense container topologies, enable **Kernel Samepage Merging (KSM)** or **zram** to deduplicate identical read-only memory pages across identical NOS containers (such as 10 copies of `srlinux` or `ceos`).

## Pulling, Importing, and Verifying Images

Pull open-registry images and verify their CPU architecture before writing a topology file:

```bash
docker pull quay.io/frrouting/frr:10.2.1
docker pull ghcr.io/nokia/srlinux:24.10.1
docker pull ghcr.io/srl-labs/network-multitool:latest

# Verify image architecture matches the host (amd64 vs arm64)
docker image inspect ghcr.io/nokia/srlinux:24.10.1 \
  --format '{{.RepoTags}} -> {{.Os}}/{{.Architecture}}'
```

For vendor images distributed as offline `.tar` or `.tar.xz` archives (such as Arista `cEOS-lab` or `cEOSarm`):

```bash
# Import an offline NOS tarball and tag it cleanly
docker import cEOS64-lab-4.33.1F.tar.xz ceos:4.33.1F

# Confirm the imported image exists locally
docker images ceos:4.33.1F
```

## Failure-Mode Analysis

### `exec format error` on Apple Silicon or ARM64 Hosts

- **Symptom**: Container exits immediately with `exec /usr/bin/init: exec format error`.
- **Cause**: An `amd64`-only image was pulled on an `arm64` host without QEMU `binfmt_misc` emulation, or the NOS binary relies on x86-specific instructions/syscalls that fail under user-mode QEMU.
- **Fix**: Use native `arm64` builds (`frr`, `srlinux` multi-arch, `cEOSarm`, `network-multitool`) or run `amd64` topologies on an x86_64 Linux lab server.

### Silent OOMKill (`Exit Code 137`) Under Docker Desktop

- **Symptom**: Two SR Linux or cEOS nodes boot fine, but adding a third causes existing nodes to freeze or vanish with `Exit Code 137`.
- **Cause**: Docker Desktop on macOS/Windows runs inside a Linux VM with a default memory cap (often 4–8 GB), regardless of how much physical RAM the host has.
- **Fix**: Increase the Docker/OrbStack/Colima VM memory allocation to at least 16–24 GB, or offload heavy topologies to a dedicated Linux lab host (see [Linux Lab Host](02-lab-host-linux.md)).

### Missing `/dev/kvm` in Nested Virtualization

- **Symptom**: `vrnetlab` containers log `Could not access KVM kernel module: No such file or directory` and crawl during boot.
- **Cause**: Hardware virtualization (`VT-x` / `AMD-V`) is disabled in BIOS/UEFI or not exposed to your cloud VM.
- **Fix**: Verify `ls -l /dev/kvm` and `grep -E 'vmx|svm' /proc/cpuinfo`. Enable nested virtualization on the hypervisor, or switch to container-native images (FRR, SR Linux, cEOS, cRPD) that do not require KVM.

## Related Chapters

- [Containerlab Fundamentals](03-containerlab-fundamentals.md)
- [Clabernetes (c9s): Running Containerlab Topologies on Kubernetes](03g-clabernetes-c9s-runtime.md)
- [Lab Hygiene](06-lab-hygiene.md)
