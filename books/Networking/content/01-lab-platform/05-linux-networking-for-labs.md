---
title: Linux Networking for Lab Hosts
---

# Linux Networking for Lab Hosts

Containerlab, Netlab, and Kubernetes-based labs all build on the same Linux kernel networking primitives: **network namespaces** (`netns`), **virtual Ethernet pairs** (`veth`), **Linux bridges**, and **kernel sysctls**. Understanding how these objects behave on the host lets you diagnose dropped frames, asymmetric routing failures, and firewall blocks without guessing.

## Kernel Primitives Used by Virtual Labs

Every container or virtual router in a Containerlab topology receives an isolated network stack via a Linux network namespace:

- **Network Namespace (`netns`)**: An independent instance of interfaces, routing tables, neighbor (ARP/ND) caches, sockets, and `nftables`/`iptables` rules.
- **Virtual Ethernet Pair (`veth`)**: A bidirectional kernel pipe with two ends (`vethA <-> vethB`). Any packet transmitted into one end immediately arrives at the other. Containerlab connects two nodes by placing one end of a `veth` pair inside node A's `netns` and the other inside node B's `netns`.
- **Linux Bridge (`bridge`)**: An in-kernel Layer 2 switch used for management networks (`clab` bridge), multi-access LAN segments, and external host connectivity.

## Building a Manual Lab Topology with `iproute2`

You can replicate what Containerlab does under the hood using standard `iproute2` commands. The following script creates two isolated namespaces (`ns-left`, `ns-right`) wired through a Linux bridge (`br-lab`) with VLAN filtering disabled:

```bash
#!/usr/bin/env bash
set -euo pipefail

# 1. Create namespaces and a host bridge
sudo ip netns add ns-left
sudo ip netns add ns-right
sudo ip link add name br-lab type bridge
sudo ip link set br-lab up

# 2. Create veth pairs
sudo ip link add veth-left type veth peer name br-left
sudo ip link add veth-right type veth peer name br-right

# 3. Move one end of each pair into its namespace; attach the other to br-lab
sudo ip link set veth-left netns ns-left
sudo ip link set veth-right netns ns-right
sudo ip link set br-left master br-lab up
sudo ip link set br-right master br-lab up

# 4. Configure IPs and bring up loopback + veth inside each namespace
sudo ip netns exec ns-left ip link set lo up
sudo ip netns exec ns-left ip link set veth-left up
sudo ip netns exec ns-left ip addr add 10.10.0.1/24 dev veth-left

sudo ip netns exec ns-right ip link set lo up
sudo ip netns exec ns-right ip link set veth-right up
sudo ip netns exec ns-right ip addr add 10.10.0.2/24 dev veth-right

# 5. Verify end-to-end forwarding across the bridge
sudo ip netns exec ns-left ping -c 3 10.10.0.2
```

Clean up the manual topology when finished:

```bash
sudo ip netns del ns-left
sudo ip netns del ns-right
sudo ip link del br-lab
```

## Critical Host `sysctl` Parameters

Default Linux distribution settings prioritize single-NIC desktop/server security, which often breaks multi-homed router topologies or dense container labs. Apply persistent tuning in `/etc/sysctl.d/99-netlab.conf`:

```ini
# Allow the host or bridge-routed namespaces to forward IPv4/IPv6
net.ipv4.ip_forward = 1
net.ipv6.conf.all.forwarding = 1

# Disable strict Reverse Path Filtering so asymmetric lab paths are not dropped
net.ipv4.conf.all.rp_filter = 0
net.ipv4.conf.default.rp_filter = 0

# Prevent inotify exhaustion when booting 15+ systemd-based NOS containers
fs.inotify.max_user_instances = 8192
fs.inotify.max_user_watches = 524288

# Scale ARP/ND neighbor table thresholds for large L2/L3 fabrics
net.ipv4.neigh.default.gc_thresh1 = 1024
net.ipv4.neigh.default.gc_thresh2 = 4096
net.ipv4.neigh.default.gc_thresh3 = 8192
```

Load the settings immediately without rebooting:

```bash
sudo sysctl --system
```

> [!IMPORTANT]
> If `br_netfilter` is loaded (common when Docker or Kubernetes is installed), Linux bridge traffic traverses `iptables`/`nftables` `FORWARD` chains. Docker sets the default `FORWARD` policy to `DROP`, which can silently block traffic between bridged lab interfaces unless permitted.

## Inspecting Live Datapaths

When a link in a lab appears dead, inspect the kernel objects from the host without modifying the NOS config:

