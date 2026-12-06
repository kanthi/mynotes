---
title: Overlay Lab
---

# Overlay Lab

Building an overlay lab inside Linux network namespaces (`ip netns`) lets you inspect every encapsulated packet, FDB entry, and MTU boundary on a single host with zero external hardware. The topology below constructs a **two-leaf, one-spine IPv4 routed underlay** carrying a **VXLAN VNI `10010` L2 overlay** between two tenant hosts (`h1` and `h2`).

```text
+---------+              +----------+              +----------+              +---------+
|   h1    |  10.10.10.11 |  leaf1   |  172.16.1.1  |  spine   |  172.16.2.1  |  leaf2   |  10.10.10.12 |   h2    |
| (netns) +--------------+ (VTEP 1) +--------------+ (router) +--------------+ (VTEP 2) +--------------+ (netns) |
+---------+   veth-h1    +----------+  172.16.1.0  +----------+  172.16.2.0  +----------+   veth-h2    +---------+
                           lo: 10.0.0.1                                        lo: 10.0.0.2
```

## Step 1: Create Namespaces and the Routed Underlay

Create five network namespaces (`spine`, `leaf1`, `leaf2`, `h1`, `h2`) and wire the point-to-point underlay links with `1550`-byte MTU (leaving headroom for 50-byte VXLAN encapsulation over a `1500`-byte tenant frame):

```bash
#!/usr/bin/env bash
set -euo pipefail

for ns in spine leaf1 leaf2 h1 h2; do
  ip netns add "$ns"
  ip netns exec "$ns" ip link set lo up
done

# Underlay links: leaf1 <-> spine <-> leaf2 (MTU 1550)
ip link add l1-sp type veth peer name sp-l1
ip link set l1-sp netns leaf1
ip link set sp-l1 netns spine
ip netns exec leaf1 ip link set l1-sp mtu 1550 up
ip netns exec spine ip link set sp-l1 mtu 1550 up

ip link add l2-sp type veth peer name sp-l2
ip link set l2-sp netns leaf2
ip link set sp-l2 netns spine
ip netns exec leaf2 ip link set l2-sp mtu 1550 up
ip netns exec spine ip link set sp-l2 mtu 1550 up

# Underlay addressing and VTEP loopbacks
ip netns exec leaf1 ip addr add 172.16.1.1/30 dev l1-sp
ip netns exec leaf1 ip addr add 10.0.0.1/32 dev lo
ip netns exec spine ip addr add 172.16.1.2/30 dev sp-l1

ip netns exec leaf2 ip addr add 172.16.2.1/30 dev l2-sp
ip netns exec leaf2 ip addr add 10.0.0.2/32 dev lo
ip netns exec spine ip addr add 172.16.2.2/30 dev sp-l2

# Enable IPv4 forwarding and static underlay routes
ip netns exec spine sysctl -qw net.ipv4.ip_forward=1
ip netns exec spine ip route add 10.0.0.1/32 via 172.16.1.1
ip netns exec spine ip route add 10.0.0.2/32 via 172.16.2.1

ip netns exec leaf1 ip route add 10.0.0.2/32 via 172.16.1.2
ip netns exec leaf2 ip route add 10.0.0.1/32 via 172.16.2.2
```

Verify underlay loopback reachability before building the overlay:

```bash
sudo ip netns exec leaf1 ping -c 2 -M do -s 1522 10.0.0.2
```

## Step 2: Attach Tenant Hosts and Build the VXLAN Overlay

Connect `h1` to `leaf1` and `h2` to `leaf2`, then create `br10010` and `vxlan10010` on both leaves using static ingress replication (`00:00:00:00:00:00` flood target):

```bash
# Tenant access links (MTU 1500)
ip link add h1-eth0 type veth peer name l1-h1
ip link set h1-eth0 netns h1
ip link set l1-h1 netns leaf1
ip netns exec h1 ip addr add 10.10.10.11/24 dev h1-eth0
ip netns exec h1 ip link set h1-eth0 up
ip netns exec leaf1 ip link set l1-h1 up

ip link add h2-eth0 type veth peer name l2-h2
ip link set h2-eth0 netns h2
ip link set l2-h2 netns leaf2
ip netns exec h2 ip addr add 10.10.10.12/24 dev h2-eth0
ip netns exec h2 ip link set h2-eth0 up
ip netns exec leaf2 ip link set l2-h2 up

# Leaf-1 VTEP
ip netns exec leaf1 ip link add br10010 type bridge
ip netns exec leaf1 ip link set br10010 up
ip netns exec leaf1 ip link add vxlan10010 type vxlan \
  id 10010 local 10.0.0.1 dstport 4789
ip netns exec leaf1 ip link set vxlan10010 master br10010
ip netns exec leaf1 ip link set l1-h1 master br10010
ip netns exec leaf1 ip link set vxlan10010 up
ip netns exec leaf1 bridge fdb append 00:00:00:00:00:00 dev vxlan10010 dst 10.0.0.2

# Leaf-2 VTEP
ip netns exec leaf2 ip link add br10010 type bridge
ip netns exec leaf2 ip link set br10010 up
ip netns exec leaf2 ip link add vxlan10010 type vxlan \
  id 10010 local 10.0.0.2 dstport 4789
ip netns exec leaf2 ip link set vxlan10010 master br10010
ip netns exec leaf2 ip link set l2-h2 master br10010
ip netns exec leaf2 ip link set vxlan10010 up
ip netns exec leaf2 bridge fdb append 00:00:00:00:00:00 dev vxlan10010 dst 10.0.0.1
```

## Step 3: Test Connectivity and Inspect Encapsulation

Run an end-to-end full-frame `1500`-byte (`1472` ICMP payload + `28` IP/ICMP) ping from `h1` to `h2` with the `DF` bit set:

```bash
sudo ip netns exec h1 ping -c 3 -M do -s 1472 10.10.10.12
```

Capture VXLAN packets on the `spine` namespace to observe the outer IP (`10.0.0.1 -> 10.0.0.2`), UDP destination port `4789`, VNI `10010`, and inner ICMP frame:

```bash
sudo ip netns exec spine tcpdump -ni sp-l1 -c 4 udp port 4789
```

Check the dynamically learned MAC-to-VTEP mappings on `leaf1`:

```bash
sudo ip netns exec leaf1 bridge fdb show dev vxlan10010
```

Expected output shows `00:00:00:00:00:00 dst 10.0.0.2` (BUM flood entry) alongside `h2`'s learned MAC mapped to `dst 10.0.0.2`.

## Step 4: Observe an Underlay MTU Blackhole

To see how underlay MTU truncation breaks overlays silently, drop `sp-l1` MTU to `1500` on the spine and repeat the test:

```bash
sudo ip netns exec spine ip link set sp-l1 mtu 1500
# Small pings succeed:
sudo ip netns exec h1 ping -c 2 -M do -s 64 10.10.10.12
# Full 1500-byte frames fail silently (100% packet loss):
sudo ip netns exec h1 ping -c 2 -M do -s 1472 10.10.10.12
```

Small control-plane checks (`ping`, ARP, TCP SYN) pass while bulk data stalls—the classic VXLAN MTU blackhole signature. Restore `mtu 1550` on `sp-l1` to recover.

## Cleanup

Delete all five namespaces to remove every virtual interface and route cleanly:

```bash
for ns in spine leaf1 leaf2 h1 h2; do
  sudo ip netns del "$ns"
done
```
