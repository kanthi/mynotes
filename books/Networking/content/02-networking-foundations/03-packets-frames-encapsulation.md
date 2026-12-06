---
title: Packets, Frames, Encapsulation
---

# Packets, Frames, Encapsulation

As application data moves down the network stack, each layer wraps the payload from above in its own control header (and, at Layer 2, a trailing checksum). This process is **encapsulation**. At the receiver—and partially at every intermediate switch or router—headers are validated and stripped in reverse order (**decapsulation**).

## Encapsulation and Protocol Demultiplexing

Every header includes a **next-protocol field** that tells the receiver which parser to invoke next:

```text
┌──────────────┬──────────────┬──────────────┬──────────────────┬─────────┐
│ Ethernet II  │     IPv4     │     TCP      │  Application     │  Eth    │
│ Header (14B) │ Header (20B) │ Header (20B) │  Payload (HTTP)  │ FCS(4B) │
└──────────────┴──────────────┴──────────────┴──────────────────┴─────────┘
  EtherType:       Protocol:      Dst Port:
  0x0800 (IPv4)    6 (TCP)        443 (HTTPS)
```

- **Ethernet II `EtherType`**: `0x0800` (IPv4), `0x0806` (ARP), `0x86DD` (IPv6), `0x8100` (802.1Q VLAN tag).
- **IPv4 `Protocol` / IPv6 `Next Header`**: `1` (ICMP), `6` (TCP), `17` (UDP), `47` (GRE), `58` (ICMPv6), `89` (OSPF).
- **TCP/UDP Destination Port**: `22` (SSH), `53` (DNS), `443` (HTTPS/QUIC), `179` (BGP), `4789` (VXLAN).

Intermediate **Layer 2 switches** inspect only the Ethernet header (and optional 802.1Q tag), leaving IP and TCP untouched. **Layer 3 routers** strip the old Ethernet header, decrement IPv4 `TTL` (or IPv6 `Hop Limit`), recompute the IPv4 header checksum, and wrap the packet in a **new** Ethernet header for the next hop.

## Header Sizes and Byte Layout

Knowing exact header sizes is essential for capacity math, tunnel sizing, and packet-capture decoding:

| Header | Minimum Size | Maximum Size | Key Fields for Troubleshooting |
| :--- | :--- | :--- | :--- |
| **Ethernet II** | 14 B (+ 4 B FCS) | 18 B (+ 4 B FCS with 802.1Q) | `Dst MAC`, `Src MAC`, `EtherType` |
| **IPv4** | 20 B (`IHL=5`) | 60 B (`IHL=15`, with options) | `Total Length`, `Flags (DF/MF)`, `TTL`, `Protocol`, `Src/Dst IP` |
| **IPv6** | 40 B (fixed) | 40 B + Extension Headers | `Payload Length`, `Next Header`, `Hop Limit`, `Src/Dst IP` |
| **TCP** | 20 B (`Data Offset=5`) | 60 B (with options) | `Src/Dst Port`, `Seq`, `Ack`, `Flags`, `Window`, `MSS` |
| **UDP** | 8 B (fixed) | 8 B | `Src/Dst Port`, `Length`, `Checksum` |

## MTU, MSS, and Overlay Overhead Math

**MTU (Maximum Transmission Unit)** is the largest Layer 3 IP packet (including IP header) that a link can carry without fragmentation. Standard Ethernet defaults to an IP MTU of **1500 bytes** (corresponding to a 1514-byte frame before FCS, or 1518 bytes with FCS).

**MSS (Maximum Segment Size)** is the largest Layer 4 TCP payload inside a single IP packet, negotiated in the `SYN` / `SYN-ACK` handshake:

$$\text{TCP MSS (IPv4)} = \text{MTU} - 20\text{ B (IPv4)} - 20\text{ B (TCP)} = 1460\text{ bytes}$$

$$\text{TCP MSS (IPv6)} = \text{MTU} - 40\text{ B (IPv6)} - 20\text{ B (TCP)} = 1440\text{ bytes}$$

### Overlay Encapsulation Tax

Modern cloud VPCs, Kubernetes CNIs, EVPN fabrics, and VPNs encapsulate inner frames inside outer IP/UDP headers, shrinking the available inner MTU:

