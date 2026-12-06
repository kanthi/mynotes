---
title: 'WireGuard and MTU: Where the 1420 Comes From, Padding, and Silent Fragmentation'
---

# WireGuard and MTU: Where the 1420 Comes From, Padding, and Silent Fragmentation

WireGuard's default interface MTU of **1420 bytes** is not arbitrary: it is the exact maximum payload size that fits inside a standard 1500-byte Ethernet frame when wrapped in IPv6 + UDP + WireGuard headers. When the underlay path MTU drops below 1500 bytes (PPPoE at 1492, LTE/5G at 1428, cloud VPCs, or nested tunnels) and Path MTU Discovery (PMTUD) fails, packets either fragment silently—cutting throughput and increasing CPU load—or blackhole entirely when `DF` (Don't Fragment) is set and ICMP "Fragmentation Needed" is filtered.

![WireGuard MTU byte-by-byte header budget over IPv4 and IPv6 underlays and underlay shrinkage](../../images/diagram-wireguard-mtu.svg)

## Exact Header Arithmetic: Why 1420?

WireGuard encapsulates every inner IP packet inside a **UDP datagram** over either IPv4 or IPv6. Because a peer's endpoint can roam between IPv4 and IPv6, WireGuard sizes its default MTU for the **worst-case (IPv6) outer header**:

| Header Layer | IPv4 Underlay (bytes) | IPv6 Underlay (bytes) |
| :--- | :---: | :---: |
| Outer IP Header | 20 | 40 |
| Outer UDP Header | 8 | 8 |
| WireGuard Transport Header (Type + Receiver Index + Counter) | 16 | 16 |
| WireGuard AEAD Tag (Poly1305) | 16 | 16 |
| **Total WireGuard Overhead** | **60** | **80** |
| **Max Inner MTU on 1500-byte Ethernet** | **1440** | **1420** |

The 16-byte WireGuard transport header plus 16-byte Poly1305 authentication tag equals **32 bytes** of fixed WireGuard encapsulation overhead. Adding 8 bytes for UDP yields **40 bytes** before the outer IP header:
- Over **IPv4**: $1500 - (20 + 8 + 32) = 1440$ bytes.
- Over **IPv6**: $1500 - (40 + 8 + 32) = 1420$ bytes.

Using **1420** as the default ensures a packet never exceeds 1500 bytes even if the tunnel runs over an IPv6 underlay.

## 16-Byte ChaCha20-Poly1305 Padding

Unlike block ciphers (such as AES-CBC) that pad to block boundaries, ChaCha20 is a stream cipher. However, WireGuard intentionally pads every encapsulated inner IP packet's length up to the **next multiple of 16 bytes** (`0` to `15` zero bytes) before encrypting it. This obscures exact packet-size fingerprints (for example, distinguishing small interactive keystrokes or DNS queries from control frames) against passive traffic analysis.

```text
Inner packet = 1420 bytes
1420 mod 16  = 12  ──▶  +4 bytes of padding  ──▶  1424 bytes encrypted payload
Total outer IPv6 packet = 40 (IPv6) + 8 (UDP) + 32 (WG) + 1424 = 1504 bytes!
```

> [!WARNING]
> **The 1420 + padding edge case**: A 1420-byte inner packet pads to **1424 bytes**, which adds **4 bytes** to the outer packet (`1484` over IPv4, **`1504` over IPv6**). If your underlay is strict 1500-byte IPv6 without jumbo frames, a 1420-byte inner packet can still trigger IPv6 outer fragmentation! Setting `MTU = 1412` (or `1408`, a clean multiple of 16) eliminates padding overflow on 1500-byte IPv6 underlays: $1408 + 80 = 1488 \le 1500$.

## Silent Outer Fragmentation and PMTUD Blackholes

When an inner packet is too large for the underlay path:

- **Over IPv4**: Linux clears the `DF` (Don't Fragment) bit on WireGuard's *outer* UDP packets by default (`ignore_df` behavior in UDP encapsulation), or fragments the outer UDP datagram if the underlay MTU is smaller than `1420 + 60 = 1480`. The tunnel *appears* to work, but every large TCP segment splits into two outer IP fragments: one 1480-byte packet and one tiny 40-byte fragment. Packet-per-second load doubles, out-of-order reassembly stalls TCP, and firewalls that drop IP fragments kill the stream.
- **Over IPv6**: Routers in the middle of the internet **never fragment IPv6 packets**. If the outer IPv6 packet exceeds a link's MTU (for example, a PPPoE link at 1492), the router drops it and sends an ICMPv6 `Packet Too Big` back to the WireGuard host. If a firewall drops ICMPv6 Type 2, the connection hangs silently after the TLS handshake ("TLS stall" or "SSH hangs after banner").

## Calculating Safe Tunnel MTU for Restricted Underlays

Always subtract **80 bytes** (IPv6 underlay) or **60 bytes** (IPv4-only underlay) plus any nested encapsulation from your measured underlay Path MTU, then round down to a multiple of 16:

| Underlay Scenario | Underlay MTU | Safe WireGuard MTU (IPv4-only) | Safe WireGuard MTU (Dual-Stack / IPv6) |
| :--- | :---: | :---: | :---: |
| Standard Ethernet | 1500 | 1440 | 1412 (or 1420) |
| PPPoE DSL / Fiber | 1492 | 1432 | 1412 |
| 4G LTE / 5G Mobile | 1428 | 1368 | 1344 |
| Cloud Overlay / GRE | 1400 | 1340 | 1320 |
| Nested WireGuard-in-WireGuard | 1420 | 1360 | 1340 |

### Measuring Actual Underlay Path MTU

Before guessing `MTU`, measure the real underlay MTU to your peer's public IP with `ping -M do` (Linux):

```bash
# Binary search for max unfragmented ICMP payload; add 28 (20 IP + 8 ICMP) for IPv4 MTU
ping -M do -s 1472 -c 3 198.51.100.20   # 1472 + 28 = 1500
ping -M do -s 1464 -c 3 198.51.100.20   # 1464 + 28 = 1492 (PPPoE)
```

For IPv6 underlays:

```bash
# Add 48 (40 IPv6 + 8 ICMPv6) to payload size
ping -6 -M do -s 1452 -c 3 2001:db8::20  # 1452 + 48 = 1500
```

## TCP MSS Clamping as Defense-in-Depth

Even with `MTU = 1380` configured on `wg0`, remote LAN hosts behind the gateway still believe their Ethernet MTU is 1500 and advertise `MSS = 1460` in TCP `SYN` packets. If ICMP `Fragmentation Needed` is blocked on the LAN or internet path, those hosts will never learn to shrink their segments.

Clamp TCP `SYN` MSS dynamically to the outgoing route's MTU (`rt mtu`) in `nftables` on the gateway:

```text
table inet mangle {
    chain forward {
        type filter hook forward priority mangle; policy accept;
        oifname "wg*" tcp flags syn tcp option maxseg size set rt mtu
        iifname "wg*" tcp flags syn tcp option maxseg size set rt mtu
    }
}
```

Verify that `MSS` is rewritten on forwarded connections using `tcpdump`:

```bash
sudo tcpdump -ni wg0 'tcp[tcpflags] & tcp-syn != 0'
```

You should see `options [mss 1380,...]` (i.e., `MTU - 40` for IPv4 or `MTU - 60` for IPv6) on `SYN` packets crossing the tunnel, eliminating PMTUD blackholes and silent outer fragmentation.
