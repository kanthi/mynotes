---
title: 'IPv6 Extension Headers and Fragmentation: What a Linux Host Accepts, Drops
  and Reports'
---

# IPv6 Extension Headers and Fragmentation: What a Linux Host Accepts, Drops and Reports

IPv6 removes variable-length options from the 40-byte base header and moves optional metadata into a linked list of **Extension Headers (EHs)** chained via the `Next Header` field. While clean on paper, extension headers—especially the Fragment Header—interact sharply with Linux kernel security defaults, Path MTU Discovery (PMTUD), and transit router ACLs.

## The Extension Header Chain and RFC 8200 Order

Each extension header carries an 8-bit `Next Header` field pointing to the next header in the chain, terminating at an upper-layer protocol (`6` TCP, `17` UDP, `58` ICMPv6, or `59` No Next Header). RFC 8200 specifies a strict canonical ordering so hardware ASICs and host stacks can parse packets in a single pass:

| Order | Next Header Value | Extension Header | Processed By |
|---|---|---|---|
| 1 | `0` | Hop-by-Hop Options | Every router along the path (historically) and destination |
| 2 | `60` | Destination Options (before Routing) | First destination and each hop in Routing Header |
| 3 | `43` | Routing Header (e.g., SRv6 Type 4) | Listed intermediate nodes and final destination |
| 4 | `44` | Fragment Header (8 bytes) | Destination host only (for reassembly) |
| 5 | `51` | Authentication Header (AH) | Destination / IPsec peer |
| 6 | `50` | Encapsulating Security Payload (ESP) | Destination / IPsec peer |
| 7 | `60` | Destination Options (final) | Final destination only |

> [!WARNING]
> On the public Internet (RFC 9098 / operational measurements), packets carrying Hop-by-Hop Options (`0`), Routing Headers (`43`), or long EH chains are frequently dropped or punted to slow-path CPU queues by transit routers. Keep production Internet-facing IPv6 traffic free of Hop-by-Hop and Routing headers; reserve SRv6 (`Routing Type 4`) for controlled operator domains.

## Hop-by-Hop Options and Router Alert on Linux

Historically, RFC 2460 required every router to inspect Hop-by-Hop Options (`Next Header = 0`), creating a trivial control-plane DoS vector. RFC 8200 relaxed this so routers only inspect Hop-by-Hop if explicitly configured, and Linux treats Hop-by-Hop conservatively:

- **Unknown option action bits**: Each TLV option inside Hop-by-Hop or Destination Options encodes its failure behavior in the top 2 bits of the Option Type:
  - `00`: skip option and continue.
  - `01`: discard packet silently.
  - `10`: discard packet and send ICMPv6 Parameter Problem (Type 4, Code 2).
  - `11`: discard packet and send ICMPv6 Parameter Problem only if destination is not multicast.
- **Router Alert (Option `0x05`)**: Used by MLD (Multicast Listener Discovery, `ff02::16`) and RSVP. Linux generates Hop-by-Hop Router Alert on MLDv2 reports and accepts it locally for multicast control sockets.

## Source-Only Fragmentation and Atomic Fragments

Unlike IPv4, **IPv6 routers never fragment packets in transit**. Only the originating host may insert the 8-byte **Fragment Header (`Next Header = 44`)**:

```text
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|  Next Header  |   Reserved    |      Fragment Offset    |Res|M|
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                         Identification                        |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
```

- **Unfragmentable Part**: Base IPv6 header + Hop-by-Hop + Routing + Destination Options (before Routing). Copied into every fragment.
- **Fragmentable Part**: Fragment Header + ESP/AH + final Destination Options + Upper-Layer Payload (TCP/UDP/ICMPv6).
- **Atomic Fragments (`Fragment Offset = 0, M = 0`)**: Per RFC 6946 / RFC 8200, an atomic fragment must be processed in isolation without waiting in the reassembly queue or colliding with other packets sharing the same Identification value. Modern Linux kernels (`net/ipv6/reassembly.c`) process `offset == 0 && !M` directly without entering the fragment hash table.

## What Linux Accepts, Drops, and Reports

Linux enforces strict RFC 8200 and security-hardening checks (`net/ipv6/exthdrs.c` and `net/ipv6/reassembly.c`):