| Encapsulation / Tunnel | Typical Outer Overhead (IPv4) | Resulting Safe Inner IPv4 MTU | Safe Inner TCP MSS |
| :--- | :--- | :--- | :--- |
| **802.1Q VLAN** | 4 B (L2) | 1500 B (if switch L2 MTU ≥ 1518/1522) | 1460 B |
| **VXLAN** (Outer Eth + IP + UDP + VXLAN) | 50 B | 1450 B | 1410 B |
| **Geneve** (minimum, no options) | 50 B+ | ≤ 1450 B | ≤ 1410 B |
| **WireGuard** (IPv4 outer) | 60 B | 1440 B (1420 B over PPPoE/IPv6) | 1400 B |
| **IPsec ESP (Tunnel, NAT-T)** | 58–74 B | 1420 B | 1380 B |

> [!IMPORTANT]
> Never assume an overlay tunnel has a 1500-byte inner MTU unless the underlying physical fabric runs jumbo frames (e.g., MTU `1600+` or `9000`).

## Inspecting Encapsulated Bytes Live

Capture a single DNS or HTTPS packet with full link-layer and hex/ASCII payload headers:

```bash
# Capture 1 IPv4 TCP packet with Ethernet header (-e) and hex/ASCII dump (-XX)
sudo tcpdump -ni eth0 -e -XX -c 1 'tcp port 443'

# Query the kernel's cached Path MTU to a remote destination
ip route get 1.1.1.1
```

To test the exact end-to-end Path MTU without fragmentation (`-M do` sets the IPv4 `DF` bit):

```bash
# 1472 bytes ICMP payload + 20B IP + 8B ICMP = 1500B total IP packet
ping -M do -s 1472 -c 3 1.1.1.1

# Test a 1420B tunnel path (1420 - 28 = 1392B payload)
ping -M do -s 1392 -c 3 1.1.1.1
```

## Failure-Mode Analysis

### Path MTU Discovery (PMTUD) Blackhole

- **Symptom**: `ping` and SSH login succeed, but `scp`, `git clone`, or TLS certificate exchange hangs indefinitely after the initial handshake.
- **Cause**: The sender sets `DF=1` (`Don't Fragment`) and transmits 1500-byte packets. An intermediate tunnel link (e.g., MTU 1420) drops them and returns `ICMP Type 3 Code 4 (Fragmentation Needed)` (or `ICMPv6 Type 2 Packet Too Big`), which a misconfigured firewall blocks before it reaches the sender.
- **Fix**: Permit ICMP `frag-needed` / ICMPv6 `packet-too-big` in firewall policies, and configure **TCP MSS clamping** on tunnel gateways (`iptables`/`nftables` `tcp option maxseg size set rt mtu`).

### Fragmentation Reassembly & ECMP Failures

- **Symptom**: Large UDP packets (such as DNSSEC responses or unfragmented-MTU IKEv2) fail intermittently across multi-path networks.
- **Cause**: Only the first IPv4 fragment carries the Layer 4 UDP/TCP ports. ECMP routers hashing on 5-tuple route fragment 1 and fragment 2 differently, or stateful firewalls drop non-initial fragments; losing any single fragment invalidates the entire datagram.
- **Fix**: Avoid IP fragmentation entirely by sizing application payloads and tunnel MTUs cleanly, and in IPv6 note that routers never fragment in flight (see [IPv6 Extension Headers and Fragmentation](06c-ipv6-extension-headers-and-fragmentation.md)).

### Silent Drops from Missing 802.1Q / Overlay Headroom

- **Symptom**: Untranslated frames pass fine, but VLAN-tagged or VXLAN-encapsulated frames drop silently at full 1500-byte packet sizes.
- **Cause**: Adding a 4-byte 802.1Q tag or 50-byte VXLAN header pushes the frame past a switch port's hard L2 MTU limit.
- **Fix**: Configure underlay switch ports for jumbo frames (MTU `9000` or `9216`) in any fabric carrying VLANs, QinQ, or VXLAN.

## Related Chapters

- [TCP/IP and the Layered Stack](02-tcpip-and-layered-models.md)
- [Link Layer and Ethernet](04-link-layer-and-ethernet.md)
- [IPv6 Extension Headers and Fragmentation](06c-ipv6-extension-headers-and-fragmentation.md)
- [ICMP and Path Diagnostics](08-icmp-and-path-diagnostics.md)
