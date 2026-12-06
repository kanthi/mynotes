---
title: Lab Host — macOS
---

# Lab Host — macOS

macOS runs on the XNU hybrid kernel rather than the Linux kernel. Network namespaces (`netns`), virtual Ethernet pairs (`veth`), Linux bridges, `iproute2`, and `nftables` do not exist natively on Darwin. Every container-based network lab on macOS—including Containerlab and netlab—executes inside a lightweight Linux virtual machine managed by a VM runtime such as OrbStack, Colima, Lima, or Docker Desktop.

Understanding the boundary between the macOS host and the Linux lab VM prevents the most common lab failures: unreachable management IPs, MTU mismatches, broken `virtiofs` bind mounts, and x86_64-on-ARM64 emulation crashes.

## Architecture of a macOS Lab Host

On Apple Silicon (`arm64`) and Intel Macs, Apple's `Virtualization.framework` provides hardware-assisted virtualization (`Hypervisor.framework`) and paravirtualized `virtio-net` and `virtio-fs` devices. When you run `docker` or `containerlab` on macOS, the CLI either talks to a remote Docker socket inside the Linux VM or runs directly inside the VM over SSH.

```text
macOS Host (Darwin / XNU)
├── Terminal + CLI (docker client, ssh, Wireshark)
└── Virtualization.framework (VM: Ubuntu / Debian / Alpine Linux)
    ├── Docker Engine + containerd
    ├── containerlab + netlab (runs inside VM or targets VM socket)
    └── Linux Kernel Networking
        ├── clab-mgmt bridge (172.20.20.0/24)
        ├── Network namespaces (one per router/switch)
        └── veth pairs (point-to-point data-plane links)
```

> [!IMPORTANT]
> Containerlab itself is a Linux binary that manipulates Linux network namespaces via Netlink. You cannot run the `containerlab` binary natively on macOS and point it at a remote Docker daemon; `containerlab` must execute *inside* the Linux VM where the container namespaces live.

## Choosing a VM Runtime on Apple Silicon

Four runtimes dominate 2025–2026 macOS lab setups. Each makes different trade-offs between memory overhead, kernel customizability, and x86_64 emulation speed.

| Runtime | Hypervisor | Kernel Control | Rosetta `amd64` | Management IP Reachability | Best For |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **OrbStack** | `Virtualization.framework` | Managed Linux VM (`orb` shell) | Yes (fast) | Automatic host routing to container IPs | Daily driver for FRR, cEOS, SR Linux |
| **Lima + Docker** | `Virtualization.framework` / QEMU | Full custom YAML, cloud-init, `sysctl` | Yes (`rosetta: true`) | Port-forward or `socket_vmnet` | Reproducible team VMs, custom kernels |
| **Colima** | Lima under the hood | Via `colima start --edit` | Yes (`--vz-rosetta`) | `--network-address` gives VM routable IP | Lightweight Docker/containerd CLI workflows |
| **Docker Desktop** | `Virtualization.framework` | Locked-down LinuxKit VM | Yes | Host-mapped ports only (no direct bridge route) | General app dev; awkward for raw Containerlab |

### Why Direct Container Routing Matters

In a Linux-native lab, your host routes directly to the `clab-mgmt` bridge (`172.20.20.0/24`), so `ssh admin@172.20.20.11` and gNMI calls to `172.20.20.11:6030` work immediately. Inside a macOS VM, `172.20.20.0/24` lives inside the VM's network stack, isolated behind NAT unless the runtime bridges or routes it.

With **OrbStack**, the macOS host automatically routes container subnet traffic into the Linux VM, and `.orb.local` DNS names resolve. With **Lima** or **Colima**, you either SSH into the VM to run lab commands or configure a host route / `socket_vmnet` interface.

## Provisioning a Lima Lab VM for Containerlab

Lima provides explicit, version-controlled VM definitions. A dedicated `clab.yaml` template gives you an Ubuntu 24.04 LTS VM with Rosetta enabled for x86_64 NOS images, sufficient memory, and nested virtualization disabled (not needed for container-native NOS images, though required for QEMU-based `vrnetlab` images on Intel).

```yaml
# ~/.lima/clab/lima.yaml
vmType: "vz"
os: "Linux"
arch: "aarch64"

images:
  - location: "https://cloud-images.ubuntu.com/releases/24.04/release/ubuntu-24.04-server-cloudimg-arm64.img"
    arch: "aarch64"

cpus: 6
memory: "16GiB"
disk: "80GiB"

rosetta:
  enabled: true
  binfmt: true

mounts:
  - location: "~/labs"
    mountPoint: "/home/lima.linux/labs"
    writable: true

provision:
  - mode: system
    script: |
      #!/bin/bash
      set -euxo pipefail
      apt-get update
      apt-get install -y docker.io iproute2 tcpdump jq python3-pip
      curl -sL https://containerlab.dev/setup | bash -s "all"
      usermod -aG docker,clab_admins "${LIMA_CIDATA_USER:-lima}" || true
```

