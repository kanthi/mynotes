---
title: Lab Host — Linux
---

# Lab Host — Linux

A bare-metal or KVM-backed Linux host is the native execution environment for modern network labs. Containerlab, `netlab`, Docker, Podman, `iproute2`, `veth` pairs, Linux bridges, and KVM (`vrnetlab`) all interact directly with the host kernel without a translation VM layer.

Production-grade lab hosts require predictable kernel parameters, cgroup v2 support, sufficient file-descriptor and `inotify` limits, and clean separation between the host's primary management interface and lab bridge networks.

## OS and Kernel Requirements

Ubuntu 24.04 LTS, Debian 12/13, and Fedora/RHEL 9+ ship kernels (`6.1+` through `6.8+`) with full `cgroup v2`, `nftables`, `VXLAN`, `MPLS`, and `eBPF` support. Verify kernel capabilities and virtualization support before installing lab tooling:

```bash
uname -r
# Check cgroup v2 unified hierarchy
stat -fc %T /sys/fs/cgroup/   # Expect: cgroup2fs

# Check KVM acceleration (required for vrnetlab / QEMU NOS VMs)
ls -l /dev/kvm
grep -Ec '(vmx|svm)' /proc/cpuinfo
```

> [!IMPORTANT]
> If `/dev/kvm` is missing on a cloud or hypervisor VM, nested virtualization is disabled on the parent hypervisor. Container-native NOS images (FRR, Arista cEOS, Nokia SR Linux) still run at full speed without KVM, but `vrnetlab` VM-wrapped routers (Cisco IOSv/CSR1000v, Juniper vMX) will fall back to slow software emulation or fail to boot.

## Kernel Parameters (`sysctl`) for Multi-Node Labs

A 20-node EVPN or BGP lab spawns hundreds of virtual interfaces, thousands of netlink sockets, and dozens of systemd/init processes inside containers. Default Linux desktop `sysctl` limits cause silent failures once a topology scales past 8–10 nodes.

Create `/etc/sysctl.d/99-netlab-host.conf`:

```ini
# Raise inotify limits for systemd-based NOS containers (cEOS, SR Linux)
fs.inotify.max_user_instances = 8192
fs.inotify.max_user_watches = 1048576

# Raise file descriptor and AIO limits
fs.file-max = 2097152
fs.aio-max-nr = 1048576

# Large ARP/ND neighbor tables for dense L2/L3 lab topologies
net.ipv4.neigh.default.gc_thresh1 = 4096
net.ipv4.neigh.default.gc_thresh2 = 8192
net.ipv4.neigh.default.gc_thresh3 = 16384
net.ipv6.neigh.default.gc_thresh1 = 4096
net.ipv6.neigh.default.gc_thresh2 = 8192
net.ipv6.neigh.default.gc_thresh3 = 16384

# Allow IPv4/IPv6 forwarding when the host acts as an external gateway
net.ipv4.ip_forward = 1
net.ipv6.conf.all.forwarding = 1
```

Apply immediately without rebooting:

```bash
sudo sysctl --system
```

> [!WARNING]
> Do not set `net.bridge.bridge-nf-call-iptables = 1` globally unless you intentionally want host firewall rules (`ufw` / `iptables` / `docker`) to filter L2 frames crossing Linux bridges. When `br_netfilter` is loaded and enabled, Docker's `FORWARD DROP` policy can silently drop transit frames between lab nodes attached to a Linux bridge.

If `br_netfilter` is loaded, inspect and disable bridge netfilter interception for lab bridges when troubleshooting L2 drops:

```bash
lsmod | grep br_netfilter
sudo sysctl -w net.bridge.bridge-nf-call-iptables=0
sudo sysctl -w net.bridge.bridge-nf-call-ip6tables=0
```

## Installing Docker Engine and Lab Tooling

Use Docker Engine (`docker-ce`) from Docker's official repository rather than distro Snap packages. Snap-packaged Docker confines filesystem paths to `/home` and breaks Containerlab's bind mounts and `/var/run/netns` operations.

