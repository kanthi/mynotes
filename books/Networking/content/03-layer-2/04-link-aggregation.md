---
title: Link Aggregation
---

# Link Aggregation

Bundling multiple physical Ethernet interfaces into a single logical interface increases aggregate bandwidth, provides sub-second link-level redundancy, and presents a single Layer 2 port to Spanning Tree Protocol so redundant parallel links are not blocked. Link Aggregation operates under **IEEE 802.1AX** (formerly 802.3ad) using either static configuration or the **Link Aggregation Control Protocol (LACP)**.

## Static LAG vs. LACP (IEEE 802.1AX)

A static LAG (`mode=balance-xor` on Linux, `mode on` on network switches) bundles member ports without exchanging control frames. If one side is misconfigured—for example, a port is patched into the wrong switch or one end drops out of the bundle—the peer continues hashing frames onto the broken link, silently blackholing traffic.

**LACP** solves this by exchanging **LACPDUs** (destination multicast MAC `01:80:C2:00:00:02`, EtherType `0x8809`) between the **Actor** (local switch/host) and **Partner** (remote peer). A member port is only allowed to carry traffic (`Collecting` and `Distributing`) when both sides agree on the operational parameters:

- **System ID:** 2-byte System Priority + 6-byte System MAC. Both ends must see a consistent System ID across all ports in the bundle.
- **Operational Key:** Derived from port speed, duplex, and administrative group configuration. A `10G` port and a `25G` port cannot share the same active LACP bundle.
- **Actor/Partner State Flags:**
  - `Activity` (`1` = Active, `0` = Passive): Active ports initiate LACPDUs; Passive ports only respond. Always configure **Active/Active** in production; Passive/Passive never forms a bundle.
  - `Timeout` (`1` = Short/Fast, `0` = Long/Slow): Fast LACP sends LACPDUs every `1` second and declares a member dead after `3` seconds (`3` missed PDUs). Slow LACP uses `30` seconds / `90` seconds.
  - `Aggregation`, `Synchronization`, `Collecting`, `Distributing`: Indicate the port is eligible and actively forwarding.

> [!TIP]
> Standardize on **LACP Active** with **Fast (`1s` / `3s`) timers** between switches and servers. Use Slow (`30s` / `90s`) timers only when connecting to hypervisors or appliances with high control-plane CPU jitter where 1-second LACPDU drops cause spurious link flaps.

## Hash-Based Load Balancing and Polarization

Ethernet link aggregation never stripes packets of a single TCP or UDP flow round-robin across physical links, because differential queuing or propagation delay between links would deliver packets out of order and trigger spurious TCP fast-retransmits. Instead, the transmitting NIC or switch hashes deterministic header fields modulo the number of active member links:

$$\text{egress\_port} = \text{hash}(\text{tuple}) \bmod N_{\text{active}}$$

Common hash policies include:

| Policy | Fields Hashed | Best Use Case |
| :--- | :--- | :--- |
| `layer2` | Src/Dst MAC, EtherType, VLAN | Pure L2 switching with many MACs; poor for routed gateway traffic |
| `layer2+3` | MACs + Src/Dst IP | General-purpose routing; fails when all traffic is a single IP-to-IP tunnel |
| `layer3+4` | Src/Dst IP + Src/Dst TCP/UDP Port | **Production default** for servers and L3 switches; distributes parallel flows |
| `encap3+4` | Inner IP + Inner L4 ports (VXLAN/GRE) | Essential for overlay/tunnel traffic where outer headers are identical |

### Limitations of Static Hashing

- **Single-Flow Cap:** A single TCP connection or IPsec tunnel cannot exceed the speed of **one** physical member link. A `4x 25G` LACP bundle provides `100G` aggregate capacity for many flows, not `100G` for a single flow.
- **Hash Polarization:** If every switch tier uses the exact same hash seed and fields, traffic that hashes to link `0` at Tier 1 often hashes to link `0` again at Tier 2, leaving parallel links underutilized. Modern switches mitigate this by incorporating a per-chassis **hash seed** (e.g., chassis MAC) or symmetric resilient hashing.
- **Elephant Flow Pinning:** One long-lived elephant flow (e.g., database replication or storage backup) can saturate a single member while other members sit idle. **Dynamic Load Balancing (DLB)** / flowlet switching on modern ASICs (Broadcom Tomahawk/Trident, Spectrum) reassigns flowlets during inter-packet gaps (`>100 µs`) to avoid reordering while balancing congested links.