1. **Overlapping fragments**: Strictly dropped (`RFC 5722`). If any two IPv6 fragments for the same `(src, dst, id)` overlap in byte range, Linux discards the entire reassembly queue immediately to prevent IDS/firewall evasion.
2. **Minimum fragment size**: Every non-final fragment (`M = 1`) must carry a payload multiple of 8 bytes and cannot be empty; zero-length or unaligned fragments are dropped and trigger **ICMPv6 Parameter Problem (Type 4, Code 0)**.
3. **First-fragment header completeness**: Linux requires the entire unfragmentable part and upper-layer header (e.g., TCP/UDP ports) to fit in the first fragment (`RFC 7112`); fragments splitting the Layer 4 header are dropped.
4. **Reassembly memory and timeout limits**: Controlled via sysctl:

```bash
# Inspect IPv6 fragment reassembly memory limits and timeout (seconds)
sysctl net.ipv6.ip6frag_high_thresh net.ipv6.ip6frag_low_thresh net.ipv6.ip6frag_time
```

5. **ICMPv6 Error Reporting**: When Linux drops an invalid extension header or unknown `Next Header`, it reports **ICMPv6 Parameter Problem (Type 4)** with the exact byte offset (`Pointer`) of the offending field:
   - **Code 0**: Erroneous header field encountered (e.g., bad fragment length, invalid Routing Type 0).
   - **Code 1**: Unrecognized `Next Header` type encountered.
   - **Code 2**: Unrecognized IPv6 option encountered (when top two bits are `10` or `11`).
   - **Reassembly timeout**: If the first fragment (`offset == 0`) arrived but remaining fragments never arrive within `ip6frag_time` (default 60 s), Linux sends **ICMPv6 Time Exceeded (Type 3, Code 1: Fragment Reassembly Time Exceeded)**.

```bash
# Inspect live IPv6 reassembly, extension header, and ICMPv6 error counters
nstat -az Ip6Reasm* Ip6Frag* Icmp6InParmProblems Icmp6OutParmProblems Icmp6InTimeExcds
```

## Path MTU Discovery (PMTUD) and `ip -6 route` Cache

Because routers cannot fragment IPv6 packets, Linux relies on **PMTUD (RFC 8201)**:
1. Host sends a 1500-byte packet; a downstream tunnel router (e.g., 1420-byte WireGuard or 1492-byte PPPoE) drops it and returns **ICMPv6 Packet Too Big (Type 2)** with `MTU = 1420`.
2. Linux updates the per-destination route cache (`ip -6 route get <dst>`) with `mtu 1420 expires ...` and clamps TCP MSS or fragments UDP/ICMPv6 locally at the source.
3. If a broken firewall drops ICMPv6 Type 2, TCP connections stall after the handshake (large packets blackhole). Enable **PLPMTUD (RFC 4821 / `tcp_mtu_probing`)** as a safeguard:

```bash
# Check cached Path MTU for a destination and inspect TCP MTU probing
ip -6 route get 2001:db8:cafe::1
sysctl net.ipv4.tcp_mtu_probing   # Applies to both IPv4 and IPv6 TCP sockets on Linux
```

> [!TIP]
> For UDP-heavy protocols over IPv6 (QUIC, WireGuard, DNS), avoid relying on IPv6 fragmentation entirely: QUIC uses application-level DPLPMTUD (RFC 8899) starting at 1200–1280 bytes, and DNS over UDP should cap EDNS0 UDP payload size at `1232` bytes (DNS Flag Day 2020 standard) so responses fit inside the 1280-byte IPv6 minimum MTU without fragmenting.

## Failure-Mode Quick Reference

| Failure Mode | Kernel Counter / Wire Symptom | Resolution |
|---|---|---|
| **PMTUD blackhole** | TCP handshake succeeds, bulk transfer/TLS stalls; `tcpdump` shows retransmissions with no `Packet Too Big` | Allow ICMPv6 Type 2 on all firewalls; enable `net.ipv4.tcp_mtu_probing=1` |
| **Transit router drops IPv6 fragments** | Large DNS/UDP responses vanish; `Ip6ReasmTimeout` increments on receiver | Cap EDNS0 buffer to `1232` bytes; use TCP or QUIC DPLPMTUD |
| **Overlapping or tiny fragments** | `Ip6ReasmFails` increments; packet silently discarded | Fix middlebox/NAT64/fragmenter bug (`RFC 5722` / `RFC 7112` violation) |
| **Routing Type 0 / unknown EH** | Host returns ICMPv6 Type 4 Code 0 or 1; `Icmp6OutParmProblems` increments | Strip deprecated RH0; verify middlebox does not corrupt `Next Header` |

Further reading: [IPv6 Essentials](06-ipv6-essentials.md) and [ICMP and Path Diagnostics](08-icmp-and-path-diagnostics.md).