```bash
# Ubuntu / Debian: verify Docker is NOT installed via snap
snap list 2>/dev/null | grep -i docker && echo "Remove snap docker before proceeding"

# Install Docker Engine + Containerlab
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"

# Install Containerlab (official setup script installs binary + bash/zsh completions)
curl -sL https://containerlab.dev/setup | sudo -E bash -s "all"
```

Log out and back in so group membership (`docker` and `clab_admins`) takes effect, then verify:

```bash
docker run --rm hello-world
containerlab version
```

### Installing `netlab`

`netlab` is distributed as a Python package and manages Ansible collections and topology compilation. Install it in an isolated environment or via `pipx` to avoid breaking the system Python:

```bash
sudo apt-get update && sudo apt-get install -y pipx python3-venv sshpass
pipx ensurepath
pipx install networklab
netlab --version
```

## Storage, Swap, and Memory Sizing

NOS images vary dramatically in memory and disk footprint:

| NOS / Role | Typical RAM per Node | Disk / Overlay | Notes |
| :--- | :--- | :--- | :--- |
| **FRRouting (`frr`)** | 64–150 MB | ~80 MB image | Pure Linux routing daemons; scales to 50+ nodes easily |
| **Alpine / Linux host** | 16–64 MB | ~10 MB image | Endpoint testing (`iperf3`, `curl`, `tcpdump`) |
| **Arista cEOS** | 1.5–2.5 GB | ~2 GB image | Runs EOS agents; watch `inotify` and `tmpfs` usage |
| **Nokia SR Linux** | 1.5–2.5 GB | ~2.5 GB image | Runs `sr_linux` + gNMI/JSON-RPC; needs cgroup v2 |
| **Cisco XRd** | 2.0–4.0 GB | ~2.5 GB image | Control-plane or full container; requires `x86_64` |
| **`vrnetlab` VM routers** | 2.0–8.0 GB | 4–12 GB qcow2 | Requires `/dev/kvm`; slow boot (60–180 s) |

Ensure `/var/lib/docker` sits on a filesystem with `overlay2` support (`ext4` or `xfs` with `d_type=true`) and at least 50–100 GB of free space. Disable swap or use `zram` cautiously: when a multi-node NOS lab begins swapping, control-plane BGP/OSPF keepalives miss deadlines and protocols flap continuously.

## Host Firewall Interaction (`ufw`, `firewalld`, `nftables`)

Docker inserts rules directly into `iptables`/`nftables` (`DOCKER`, `DOCKER-USER`, `FORWARD` chains). On Ubuntu hosts with `ufw` enabled, outbound internet access from lab management interfaces (`clab-mgmt`) works via masquerading, but host-to-container or bridge-to-bridge traffic can hit `ufw`'s default `DROP` forward policy.

Check the active `FORWARD` policy and counters when packets vanish at the host boundary:

```bash
sudo nft list chain ip filter FORWARD 2>/dev/null || sudo iptables -L FORWARD -v -n
```

To allow forwarding for a specific Containerlab management bridge without disabling the host firewall:

```bash
sudo ufw allow in on clab-mgmt
sudo ufw route allow in on clab-mgmt
sudo ufw route allow out on clab-mgmt
```

## Hardware and Cloud Lab Host Sizing

- **Small learning labs (3–8 FRR/Alpine nodes):** 2 vCPU, 4 GB RAM, 30 GB disk.
- **Data-center EVPN/VXLAN fabric (6–10 cEOS or SR Linux nodes):** 8 cores, 32 GB RAM, 100 GB NVMe SSD.
- **Mixed vendor + `vrnetlab` topology:** 16+ cores, 64 GB RAM, bare-metal or nested-KVM enabled VM.

Keep the lab host's primary SSH interface configuration deterministic and declarative—on Ubuntu servers, that configuration is managed by Netplan, covered in [Netplan: YAML, Renderers, Bonds, VLANs, Bridges and try](02b-netplan-yaml-renderers.md).
