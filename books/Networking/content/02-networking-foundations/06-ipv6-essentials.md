---
title: IPv6 Essentials
---

# IPv6 Essentials

IPv6 expands the address space to 128 bits, eliminates header checksums and in-network fragmentation, and replaces broadcast with targeted multicast. Every modern Linux host enables IPv6 by default, even on IPv4-only LANs, making IPv6 fluency mandatory for troubleshooting dual-stack systems.

## 128-Bit Address Syntax and Canonical Form

An IPv6 address consists of eight 16-bit hexadecimal groups (hextets) separated by colons. RFC 5952 defines the canonical text representation that tools, logs, and databases must use for deterministic matching:

1. **Lowercase hex digits** (`a`–`f`, never `A`–`F`).
2. **Suppress leading zeros** in each hextet (`0db8` → `db8`, `0000` → `0`).
3. **Compress the longest run of consecutive `0` hextets** into `::`—at most once per address. If two runs tie in length, compress the leftmost one.
4. **Never compress a single `0` hextet** into `::` (`2001:db8:0:1::1`, not `2001:db8::1::1` or `2001:db8::1:0:0:0:1` when the right run is longer).

```text
Full:       2001:0DB8:0000:0000:0001:0000:0000:0042
Step 1-2:   2001:db8:0:0:1:0:0:42
Canonical:  2001:db8::1:0:0:42
```

When combining an IPv6 address with a port number, wrap the address in brackets: `[2001:db8::1]:443`.

## Address Types and Scopes

Unlike IPv4, where an interface typically holds one address, an IPv6 interface routinely holds multiple addresses with distinct scopes simultaneously:

| Prefix | Type | Scope | Notes |
|---|---|---|---|
| `::1/128` | Loopback | Host-local | Equivalent to `127.0.0.0/8` |
| `::/128` | Unspecified | None | Used as source before DAD/address assignment completes |
| `fe80::/10` | Link-Local (LLA) | Single L2 link | Auto-configured on every IPv6 interface as `fe80::/64`; never routed |
| `fc00::/7` | Unique Local (ULA) | Site / organization | `fd00::/8` with 40-bit random Global ID (RFC 4193); not globally routed |
| `2000::/3` | Global Unicast (GUA) | Global Internet | Routable public addresses (`2001:db8::/32` reserved for documentation) |
| `ff00::/8` | Multicast | Per-scope nibble | Replaces IPv4 broadcast (`ff02::1` all-nodes, `ff02::2` all-routers) |
| `::ffff:0:0/96` | IPv4-mapped IPv6 | Stack-internal | Represents IPv4 peers in dual-stack `AF_INET6` sockets |

Because `fe80::/64` is identical on every interface, a link-local destination requires a **zone ID** (interface name or index) so the kernel knows which link to transmit on:

```bash
ping -6 fe80::1%eth0
```

## The Fixed 40-Byte IPv6 Header

IPv6 simplifies the Layer 3 header to a fixed 40 bytes by removing options, header length fields, fragmentation fields, and the header checksum:

| Field | Bits | Purpose |
|---|---|---|
| Version | 4 | Always `6` |
| Traffic Class | 8 | DSCP (6 bits) + ECN (2 bits), identical to IPv4 ToS |
| Flow Label | 20 | Pseudo-random per-flow hash (RFC 6437) for stateless ECMP load balancing |
| Payload Length | 16 | Bytes following the 40-byte header (up to 65,535 bytes) |
| Next Header | 8 | Protocol (`6` TCP, `17` UDP, `58` ICMPv6) or first Extension Header |
| Hop Limit | 8 | Decremented per hop (replaces IPv4 TTL); packet dropped if `0` |
| Source Address | 128 | Originator IPv6 address |
| Destination Address | 128 | Recipient IPv6 address |

