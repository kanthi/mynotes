---
title: ICMP & Path MTU
---

# ICMP & Path MTU

Every physical or tunnel interface enforces a Maximum Transmission Unit (MTU)—the largest Layer 3 IP packet (header plus payload) it can transmit in a single frame. When a path traverses multiple links with different MTUs, the smallest MTU along the path becomes the Path MTU (PMTU). Internet Control Message Protocol (ICMP) carries both path diagnostics and the signaling required for endpoints to discover that PMTU without silent packet loss.

## Link MTU, Encapsulation Overhead, and MSS

Standard Ethernet carries a 1500-byte Layer 3 payload. Overlay tunnels, VPNs, and carrier encapsulations subtract header bytes from that budget:

| Encapsulation / Link | Overhead | Typical Effective MTU |
| :--- | :--- | :--- |
| Standard Ethernet | 0 B | 1500 B |
| PPPoE | 8 B | 1492 B |
| GRE (IPv4) | 24 B | 1476 B |
| VXLAN (IPv4) | 50 B | 1450 B |
| WireGuard (IPv4 / IPv6) | 60 B / 80 B | 1440 B / 1420 B |
| IPsec Tunnel (AES-GCM, NAT-T) | ~62–76 B | 1420–1438 B |

For TCP, the **Maximum Segment Size (MSS)** specifies the largest TCP payload a host is willing to receive. Because MSS excludes IP and TCP headers:

- **IPv4 over 1500-byte Ethernet:** `1500 - 20 (IPv4) - 20 (TCP) = 1460` bytes (minus 12 bytes if TCP timestamps are enabled, yielding 1448 bytes of application data).
- **IPv6 over 1500-byte Ethernet:** `1500 - 40 (IPv6) - 20 (TCP) = 1440` bytes.

## IPv4 vs. IPv6 Fragmentation and PMTUD

Path MTU Discovery (PMTUD) relies on routers rejecting oversized packets with an ICMP error instead of silently dropping them:

- **IPv4 (RFC 1191):** Modern stacks set the Don't Fragment (`DF`) bit in the IPv4 header on TCP and most UDP packets. When a router receives a packet with `DF=1` that exceeds the egress interface MTU, it drops the packet and returns **ICMP Type 3, Code 4** (*Fragmentation Needed and Don't Fragment was Set*), embedding the egress link's MTU in the Next-Hop MTU field. If `DF=0`, the IPv4 router fragments the packet itself—a costly operation often disabled or rate-limited on modern hardware.
- **IPv6 (RFC 8201):** Routers **never** fragment IPv6 packets in transit. Any router encountering an oversized packet drops it and returns **ICMPv6 Type 2** (*Packet Too Big*) with the egress MTU. IPv6 requires every link to support at least a 1280-byte MTU; if fragmentation is needed, only the source host may insert an IPv6 Fragment extension header.

```text
Sender (MTU 1500)            Router (egress MTU 1420)           Receiver
     |                                  |                            |
     |--- 1500B IP packet (DF=1) ------>|                            |
     |                                  | (1500 > 1420: drop)        |
     |<-- ICMP Type 3 Code 4 (MTU 1420)-|                            |
     |                                  |                            |
     |--- 1420B IP packet (DF=1) ----------------------------------->|
```

## ICMP Diagnostics and Rate Limiting

ICMP is the control-plane companion to IP (`ip_proto=1` for ICMPv4, `ip_proto=58` for ICMPv6). Beyond PMTUD, key types include:

| Protocol | Type / Code | Meaning |
| :--- | :--- | :--- |
| ICMPv4 | Type 8 / 0 | Echo Request / Echo Reply (`ping`) |
| ICMPv4 | Type 11 / 0 | Time Exceeded — TTL expired in transit (`traceroute`) |
| ICMPv4 | Type 3 / 3 | Destination Unreachable — Port Unreachable (UDP `traceroute`) |
| ICMPv4 | Type 3 / 4 | Fragmentation Needed and DF Set (PMTUD) |
| ICMPv6 | Type 128 / 129 | Echo Request / Echo Reply |
| ICMPv6 | Type 2 / 0 | Packet Too Big (PMTUD) |
| ICMPv6 | Type 3 / 0 | Time Exceeded — Hop Limit exceeded |
| ICMPv6 | Type 133–136 | Router/Neighbor Solicitation & Advertisement (NDP) |

Linux rate-limits outgoing ICMP error messages to protect the router CPU from packet floods. By default, `net.ipv4.icmp_ratelimit` is `1000` (milliseconds, or token-bucket tuned depending on kernel version) and `net.ipv4.icmp_ratemask` selects which types are throttled (`6168` covers Dest Unreachable, Source Quench, Time Exceeded, and Parameter Problem).

> [!WARNING]
> Because routers rate-limit ICMP Time Exceeded, packet loss at an intermediate hop in `mtr` or `traceroute` that does **not** persist to the final destination indicates control-plane ICMP throttling on that router, not data-plane packet loss.

## Probing Path MTU and Clamping MSS on Linux

Use `ping` with `DF` forced (`-M do`) to measure the exact PMTU to a destination manually:

```bash
# IPv4: 1472 payload + 20 IP + 8 ICMP = 1500 bytes
ping -M do -s 1472 -c 2 198.51.100.10

# Probe a WireGuard tunnel (1420 MTU -> 1392 max ICMP payload)
ping -M do -s 1392 -c 2 198.51.100.10

# IPv6: 1452 payload + 40 IPv6 + 8 ICMPv6 = 1500 bytes
ping -6 -M do -s 1452 -c 2 2001:db8::10
```

Alternatively, `tracepath` (from `iputils`) automates PMTU discovery hop by hop:

```bash
tracepath -n 198.51.100.10
```

On VPN gateways and tunnel endpoints where endpoints behind broken firewalls cannot receive ICMP errors, clamp TCP MSS dynamically to the egress route's MTU using `nftables`:

```text
table inet filter {
    chain forward {
        type filter hook forward priority filter; policy accept;
        tcp flags syn / syn,rst tcp option maxseg size set rt mtu
    }
}
```

## Production Failure Modes

- **Over-aggressive ICMP filtering:** Blocking all ICMPv4 or ICMPv6 at a perimeter firewall breaks PMTUD (and in IPv6, breaks Neighbor Discovery completely). Always permit ICMPv4 Type 3 Code 4 (and Type 11) and ICMPv6 Types 1, 2, 3, 4, plus link-local NDP Types 133–136.
- **Layer 2 MTU mismatch (no ICMP generated):** If a host NIC is configured for 9000-byte jumbo frames (`ip link set eth0 mtu 9000`) while an intermediate L2 switch port remains at 1500 bytes, the switch silently drops oversized Ethernet frames at Layer 2. No router is involved, so **zero** ICMP Type 3 Code 4 messages are ever generated.
- **Asymmetric path MTU:** Forward traffic traverses a 1500-byte path while return traffic traverses a 1420-byte tunnel. If the firewall on the return path drops ICMP from the tunnel router or fails to rewrite the outer/inner headers consistently, large responses stall while small health checks pass.