## Multi-Chassis Link Aggregation (MC-LAG and EVPN-MH)

Standard 802.1AX requires all member ports of a LAG to terminate on the same logical System ID. To survive an entire switch failure without blocking a link via STP, data centers use two approaches:

1. **MC-LAG / MLAG / vPC:** Two physical switches share a dedicated **peer-link** and an out-of-band **keepalive** link, spoofing an identical LACP System ID toward downstream servers. If the peer-link fails while both switches remain alive (**split-brain**), both switches could forward traffic independently or blackhole asymmetric flows. Keepalive protocols resolve split-brain by shutting down all MLAG ports on the secondary switch.
2. **EVPN Multihoming (RFC 7432 / RFC 8365):** Replaces proprietary MLAG protocols and eliminates the dedicated peer-link. Leaf switches share an **Ethernet Segment Identifier (ESI)** and derived LACP System ID. BGP EVPN Type-1 (Ethernet Auto-Discovery) and Type-4 (Ethernet Segment) routes coordinate Designated Forwarder (DF) election for BUM traffic and aliasing for ECMP unicast forwarding across up to 4+ leaf switches.

## Runnable Linux LACP Configuration

On Linux hosts, the kernel `bonding` driver implements 802.3ad LACP. You can test LACP negotiation between two namespaces using `veth` pairs:

```bash
#!/usr/bin/env bash
set -euo pipefail

ip netns add hostA
ip netns add swB

# Create two parallel links
ip link add a0 netns hostA type veth peer name b0 netns swB
ip link add a1 netns hostA type veth peer name b1 netns swB

configure_bond() {
  local ns=$1 if0=$2 if1=$3 ip_cidr=$4
  ip -n "$ns" link add bond0 type bond \
    mode 802.3ad \
    lacp_rate fast \
    xmit_hash_policy layer3+4 \
    miimon 100 \
    min_links 1
  ip -n "$ns" link set "$if0" master bond0
  ip -n "$ns" link set "$if1" master bond0
  ip -n "$ns" link set bond0 up
  ip -n "$ns" addr add "$ip_cidr" dev bond0
}

configure_bond hostA a0 a1 10.10.0.1/24
configure_bond swB   b0 b1 10.10.0.2/24

sleep 3
ip netns exec hostA cat /proc/net/bonding/bond0 | grep -E "Bonding Mode|LACP rate|Aggregator ID|Slave Interface|MII Status|Partner"
ip netns exec hostA ping -c 3 10.10.0.2
```

Verify that both interfaces share the same `Aggregator ID` and report a non-zero `Partner` MAC address. Clean up with `ip netns del hostA && ip netns del swB`.

### Production Netplan / systemd-networkd Example

For persistent server deployments on Ubuntu/Debian (Netplan) or systemd-networkd:

```yaml
network:
  version: 2
  ethernets:
    eno1:
      mtu: 9000
    eno2:
      mtu: 9000
  bonds:
    bond0:
      interfaces: [eno1, eno2]
      mtu: 9000
      parameters:
        mode: 802.3ad
        lacp-rate: fast
        mii-monitor-interval: 100
        transmit-hash-policy: layer3+4
      addresses:
        - 192.0.2.10/24
```

## Failure Modes and Diagnostics

- **LACP Individual / Fallback Mode Misconfiguration:** Switches often offer an `lacp fallback` (or `suspend-individual` disabled) mode so a single port can pass DHCP/PXE traffic before the OS loads its bonding driver. If left enabled on a two-port LAG where one port has a bad transceiver, the switch may treat the non-negotiating port as a standalone access port, causing duplicate MACs or STP loops. Disable fallback on production multi-NIC trunks unless strictly required for PXE provisioning.
- **Silent Partial-Member Degradation:** If a dirty fiber optic connector drops 5% of frames on `eth1` while keeping physical carrier (`UP`) and passing small `124`-byte LACPDUs, LACP keeps `eth1` in `Distributing` state. Half of all hashed flows suffer severe TCP packet loss while the other half run cleanly. Diagnose this by checking per-member interface counters (`ethtool -S eth1 | grep -iE 'err|drop|crc'`) rather than aggregate `bond0` counters.
- **MTU and Speed Mismatches:** Adding a member port with MTU `1500` to a `9000`-byte bond or mixing `10G` and `25G` optics prevents the port from entering `Synchronization` (`Partner` stays `00:00:00:00:00:00`). Always inspect `/proc/net/bonding/bond0` or `show lacp neighbor` to confirm both `Actor` and `Partner` keys match.
