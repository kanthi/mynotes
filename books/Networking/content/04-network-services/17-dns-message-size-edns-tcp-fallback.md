---
title: 'DNS Message Size: EDNS(0), the TC Bit and TCP Fallback'
---
# DNS Message Size: EDNS(0), the TC Bit and TCP Fallback

Classic DNS over UDP is capped at **512 bytes** per message. That limit dates to RFC 1035 and was chosen so every DNS packet fits inside the 576-byte minimum IPv4 reassembly buffer (576 bytes minus 20 bytes of IPv4 header and 8 bytes of UDP header, leaving room for options). Modern DNS routinely exceeds 512 bytes: DNSSEC `RRSIG` and `DNSKEY` records, `SVCB`/`HTTPS` service bindings, long `TXT` records for SPF/DKIM/DMARC, and multi-address `AAAA` responses all push payloads past the original ceiling.

Two mechanisms bridge that gap: **EDNS(0)** (Extension Mechanisms for DNS, RFC 6891), which negotiates a larger UDP payload size, and the **TC (Truncated) bit**, which tells the client to retry over TCP/53 (RFC 7766).

## The 512-Byte Ceiling and the TC Bit

When a DNS server builds a UDP response that exceeds the client's maximum UDP payload size (512 bytes when no EDNS(0) `OPT` record is present), the server sets the **TC (Truncated)** flag (bit 6 of the 16-bit DNS header flags field) to `1` and trims the response to fit within the limit.

A server does **not** simply drop the packet, and it does **not** automatically open a TCP connection back to the client. Instead, `TC=1` is an explicit signal to the requester: *this answer is incomplete over UDP; reconnect over TCP/53 to fetch the full message.*

> [!IMPORTANT]
> A stub or recursive resolver must treat `TC=1` as a trigger to retry the exact same query over TCP, not as a final answer. Caching or acting on a truncated response leads to missing records or broken DNSSEC validation.

## How EDNS(0) Negotiates Larger UDP Payloads

EDNS(0) extends the fixed 12-byte DNS header without changing its layout. A client appends a single **`OPT` pseudo-resource record** (RR type `41`) to the **Additional** section of its query. The `OPT` record is never stored in zone files and is never cached; it is strictly hop-by-hop metadata between the sender and receiver.

```text
+---------------------------------------------------------------+
| Field     | Value / Meaning in OPT Pseudo-RR (RFC 6891)       |
+---------------------------------------------------------------+
| NAME      | 0x00 (root domain ".", 1 byte)                    |
| TYPE      | 41 (OPT, 2 bytes)                                 |
| CLASS     | Sender's UDP payload size (e.g., 1232, 2 bytes)   |
| TTL       | [Extended RCODE (8b) | Version (8b) | DO (1b) | Z] |
| RDLENGTH  | Length of EDNS options in bytes (0 if none)       |
| RDATA     | Variable-length {Option-Code, Option-Len, Data}   |
+---------------------------------------------------------------+
```

Three fields inside `OPT` govern message sizing and capabilities:

1. **CLASS (UDP Payload Size):** Re-purposed to advertise the largest UDP DNS payload (in bytes, excluding IP and UDP headers) the sender can reassemble. The server uses `min(client_advertised_size, server_configured_max)` as its UDP limit for that response.
2. **DO (DNSSEC OK) bit:** Bit 15 of the TTL field. Setting `DO=1` tells the responder to include `RRSIG`, `NSEC`, and `NSEC3` records, which substantially increases response size.
3. **RDATA Options:** Carries extensions such as `NSID` (option 3, Name Server Identifier), `EDNS Client Subnet` (option 8), and `COOKIE` (option 10, RFC 7873).

## Why 1232 Bytes Replaced 4096 Bytes

For years, recursive and authoritative servers defaulted to advertising a 4096-byte EDNS UDP buffer size. On an Ethernet network with a 1500-byte MTU, any DNS response larger than 1472 bytes (IPv4) or 1452 bytes (IPv6) must be **fragmented at Layer 3**.

IP fragmentation over the public internet causes two severe operational problems:

- **Packet drops and blackholes:** Many firewalls, cloud security groups, and home NAT routers drop non-initial IP fragments (`offset > 0`) or block the ICMP/ICMPv6 `Packet Too Big` messages required for Path MTU Discovery.
- **Cache poisoning exposure:** IP fragments lack UDP port numbers in trailing fragments, making fragmented DNS responses vulnerable to off-path fragment-injection attacks.

Following **DNS Flag Day 2020**, major DNS implementations (BIND, Unbound, Knot DNS, PowerDNS) converged on a default EDNS UDP buffer size of **1232 bytes**:

$$\text{1280 bytes (IPv6 minimum MTU)} - \text{40 bytes (IPv6 header)} - \text{8 bytes (UDP header)} = \text{1232 bytes}$$

