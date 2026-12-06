---
title: Common Application Protocols
---

# Common Application Protocols

Application-layer protocols sit above TCP, UDP, or QUIC and define message framing, semantics, session negotiation, and error codes. In production troubleshooting, almost every "network outage" is a failure at one of four boundaries: name resolution (DNS), time synchronization (NTP), dynamic host configuration (DHCP), or encrypted session setup and framing (TLS and HTTP/1.1–3).

## Protocol Landscape and Transport Mapping

| Protocol | Default Port(s) | Transport | Primary Role | Modern Security Baseline |
| --- | --- | --- | --- | --- |
| **DNS** | `53`, `853`, `443` | UDP / TCP / QUIC | Name-to-record resolution | DNSSEC validation + DoT/DoH/DoQ |
| **HTTP/1.1 & HTTP/2** | `80`, `443` | TCP (+ TLS 1.3) | Request/response RPC and web delivery | HTTPS mandatory; ALPN `h2` |
| **HTTP/3** | `443` | UDP (QUIC) | Multiplexed streams without TCP HoL blocking | QUIC v1 (RFC 9000) + TLS 1.3 built-in |
| **TLS 1.3** | Wrapped | TCP (or inside QUIC) | Confidentiality, integrity, server/client auth | `TLS_AES_128_GCM_SHA256`, `X25519` / `X25519MLKEM768` |
| **SSH** | `22` | TCP | Encrypted shell, port forwarding, SFTP | Ed25519 keys, certificate auth, FIDO2 (`sk-*`) |
| **DHCPv4 / DHCPv6** | `67/68`, `546/547` | UDP | Address, gateway, DNS, and option provisioning | DHCP snooping, IPv6 RA Guard |
| **NTP / NTS** | `123` (`4460` NTS-KE) | UDP (TCP for NTS-KE) | Monotonic clock & wall-clock synchronization | Network Time Security (RFC 8915) |
| **gRPC** | `443` (typical) | HTTP/2 (TCP) | Strongly typed microservice RPC | mTLS + HTTP/2 flow control & deadlines |

## DNS: UDP Fast Path, TCP Fallback, and EDNS0

Classic DNS sends a single query in a UDP datagram to port `53` and expects a single response. Historically limited to 512 bytes, **EDNS0** (RFC 6891) advertises a larger UDP payload size (typically `1232` bytes in modern resolvers to avoid IP fragmentation on 1280+ byte paths).

When a response exceeds the advertised EDNS0 UDP buffer (for example, large DNSSEC `RRSIG` chains or many `TXT` records), the server sets the **TC (Truncated)** bit (`flags: tc`) in the UDP reply, and the client immediately retries over **TCP port 53**.

```bash
# Query with dig showing EDNS0 UDP size, DNSSEC flags, and RTT
dig +dnssec +edns=0 example.com A

# Force TCP to verify port 53/TCP is not firewalled
dig +tcp example.com A
```

> [!WARNING]
> Firewalls that allow `53/UDP` but drop `53/TCP` pass basic `dig` tests while silently breaking DNSSEC validation, large `TXT` SPF records, and zone transfers (`AXFR`). Always permit both `53/UDP` and `53/TCP` to resolvers, or use encrypted DNS transports (see [Encrypted DNS: DoT, DoH and Discovering Them](13-encrypted-dns-doh-dot.md)).

## TLS 1.3 and ALPN Negotiation

TLS 1.3 (RFC 8446) reduces handshake latency to **1-RTT** (and optional **0-RTT** early data for idempotent requests) by combining key-share negotiation (`X25519`, and increasingly hybrid post-quantum `X25519MLKEM768`) into the initial `ClientHello`. Two extensions in `ClientHello` govern modern routing and reverse proxies:

- **SNI (Server Name Indication)**: Plaintext hostname in `ClientHello` (unless encrypted via **ECH**, Encrypted Client Hello) allowing a single IP:443 listener to select the right certificate.
- **ALPN (Application-Layer Protocol Negotiation)**: Client proposes supported application protocols (`h2`, `http/1.1`, `doq`, `dot`), and the server selects one in `ServerHello` without an extra round trip.