Two architectural rules follow directly from this header:
- **Routers never fragment IPv6 packets.** Only the originating source may fragment (via the Fragment Extension Header). If a packet exceeds a downstream link's MTU, the router drops it and sends an **ICMPv6 Packet Too Big (Type 2)** message back to the source.
- **Minimum link MTU is 1280 bytes.** Every IPv6-capable link must support at least 1280-byte packets (RFC 8200).

## Interface Identifiers and Subnet Sizing

Every standard IPv6 LAN uses a **`/64` prefix**. The upper 64 bits are the routing prefix; the lower 64 bits are the **Interface Identifier (IID)**. Breaking `/64` on a LAN breaks SLAAC, Neighbor Discovery expectations, and several hardware/OS assumptions.

For point-to-point links between routers, RFC 6164 recommends **`/127`** (two addresses, no subnet-router anycast ambiguity, and immune to Neighbor Cache exhaustion attacks that target `/64` p2p links).

Linux generates `/64` IIDs using three mechanisms:
1. **Stable Opaque IIDs (RFC 7217, default in modern systemd-networkd / NetworkManager)**: A cryptographic hash of `(prefix, interface, secret_key)`. Stable across reboots on the same network, but does not leak the hardware MAC address and changes if the host moves to another network.
2. **Temporary Privacy Addresses (RFC 8981)**: Short-lived random IIDs (`scope global temporary dynamic`) preferred for outbound client connections so external servers cannot track a device across days.
3. **Modified EUI-64 (legacy)**: Embeds the 48-bit MAC with `ff:fe` in the middle and flips the Universal/Local bit (bit 7 of byte 0). Avoid on public-facing clients because it exposes the NIC vendor and device identity.

## Inspecting IPv6 and Dual-Stack Behavior on Linux

```bash
# View IPv6 addresses, scopes, and lifetimes (preferred vs deprecated)
ip -6 addr show

# View IPv6 routing table and verify source-address selection for a target
ip -6 route show
ip -6 route get 2001:4860:4860::8888

# View joined multicast groups (including solicited-node ff02::1:ffXX:XXXX)
ip -6 maddr show dev eth0
```

When a host holds both IPv4 and IPv6 addresses, **RFC 6724** governs source and destination address selection (configured on Linux in `/etc/gai.conf`). By default, native IPv6 global unicast is preferred over IPv4, while IPv4 is preferred over IPv6 Unique Local (`fc00::/7`) to prevent ULA blackholing when talking to dual-stack Internet hosts. Modern browsers and clients layer **Happy Eyeballs v2 (RFC 8305)** on top, racing IPv6 and IPv4 TCP/QUIC connections with a ~250 ms head start for IPv6 so broken IPv6 paths fail over without user-visible stalls.

## Common IPv6 Operational Pitfalls

> [!CAUTION]
> Blanket-dropping ICMPv6 on a firewall breaks IPv6 completely. Unlike IPv4 where blocking ICMP mostly affects `ping`, IPv6 relies on ICMPv6 for Neighbor Discovery (Types 133–136) and Path MTU Discovery (Type 2, Packet Too Big).

| Symptom | Root Cause | Fix |
|---|---|---|
| Connections stall after TLS ClientHello | ICMPv6 Type 2 (Packet Too Big) blocked on path with < 1500 MTU (e.g., PPPoE/WireGuard) | Permit ICMPv6 Types 1, 2, 3, 4 and 128–137 in `nftables`/`iptables` |
| Host prefers IPv4 despite having `fd00::/8` | RFC 6724 ranks `fc00::/7` below IPv4 by default | Use GUA for Internet-facing dual-stack, or adjust `/etc/gai.conf` for internal-only ULA |
| `ping fe80::1` fails with `Invalid argument` | Link-local address missing interface zone ID | Append `%<iface>` (e.g., `fe80::1%eth0`) |

Next: how Linux hosts actually obtain prefixes, gateways, and DNS via [SLAAC, the RA M/O Flags and DHCPv6](06b-slaac-ra-flags-and-dhcpv6.md), and how [IPv6 Extension Headers and Fragmentation](06c-ipv6-extension-headers-and-fragmentation.md) behave on the wire.
