---
title: Why Encapsulate
---

# Why Encapsulate

Encapsulation wraps a complete packet or Ethernet frame inside another transport header so that an intermediate network—the **underlay**—forwards traffic without inspecting or understanding the **overlay** payload. Every tunnel protocol, from GRE and VXLAN to WireGuard, IPsec ESP, and MPLS, solves at least one of four structural constraints in IP networks:

1. **Non-routable or overlapping addressing**: Private RFC 1918 prefixes (`10.0.0.0/8`, `192.168.0.0/16`), Carrier-Grade NAT (`100.64.0.0/10`), or multi-tenant VPCs with identical CIDRs cannot traverse the public Internet or a shared core natively.
2. **Protocol or layer mismatch**: Carrying Layer 2 Ethernet frames (ARP, broadcast, multicast, VLAN tags) across a Layer 3 routed fabric, or carrying IPv6 over an IPv4-only transit provider.
3. **Policy and cryptographic isolation**: Underlay routers forward on outer headers alone, while inner payloads remain encrypted and authenticated end-to-end (IPsec, WireGuard, OpenVPN, MASQUE).
4. **Path decoupling and traffic engineering**: Decoupling the logical topology seen by workloads from the physical hop-by-hop shortest path chosen by underlay IGP/BGP.

![Underlay IP fabric carrying isolated virtual overlay networks across routed hops](../../images/diagram-underlay-overlay.svg)

## Underlay vs. Overlay Architecture

The underlay provides reachability between **tunnel endpoints** (also called VTEPs in VXLAN or PE routers in MPLS). The overlay defines the virtual topology—point-to-point links, full-mesh WireGuard peers, or EVPN Layer 2/Layer 3 fabrics—that endpoints see.

```text
+-------------------------------------------------------------------+
| Overlay (Virtual Network)                                         |
|   Host A (10.200.1.10)  <====================>  Host B (10.200.2.10)|
|   Sees 1 hop across tunnel interface (tun0 / wg0 / vxlan100)      |
+-------------------------------------------------------------------+
          |                                           ^
          v  Encapsulate                   Decapsulate|
+-------------------------------------------------------------------+
| Underlay (Physical / Routed Transit)                              |
|   R1 (198.51.100.1) ---> Core Routers ---> R2 (203.0.113.2)       |
|   Forwards strictly on outer IP/UDP/ESP/MPLS headers              |
+-------------------------------------------------------------------+
```

Because the underlay never parses the inner header, underlay routers do not need routes for `10.200.1.0/24` or `10.200.2.0/24`. Only the tunnel endpoints maintain overlay state. This separation is what allows a data center leaf-spine fabric to run simple ECMP IPv4/IPv6 in the underlay while supporting thousands of overlapping tenant VRFs in the overlay.

## Anatomy of Encapsulation Overhead

Every encapsulation layer prepends headers (and sometimes trailers) to the original payload, reducing the **Maximum Transmission Unit (MTU)** available to the inner packet.

![Packet structure showing outer L2, outer IP, transport or tunnel shim, and inner payload headers](../../images/diagram-encapsulation.svg)

The table below compares common 2025-2026 encapsulation formats over an IPv4 and IPv6 underlay assuming a standard 1500-byte Ethernet underlay MTU:

| Protocol | Outer Headers | Overhead (IPv4 Underlay) | Overhead (IPv6 Underlay) | Max Inner IP MTU (1500B Underlay) |
| :--- | :--- | :--- | :--- | :--- |
| **GRE** | Outer IP + 4B GRE | 24 bytes | 44 bytes | 1476 B (v4) / 1456 B (v6) |
| **VXLAN** | Outer IP + 8B UDP + 8B VXLAN + 14B Inner Eth | 50 bytes | 70 bytes | 1450 B (v4) / 1430 B (v6) |
| **GENEVE** | Outer IP + 8B UDP + 8B+ Geneve + 14B Inner Eth | 50+ bytes | 70+ bytes | 1450 B or less |
| **WireGuard** | Outer IP + 8B UDP + 32B WG + 16B Poly1305 tag | 60 bytes (incl. padding) | 80 bytes | 1440 B (v4) / 1420 B (v6) |
| **IPsec ESP (AES-GCM)** | Outer IP + 8B ESP + 8B IV + 16B ICV + pad | ~52–60 bytes (+8B UDP NAT-T) | ~72–80 bytes | ~1440 B (v4) / ~1420 B (v6) |
| **MPLS (2 labels)** | 8B MPLS stack (no outer IP) | 8 bytes | 8 bytes | 1492 B |

> [!IMPORTANT]
> When encapsulating an **Ethernet frame** (VXLAN, Geneve, L2TPv3), the 14-byte inner Ethernet header is part of the overhead. To carry a standard 1500-byte inner IP packet without fragmentation, the underlay fabric must run jumbo frames (typically MTU 1550+ or 9000/9216 bytes).

## Hardware Offload and NIC Mechanics

Software encapsulation on modern Linux kernels is fast, but high-throughput links (25G/100G/400G) rely on NIC hardware offloads so checksums and segmentation remain in silicon rather than consuming CPU cycles.

### Checksum and Segmentation Offloads

When a host sends a 64 KB TCP stream over `vxlan100`, **Generic Segmentation Offload (GSO)** or **TCP Segmentation Offload (TSO)** delays splitting the payload into MTU-sized segments until the last possible moment.