Because 1232 bytes fits inside the 1280-byte IPv6 minimum link MTU (and well below the 1500-byte IPv4 Ethernet MTU, even with PPPoE, VLAN, or WireGuard tunnel overhead), responses up to 1232 bytes never fragment on standards-compliant paths. Anything larger sets `TC=1` and moves cleanly to TCP.

> [!TIP]
> Set `edns-buffer-size` to `1232` across both recursive resolvers and authoritative servers. On paths with heavy encapsulation (such as double-encapsulated overlay tunnels), lower it further (for example, `1180`) rather than allowing UDP fragmentation.

## TCP Fallback and RFC 7766

When a client receives `TC=1`, it opens a TCP connection to port 53 of the same server IP. Unlike UDP, TCP DNS messages are prefixed with a **2-byte big-endian length field**, allowing responses up to 65,535 bytes and segmenting them cleanly at the TCP MSS without IP fragmentation.

Modern DNS over TCP (RFC 7766) is not a one-query-per-connection protocol:

- **Connection reuse and pipelining:** Clients should keep TCP connections open for multiple queries and pipeline requests without waiting for earlier responses.
- **Out-of-order processing:** Servers may respond out of order as upstream lookups finish, matching replies to queries using the 16-bit DNS Message ID.
- **Idle timeouts and Fast Open:** Servers advertise keepalive timeouts via EDNS `tcp-keepalive` (option 11, RFC 7828) so clients close idle sockets before the server sends a `RST`.

## Inspecting EDNS(0), TC=1, and TCP Fallback

You can force truncation and observe TCP fallback directly with `dig` against a DNSSEC-signed zone (which produces large responses due to `RRSIG` and `DNSKEY` records):

```bash
# 1. Query with EDNS disabled (+noedns): forces the 512-byte classic limit.
#    With +dnssec or a large RRset, the server sets TC=1 and dig retries over TCP.
dig @1.1.1.1 cloudflare.com DNSKEY +noedns +dnssec

# 2. Prevent dig from automatically falling back to TCP (+ignore) so you can see TC=1.
dig @1.1.1.1 cloudflare.com DNSKEY +bufsize=512 +dnssec +ignore

# 3. Query with the 1232-byte production default and inspect the OPT pseudo-section.
dig @1.1.1.1 cloudflare.com DNSKEY +bufsize=1232 +dnssec
```

In the output of command 2, look for `flags: qr rd ra tc;` (`tc` present) and the `OPT PSEUDOSECTION`:

```text
;; flags: qr rd ra tc; QUERY: 1, ANSWER: 0, AUTHORITY: 0, ADDITIONAL: 1

;; OPT PSEUDOSECTION:
; EDNS: version: 0, flags: do; udp: 1232
```

To watch the UDP query, the `TC=1` reply, and the immediate TCP/53 retry on the wire:

```bash
sudo tcpdump -ni any 'port 53' -vv
```

### Production Server Configuration

Configure the 1232-byte limit explicitly in recursive and authoritative daemons:

```yaml
# /etc/unbound/unbound.conf.d/edns.conf (Unbound recursive resolver)
server:
    edns-buffer-size: 1232
    max-udp-size: 1232
    incoming-num-tcp: 100
    outgoing-num-tcp: 100
```

```text
// /etc/bind/named.conf.options (BIND 9)
options {
    edns-udp-size 1232;
    max-udp-size 1232;
    tcp-clients 1000;
};
```

## Common Failure Modes

| Failure Mode | Symptom | Root Cause | Fix |
| :--- | :--- | :--- | :--- |
| **TCP/53 blocked by firewall** | Small `A` queries work; DNSSEC, large `TXT`, or `DNSKEY` queries time out | Firewall allows `udp/53` only, dropping the TCP fallback after `TC=1` | Permit both `udp/53` and `tcp/53` bidirectionally for DNS endpoints |
| **Fragmented UDP blackhole** | Queries hang until timeout when responses exceed ~1450 bytes | `edns-buffer-size` set to `4096` while a firewall drops IP fragments | Lower `edns-buffer-size` and `max-udp-size` to `1232` |
| **TCP connection exhaustion** | `TC=1` fallback fails with `Connection reset` or timeouts under load | Default `tcp-clients` or `incoming-num-tcp` too low for DNSSEC/attack traffic | Raise TCP concurrency limits, enable `tcp-keepalive`, and tune `ulimit -n` |
| **Broken NAT / ALG on port 53** | `OPT` record stripped or malformed responses returned | Legacy router DNS ALG mangles unknown RR types (`TYPE 41`) | Disable DNS ALG on firewalls or use DoT/DoH upstream (see [Encrypted DNS](../02-networking-foundations/13-encrypted-dns-doh-dot.md)) |