Inspect certificate chain, TLS version, cipher, and ALPN live with `openssl`:

```bash
openssl s_client -connect example.com:443 -servername example.com -alpn h2,http/1.1 </dev/null 2>/dev/null \
  | grep -E 'Protocol|Cipher|ALPN|Verify return code'
```

## HTTP/1.1, HTTP/2, and HTTP/3 Framing

- **HTTP/1.1** (RFC 9112): Text-based headers and body framing (`Content-Length` or `Transfer-Encoding: chunked`). Concurrent requests require multiple TCP connections (typically 6 per origin in browsers), causing connection-setup overhead and head-of-line (HoL) blocking per socket.
- **HTTP/2** (RFC 9113): Binary framing over a **single TCP connection**. Independent bidirectional **streams** multiplex concurrently, with **HPACK** header compression. However, because all streams share one TCP byte stream, a single lost TCP packet stalls *every* HTTP/2 stream until retransmitted (TCP HoL blocking).
- **HTTP/3** (RFC 9114): Runs over **QUIC** (UDP/443). Each HTTP/3 stream maps to an independent QUIC stream, so packet loss on stream A does not stall stream B. QUIC also supports **connection migration** via Connection IDs (CIDs), keeping sessions alive when a mobile client switches between Wi-Fi and 5G.

Verify protocol negotiation and timing breakdown with `curl`:

```bash
# Test HTTP/2 and HTTP/3 with detailed phase timings
curl -sS -o /dev/null --http2 -w 'proto=%{http_version} dns=%{time_namelookup}s tcp=%{time_connect}s tls=%{time_appconnect}s ttfb=%{time_starttransfer}s total=%{time_total}s\n' https://example.com/
```

> [!NOTE]
> In corporate or cloud environments that block UDP/443, `curl --http3` or browsers attempting QUIC fall back to HTTP/2 over TCP/443 via **Happy Eyeballs** / `Alt-Svc` racing. If `Alt-Svc` advertises `h3=":443"` and UDP/443 is rate-limited rather than cleanly rejected, clients experience brief connection-establishment stalls before falling back to TCP.

## NTP and DHCP Operational Pitfalls

- **NTP / Chrony (`123/UDP`)**: Distributed consensus, TLS certificate validity checks, Kerberos, and log correlation all depend on synchronized clocks. Modern Linux distributions use `chrony` rather than legacy `ntpd` because `chrony` slews clocks smoothly across intermittent links and supports **NTS (Network Time Security)** on TCP `4460` + UDP `123`. Check sync health with `chronyc tracking` and `chronyc sources -v`.
- **DHCPv4 (`67/68 UDP`)**: Operates before the client has an IP address using L2/L3 broadcast (`0.0.0.0` → `255.255.255.255`) for `DISCOVER`/`OFFER`/`REQUEST`/`ACK` (DORA). Across routed VLANs, a **DHCP relay** (`dhcrelay` / switch `ip helper-address`) converts broadcasts into unicast packets to the central DHCP server with `giaddr` set to the client subnet's gateway IP.

## Failure Modes and Triage Checklist

| Symptom | Likely Protocol / Layer Failure | Verification Command |
| --- | --- | --- |
| `curl` hangs at `time_namelookup` | UDP/53 blocked, stale `/etc/resolv.conf`, or EDNS0/TCP fallback blocked | `dig +tcp @<resolver> example.com` |
| TLS handshake fails with `alert handshake_failure` or wrong cert | Missing/mismatched SNI, TLS 1.2/1.3 mismatch, or ALPN mismatch | `openssl s_client -connect host:443 -servername host` |
| HTTP/2 throughput collapses on lossy WAN | Single-TCP-connection HoL blocking | Compare `curl --http2` vs `curl --http3` |
| TLS certificates rejected as "not yet valid" | Clock skew / `chronyd` unreachable on UDP/123 | `chronyc tracking` |

See [From a URL to a Web Response](15-from-a-url-to-a-web-response.md) for an end-to-end packet trace combining DNS, TCP, TLS, and HTTP, and [Transport: TCP and UDP](09-transport-tcp-udp.md) for Layer 4 queue and congestion mechanics.