Start and enter the VM, then verify that Docker, `containerlab`, and `binfmt_misc` (for `amd64` images) are operational:

```bash
limactl start --name=clab ~/.lima/clab/lima.yaml
limactl shell clab

# Inside the Lima VM:
containerlab version
docker info --format '{{.ServerVersion}} {{.Architecture}}'
ls /proc/sys/fs/binfmt_misc/
```

> [!TIP]
> Keep lab directories inside the VM filesystem (for example `~/work` inside Linux) when running labs with heavy SQLite, etcd, or NOS flash writes. `virtiofs` mounts from macOS (`~/labs`) work well for YAML topologies and startup configs, but POSIX file locking and `inotify` events behave inconsistently across the host-VM boundary.

## Architecture Mismatch: ARM64 vs x86_64 NOS Images

Many vendor NOS containers publish `linux/amd64` images only, while Apple Silicon Macs run `linux/arm64`. Running `amd64` containers on Apple Silicon relies on Rosetta for Linux (`binfmt_misc` inside `Virtualization.framework`).

- **Native ARM64 images (fastest, lowest RAM):** FRRouting (`quay.io/frrouting/frr`), Alpine Linux, Debian/Ubuntu nettools, and `arm64` builds of Nokia SR Linux and Arista cEOS (where available).
- **Rosetta-emulated `amd64` images:** Work for most user-space routing daemons, provided the image does not rely on unsupported x86 AVX/AVX2 instructions or custom kernel modules.
- **QEMU-emulated `vrnetlab` VMs (e.g., Cisco IOSv, Juniper vMX, Arista vEOS):** On Apple Silicon, nesting QEMU TCG (software emulation) inside an ARM64 VM is slow (boot times of 5–15 minutes per router). Offload `vrnetlab` topologies to a remote x86_64 Linux server via SSH or VS Code Remote.

```bash
# Force platform explicitly when pulling an amd64-only NOS image on Apple Silicon
docker pull --platform linux/amd64 ghcr.io/nokia/srlinux:24.10.1
```

## Packet Capture from macOS

Running `tcpdump` inside the Linux VM is straightforward, but inspecting captures interactively in Wireshark on macOS requires streaming pcap bytes over SSH into Wireshark's standard input:

```bash
# Stream packet capture from a Containerlab node interface inside OrbStack or Lima
ssh clab-vm "docker exec clab-tri-r1 tcpdump -U -w - -i eth1" | \
  /Applications/Wireshark.app/Contents/MacOS/Wireshark -k -i -
```

The `-U` flag flushes packets immediately instead of buffering 4 KB blocks, and `-k -i -` tells Wireshark to start capturing immediately from `stdin`.

> [!NOTE]
> Containerlab also ships `containerlab tools capture` (which invokes `edgeshark` or `tcpdump` over SSH), covered in [Containerlab Inspect, Graph, SSH and Inventory](03e-containerlab-inspect-graph-ssh.md).

## Common Failure Modes on macOS

| Symptom | Root Cause | Fix |
| :--- | :--- | :--- |
| `containerlab: command not found` or Netlink permission error on macOS | Running `containerlab` directly in Darwin shell instead of inside the Linux VM | Execute `containerlab` inside `limactl shell`, `orb`, or over SSH |
| `exec format error` when starting a node | Missing `binfmt_misc` / Rosetta registration for `linux/amd64` | Enable Rosetta in Lima/OrbStack/Colima and restart the VM |
| `clab-mgmt` IPs (`172.20.20.x`) time out from macOS Terminal | Docker Desktop or Lima NAT blocks direct subnet routing | SSH via the VM, use OrbStack, or map ports / run `ssh -J` jump host |
| NOS container fails to write config or database on bind mount | `virtiofs` lacks full `flock()` or `fsync()` semantics on macOS volumes | Move persistent state volumes inside the VM's ext4 root disk |
| `inotify` / `fs.inotify.max_user_instances` exhausted | Multiple FRR/cEOS containers hit default Linux VM kernel limits | Raise `sysctl` limits inside the VM (see [Lab Host — Linux](02-lab-host-linux.md)) |

## Remote Linux Offload Pattern

When a topology grows beyond 10–15 nodes or requires KVM-accelerated VM routers (`vrnetlab`), treat the Mac strictly as a workstation and run the lab engine on a Linux host:

```bash
# ~/.ssh/config on macOS
Host lab-host
  HostName 192.0.2.50
  User netops
  IdentityFile ~/.ssh/id_ed25519
  LocalForward 50080 127.0.0.1:50080   # containerlab graph web UI
  ControlMaster auto
  ControlPath ~/.ssh/cm-%r@%h:%p
  ControlPersist 10m
```

With `ControlMaster` enabled, repeated `scp`, `ssh`, and Wireshark pipe commands reuse a single authenticated TCP session without re-negotiating keys.
