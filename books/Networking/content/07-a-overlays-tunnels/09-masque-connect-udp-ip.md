---
title: 'MASQUE: Tunnelling UDP and IP over HTTP (CONNECT-UDP and CONNECT-IP)'
---

# MASQUE: Tunnelling UDP and IP over HTTP (CONNECT-UDP and CONNECT-IP)

Traditional HTTP proxies rely on `CONNECT` (RFC 9110) to tunnel a single TCP stream through an intermediary. `CONNECT` cannot carry UDP datagrams or arbitrary IP packets, and tunnelling TCP-inside-TCP over `CONNECT` triggers compounding congestion control and head-of-line blocking. **MASQUE (Multiplexed Application Substrate over QUIC Encryption)** solves this by extending HTTP—primarily HTTP/3 over QUIC, with HTTP/2 and HTTP/1.1 fallbacks—to proxy UDP datagrams (`CONNECT-UDP`, RFC 9298) and full IP packets (`CONNECT-IP`, RFC 9484) over a single encrypted transport connection.

MASQUE underpins Apple's iCloud Private Relay, Cloudflare WARP's HTTP/3 mode, and modern zero-trust clientless proxies where traffic must traverse port `443/UDP` (or `443/TCP` fallback) looking like standard HTTP/3 traffic to middleboxes.

## Architectural Foundation: Extended CONNECT and HTTP Datagrams

MASQUE builds on two core primitives standardized by the IETF:

1. **Extended CONNECT (RFC 8441 / RFC 9220)**: Adds the `:protocol` pseudo-header to HTTP `CONNECT` requests (`:protocol = connect-udp` or `:protocol = connect-ip`), allowing a single HTTP stream to negotiate a non-TCP tunnel inside an HTTP/2 or HTTP/3 session.
2. **HTTP Datagrams (RFC 9297)**: Maps QUIC `DATAGRAM` frames (RFC 9221)—which are unreliable, unordered, and congestion-controlled—directly to a specific HTTP request stream using a variable-length integer **Quarter Stream ID** prefix.

Because QUIC `DATAGRAM` frames are not retransmitted upon loss, an inner protocol like QUIC, WireGuard, or RTP retains its own loss recovery and congestion control without TCP-over-TCP meltdown. When UDP/443 is blocked by a firewall, the client falls back seamlessly to HTTP/2 over TLS/TCP, where RFC 9297 encapsulates HTTP Datagrams inside `CAPSULE` frames on the stream.

| Feature | Traditional VPN (WireGuard / IPsec) | MASQUE (`CONNECT-UDP` / `CONNECT-IP`) |
| :--- | :--- | :--- |
| Outer Wire Fingerprint | Custom UDP header / ESP | Standard TLS 1.3 + QUIC / HTTP/3 on `443` |
| Multiplexing | Single tunnel per peer | Multiple independent tunnels + web requests in one QUIC connection |
| Middlebox Traversal | Blocked where non-HTTP UDP is dropped | Passes HTTP/3 firewalls; degrades gracefully to HTTP/2 over TCP/443 |
| Authentication | Static keys / IKEv2 | Standard HTTP auth (OAuth2, mTLS, Privacy Pass tokens) |

## CONNECT-UDP (RFC 9298)

`CONNECT-UDP` proxies a UDP flow between a client and a target `host:port`. Instead of allocating a raw IP interface, the client opens an HTTP/3 stream using a URI template (typically `/.well-known/masque/udp/{target_host}/{target_port}/`):

```http
:method = CONNECT
:protocol = connect-udp
:scheme = https
:authority = proxy.example.net
:path = /.well-known/masque/udp/198.51.100.10/51820/
capsule-protocol = ?1
```

If the proxy accepts, it opens a connected UDP socket toward `198.51.100.10:51820` and replies with `200 OK`. From that point forward:

- Each UDP payload is sent as an HTTP Datagram with `Quarter Stream ID` followed by a `Context ID` of `0x00` (indicating a raw UDP payload) and the payload bytes.
- Multiple `CONNECT-UDP` tunnels (for example, DNS over UDP, a WireGuard endpoint, and a QUIC media server) can share the same outer QUIC connection, benefiting from connection migration across Wi-Fi-to-5G handoffs without re-handshaking.

> [!NOTE]
> `CONNECT-UDP` is ideal for proxying QUIC-over-QUIC (such as multi-hop privacy relays where an ingress proxy sees the client IP and an egress proxy sees the destination, neither seeing both) or encapsulating WireGuard over HTTP/3 when `51820/UDP` is blocked.

## CONNECT-IP (RFC 9484)