```bash
# List all bridges and their attached member ports
bridge link show

# Inspect the bridge MAC learning table (FDB)
bridge fdb show br br-lab

# Run tcpdump directly inside a container's network namespace
PID=$(docker inspect -f '{{.State.Pid}}' clab-demo-r1)
sudo nsenter -t "$PID" -n tcpdump -ni eth1 -e -vv
```

Using `nsenter -t <pid> -n` attaches directly to the container's network namespace even if the NOS image (such as a stripped-down container) does not include `tcpdump` or `iproute2`.

## Failure-Mode Analysis

### Docker `FORWARD DROP` Blocking Bridged Lab Traffic

- **Symptom**: Nodes connected to a shared Linux bridge can ARP for each other, or cannot pass IP packets across the bridge despite `up/up` links.
- **Cause**: The `br_netfilter` kernel module passes Layer 2 bridged IPv4/IPv6 frames through `iptables`/`nftables` `FORWARD`, where Docker's default `POLICY DROP` rejects non-Docker bridge traffic.
- **Fix**: Inspect counters with `sudo iptables -L FORWARD -v -n`. Either allow the lab bridge explicitly (`sudo iptables -I DOCKER-USER -i br-lab -j ACCEPT`) or disable netfilter on bridges if not needed by CNI (`sysctl -w net.bridge.bridge-nf-call-iptables=0`).

### Asymmetric Routing Drops from `rp_filter`

- **Symptom**: ECMP topologies or multi-homed routers drop valid return packets on an alternate interface, visible via `nstat -az TcpExt*` or `netstat -s` (`IPReversePathFilter`).
- **Cause**: `net.ipv4.conf.*.rp_filter=1` (strict mode) drops any packet whose source IP is not reachable back out the exact ingress interface.
- **Fix**: Set `rp_filter=0` (or `2` for loose mode) in `/etc/sysctl.d/99-netlab.conf` and verify per-interface overrides with `sysctl -a | grep rp_filter`.

### `tcpdump` Checksum Errors and VXLAN Offload Quirks

- **Symptom**: `tcpdump` on a `veth` interface reports `[bad udp cksum!]` or VXLAN-encapsulated frames fail to decapsulate.
- **Cause**: Virtual NICs use TCP/UDP checksum offloading (`tx-checksum-ip-generic`, `tx-udp_tnl-segmentation`), leaving the checksum field blank in `sk_buff` until hardware/peer processing—or an older kernel driver mishandles inner checksums.
- **Fix**: Outbound `[bad cksum]` on the sending host is usually harmless; to confirm whether packets are actually corrupted on the wire or to work around driver bugs, disable TX offload inside the namespace: `ethtool -K eth1 tx off rx off`.

### `inotify` Exhaustion on Dense Labs

- **Symptom**: Containers fail to boot with `Failed to allocate manager object: Too many open files` or `inotify_init1() failed`.
- **Cause**: Systemd-heavy NOS containers (cEOS, SR Linux) each consume hundreds of `inotify` watches and instances, hitting Linux's default `max_user_instances=128`.
- **Fix**: Raise `fs.inotify.max_user_instances` to `8192` and `fs.inotify.max_user_watches` to `524288`.

## Open vSwitch and KVM Lab Integration

Open vSwitch can connect VM interfaces and Linux network namespaces in one virtual switching fabric. When attaching a Podman container, create or select its network namespace, connect a veth pair to the OVS bridge, and verify both directions from the container through the bridge to the VM. Persist the bridge and attachment through the host's service manager so a container restart does not leave a stale veth or lose connectivity. The [Podman and OVS lab](https://medium.com/@u.mair/a-practical-way-to-integrate-podman-containers-into-an-open-vswitch-network-2e64b90a0f24) uses Quadlet for repeatable setup.

A KVM lab for Arista vEOS can combine libvirt-managed virtual routers with Open vSwitch for VLAN-aware interconnection. Before reproducing a lab guide, check whether its bridge forwarding behavior depends on a custom kernel setting, and keep the host's production network separate from the virtual switching domain. Validate VM interface attachment, VLAN tagging, and OpenFlow behavior independently so a connectivity failure can be localized to the guest, virtual switch, or host bridge. The [Arista community KVM lab](https://github.com/arista-netdevops-community/kvm-lab-for-network-engineers) provides a concrete build and verification example.

## Related Chapters

- [Linux Lab Host](02-lab-host-linux.md)
- [Containerlab Fundamentals](03-containerlab-fundamentals.md)
- [Lab Hygiene](06-lab-hygiene.md)