- **UDP Tunnel Offload (`tx-udp_tnl-segmentation`)**: Modern NICs (Mellanox ConnectX-5/6/7, Intel E810) parse VXLAN and Geneve outer UDP headers, slice the inner TCP payload into MSS-sized chunks, and compute both inner TCP and outer IP checksums in hardware.
- **Crypto Inline Offload**: NICs with IPsec/PSP/TLS inline offload perform AES-GCM encryption in the NIC TX/RX pipeline, allowing TSO to continue functioning on encrypted flows.
- **Outer UDP Source Port Entropy**: Stateless tunnels like VXLAN and Geneve hash the inner 5-tuple into the **outer UDP source port** (`49152–65535`). Without this entropy, every inner flow would share the same outer 5-tuple, collapsing underlay ECMP onto a single physical link.

Check active tunnel offloads on a Linux NIC with `ethtool`:

```bash
ethtool -k eth0 | grep -E 'udp_tnl|esp|gso|tso'
```

```text
tx-udp_tnl-segmentation: on
tx-udp_tnl-csum-segmentation: on
tx-esp-segmentation: off [fixed]
generic-segmentation-offload: on
tcp-segmentation-offload: on
```

## Hands-On: Observing Encapsulation in Linux Namespaces

You can build a minimal GRE tunnel between two network namespaces on a single Linux host and inspect the exact byte layout on the underlay veth pair.

```bash
#!/usr/bin/env bash
set -euo pipefail

# Clean up on exit
cleanup() {
  ip netns del ns-a 2>/dev/null || true
  ip netns del ns-b 2>/dev/null || true
}
trap cleanup EXIT

ip netns add ns-a
ip netns add ns-b

# Underlay veth pair: 192.0.2.1/30 <-> 192.0.2.2/30
ip link add veth-a type veth peer name veth-b
ip link set veth-a netns ns-a
ip link set veth-b netns ns-b

ip -n ns-a addr add 192.0.2.1/30 dev veth-a
ip -n ns-a link set veth-a up
ip -n ns-b addr add 192.0.2.2/30 dev veth-b
ip -n ns-b link set veth-b up

# Overlay GRE tunnel: 10.200.0.1/30 <-> 10.200.0.2/30
ip -n ns-a link add gre0 type gre local 192.0.2.1 remote 192.0.2.2 ttl 64
ip -n ns-a addr add 10.200.0.1/30 dev gre0
ip -n ns-a link set gre0 mtu 1476 up

ip -n ns-b link add gre0 type gre local 192.0.2.2 remote 192.0.2.1 ttl 64
ip -n ns-b addr add 10.200.0.2/30 dev gre0
ip -n ns-b link set gre0 mtu 1476 up

# Capture 2 packets on the underlay while pinging the overlay
ip netns exec ns-a tcpdump -ni veth-a -c 2 -vv proto 47 &
TCPDUMP_PID=$!
sleep 0.5

ip netns exec ns-a ping -c 1 -M do -s 1448 10.200.0.2
wait $TCPDUMP_PID
```

Notice `-M do -s 1448`: `1448` bytes of ICMP payload + `8` bytes ICMP header + `20` bytes inner IPv4 header = `1476` bytes, which fits inside the `1476`-byte GRE MTU (`1476 + 24 = 1500` bytes on `veth-a`). Increasing `-s` to `1449` immediately fails with `Message too long` (`EMSGSIZE`) because the Don't Fragment (DF) bit prevents silent fragmentation.

## Production Failure Modes

### 1. MTU Black Holes and Broken PMTUD

When an intermediate router has an MTU smaller than the encapsulated packet size and drops it with `ICMP Fragmentation Needed` (Type 3, Code 4 in IPv4) or `ICMPv6 Packet Too Big` (Type 2), two failure modes occur:

- **Underlay ICMP filtering**: Firewalls that block ICMP drop the `Packet Too Big` feedback before it reaches the tunnel endpoint.
- **Unroutable inner ICMP**: If the tunnel endpoint fails to copy or translate the outer Path MTU reduction back to the inner flow, the sender keeps transmitting 1500-byte segments that silently vanish.

**Mitigation**: Set explicit overlay MTUs (e.g., `1420` for WireGuard, `1400` for IPsec over unknown WANs), clamp TCP MSS on the tunnel interface (`iptables`/`nftables` `tcp flags syn tcp option maxseg size set rt mtu`), or raise the underlay MTU to 9000 inside controlled data centers.

### 2. Recursive Tunnel Routing Loops

If the overlay default route (`0.0.0.0/0` or `::/0`) points into the tunnel interface (`tun0` or `wg0`), and the tunnel's own encapsulated outer packets match that same default route instead of the physical WAN gateway, the kernel enters a recursive encapsulation loop until the packet exceeds MTU or hits `eloop`.

**Mitigation**: Always bind tunnel outer traffic to a specific routing table or `fwmark` (`ip rule`), or install an explicit `/32` (or `/128`) host route for the remote tunnel endpoint via the physical underlay gateway before bringing up the overlay default route. See [Site-to-Site Tunnels](02-site-tunnels.md) and [WireGuard MTU and Fragmentation](02e-wireguard-mtu-and-fragmentation.md) for concrete routing-policy configurations.

### 3. ECMP Polarization

Tunnels that use fixed outer 5-tuples—such as plain GRE without key-based hashing or IPsec ESP over a single SPI—hash every inner TCP/UDP flow onto the same underlay ECMP member link. A single 10G link saturates while parallel 10G links sit idle.

**Mitigation**: Use UDP-encapsulated overlays (VXLAN, Geneve, WireGuard, or IPsec UDP-encap) where the outer source port is derived from a hash of the inner flow's 5-tuple.