Where `CONNECT-UDP` proxies a single `(target_host, target_port)` tuple, `CONNECT-IP` creates a full Layer 3 VPN tunnel capable of carrying TCP, UDP, ICMP, and any IPv4/IPv6 packet.

The client opens an Extended `CONNECT` stream with `:protocol = connect-ip` (e.g., `/.well-known/masque/ip/*/*/`). Once `200 OK` is returned, control metadata is exchanged via **Capsules** on the reliable HTTP stream while data-plane IP packets flow as HTTP Datagrams:

- `ADDRESS_ASSIGN`: The proxy pushes one or more IPv4/IPv6 prefixes to assign to the client's virtual `tun` interface.
- `ADDRESS_REQUEST`: The client requests a specific IP or prefix.
- `ROUTE_ADVERTISEMENT`: The proxy advertises IP ranges reachable through the tunnel (supporting split-tunneling or full-tunnel default routes `0.0.0.0/0` and `::/0`).

Inside the HTTP Datagram, `Context ID = 0` carries a complete IP packet (starting with the IP version nibble `4` or `6`). The proxy validates the source IP against the client's `ADDRESS_ASSIGN` lease, decrements TTL/Hop Limit, and routes the packet out its upstream interface (or NATs it).

## MTU, Overhead, and Congestion Control Pitfalls

Stacking QUIC/HTTP/3 around an inner IP packet or UDP datagram introduces framing overhead that shrinks the effective inner MTU:

1. **Outer QUIC + UDP + IPv4/IPv6**: 20/40 bytes (IP) + 8 bytes (UDP) + ~18–25 bytes (QUIC short header + 16-byte AEAD tag).
2. **HTTP Datagram framing**: 1–4 bytes (`Quarter Stream ID`) + 1 byte (`Context ID`).
3. **Resulting inner MTU**: On a standard 1500-byte Ethernet path, a `CONNECT-IP` `tun` interface typically clamps its MTU to **1280–1350 bytes**. If the inner packet is already a QUIC packet with the Don't Fragment (`DF`) bit set and exceeds the proxy's outer QUIC `max_datagram_frame_size`, the proxy cannot fit it into a QUIC `DATAGRAM` frame and must return ICMPv4 `Fragmentation Needed` / ICMPv6 `Packet Too Big` inside the tunnel—or drop it silently if ICMP generation is misconfigured.

> [!WARNING]
> **TCP-over-HTTP/2 fallback meltdown**: When `443/UDP` is blocked and MASQUE falls back to HTTP/2 over TCP (`CAPSULE` datagrams), inner TCP sessions experience nested congestion control and head-of-line blocking across all multiplexed tunnels. Always configure inner TCP MSS clamping on `CONNECT-IP` servers and monitor the ratio of HTTP/3 vs. HTTP/2 fallback sessions.

## Verifying HTTP/3 and MASQUE Endpoints

In 2025–2026 production stacks, `quic-go` (`masque-go`), Cloudflare's `quiche`/`oxy`, and Envoy support `CONNECT-UDP` and `CONNECT-IP`. Before deploying a MASQUE proxy, verify that the edge listener actually speaks HTTP/3 (`h3`) over UDP/443 and advertises `SETTINGS_ENABLE_CONNECT_PROTOCOL` and `SETTINGS_H3_DATAGRAM`:

```bash
# Test HTTP/3 ALPN and Alt-Svc negotiation with curl (requires HTTP/3-enabled curl)
curl --http3-only -I https://proxy.example.net/.well-known/masque/udp/1.1.1.1/53/

# Check if UDP/443 is blocked on the local path (compare QUIC vs TCP)
nmap -sU -p 443 proxy.example.net
```

On the proxy host itself, tune kernel UDP socket buffers and disable GSO/GRO mismatches if high-throughput QUIC forwarding stalls:

```bash
# Raise UDP receive/send buffer limits for QUIC/MASQUE proxies
sudo sysctl -w net.core.rmem_max=7500000
sudo sysctl -w net.core.wmem_max=7500000
```

## Security Policy for MASQUE Proxies

Just like TURN relays, an unrestricted `CONNECT-UDP` or `CONNECT-IP` proxy is an open SSRF gateway. Always enforce:

- **Target ACLs**: Deny RFC 1918, loopback (`127.0.0.0/8`, `::1`), link-local (`169.254.0.0/16`, `fe80::/10`), and multicast destinations unless explicitly authorized for a private VPN route.
- **Per-token rate and stream limits**: Cap `MAX_STREAMS` per QUIC connection and enforce per-identity bandwidth shaping so a single compromised client token cannot exhaust proxy file descriptors or egress bandwidth.
- **Strict `Capsule` bounds**: Reject oversized `CAPSULE` frames during HTTP/2 fallback to prevent memory exhaustion on the proxy.
