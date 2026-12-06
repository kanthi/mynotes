---
title: DNS Authoritative and Recursive
---

# DNS Authoritative and Recursive

![DNS recursive resolution and iterative referral chain from Stub Resolver to Recursive Resolver through Root, TLD, and Authoritative servers with TTL caching](../../images/diagram-dns-recursive-resolution.svg)

Domain Name System (DNS) resolution splits into two distinct operational planes: **recursive resolvers** that chase delegations on behalf of clients and cache results, and **authoritative servers** that hold the ground-truth zone data and answer only for domains they own. Mixing both roles in a single process or IP address creates cache-poisoning blast radius, amplification exposure, and operational fragility.

## Wire Format and Message Flags

Every DNS query and response shares a 12-byte header followed by four variable-length sections: Question, Answer, Authority, and Additional (RFC 1035).

```text
 0  1  2  3  4  5  6  7  8  9 10 11 12 13 14 15
+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+
|                      ID                       |  16-bit transaction ID
+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+
|QR|   Opcode  |AA|TC|RD|RA| Z|AD|CD|   RCODE   |  Flags & response code
+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+
|                    QDCOUNT                    |  Question entries
+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+
|                    ANCOUNT                    |  Answer RRs
+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+
|                    NSCOUNT                    |  Authority RRs (NS / SOA)
+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+
|                    ARCOUNT                    |  Additional RRs (Glue / OPT)
+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+--+
```

Four header flags govern the boundary between stub, recursive, and authoritative roles:

| Flag | Bit Meaning | Set By | Operational Effect |
| :--- | :--- | :--- | :--- |
| `RD` | Recursion Desired | Stub resolver | Asks the target server to resolve the full chain (`RD=1`). Recursive resolvers set `RD=0` when querying authoritative servers. |
| `RA` | Recursion Available | Recursive resolver | Indicates the server is willing to perform recursion (`RA=1`). Authoritative-only servers return `RA=0`. |
| `AA` | Authoritative Answer | Authoritative server | Confirms the answer comes directly from a loaded zone, not from a cache (`AA=1`). |
| `TC` | Truncated | Responder | Signals that the UDP payload exceeded the advertised EDNS buffer size; the client must retry over TCP. |

DNS names are encoded as length-prefixed labels terminated by a zero-length root label (`\x03www\x07example\x03com\x00`). To keep UDP payloads compact, RFC 1035 defines **name compression**: any two-octet pointer whose top two bits are `11` (`0xC0`–`0xFF`) encodes a 14-bit byte offset back to an earlier label sequence in the same packet.

## Recursive vs. Iterative Resolution

A **stub resolver** (inside `glibc`, `systemd-resolved`, or a browser) does not walk the DNS tree. It sends a single query with `RD=1` to its configured **recursive resolver** and expects either a final answer or an error (`NXDOMAIN`, `SERVFAIL`).

If the recursive resolver does not have a valid cached entry, it performs **iterative resolution** (`RD=0`) starting from its primed **root hints** (the 13 root server identities `a.root-servers.net` through `m.root-servers.net`, served globally via anycast):

1. **Root referral:** The recursive resolver queries a root server. The root server does not hold `www.example.com`; it returns `NOERROR` with `AA=0`, `ANCOUNT=0`, the `.com` `NS` records in the Authority section, and their IPv4/IPv6 **glue records** in the Additional section.
2. **TLD referral:** The recursive resolver queries a `.com` TLD server, which returns a referral to the authoritative nameservers for `example.com` (`ns1.example.com`, `ns2.example.com`).
3. **Authoritative answer:** The recursive resolver queries `ns1.example.com`. The authoritative server responds with `AA=1` and the `A`/`AAAA` record in the Answer section along with a Time-To-Live (`TTL`) in seconds.
4. **Caching:** The recursive resolver caches the answer and intermediate `NS` referrals for up to their respective `TTL`s, decrementing the remaining `TTL` on every subsequent stub response.

### Glue Records and In-Bailiwick Circularity

When `example.com` is delegated to `ns1.example.com`, a resolver cannot look up `ns1.example.com` without already knowing where `example.com` is hosted. The parent zone (`.com`) breaks this circular dependency by storing **glue records**—`A` and `AAAA` records for `ns1.example.com`—inside the parent zone and returning them in the Additional section of the referral.

> [!IMPORTANT]
> Glue records are **non-authoritative** hints (`AA=0`). A recursive resolver must still verify or honor bailiwick rules: glue for `ns1.example.com` is accepted from `.com` because it is **in-bailiwick** (a subdomain of the delegated zone `example.com`). Glue for an out-of-bailiwick server like `ns1.other-provider.net` must be ignored from the referral and resolved independently to prevent cross-domain cache poisoning.

### QNAME Minimization (RFC 9156)

Historically, recursive resolvers sent the entire `QNAME` (`secret-host.internal.example.com`) to both the root servers and the `.com` TLD servers. That leaked every domain name visited by clients to upstream operators that only needed the rightmost labels to return a referral.

Modern recursive resolvers (Unbound, BIND 9.18+, Knot Resolver) enable **QNAME minimization** (RFC 9156) by default:

- To the root server: query `_.com` (`NS`) or `com` (`NS`).
- To the `.com` TLD server: query `_.example.com` (`NS`).
- Only to `ns1.example.com`: query `secret-host.internal.example.com` (`A`/`AAAA`).

> [!WARNING]
> Some legacy load balancers and broken authoritative DNS appliances return `NXDOMAIN` or `REFUSED` when queried for intermediate Empty Non-Terminals (ENTs) such as `_.internal.example.com`. Resolvers implement automatic fallback (re-sending the full QNAME with `RD=0` if minimized probing fails), which adds one extra RTT on broken domains.

## Authoritative and Recursive Software Separation

In production, never run an authoritative zone and a recursive cache on the same listening socket. If a single daemon serves both roles, a cache-poisoning event or a `SERVFAIL` storm on the recursive side can take down authoritative responses for your own domains, and open recursion on an authoritative IP turns the server into a DDoS reflection amplifier.

### Recursive Resolver Configuration (Unbound)

Unbound is a validating, recursive, caching resolver widely deployed at enterprise edges and ISP cores. A minimal hardened configuration separates internal client access from upstream iterative resolution:

```yaml
# /etc/unbound/unbound.conf.d/recursive.conf (YAML-like Unbound syntax)
server:
  interface: 192.0.2.53
  access-control: 192.0.2.0/24 allow
  access-control: 0.0.0.0/0 refuse

  # Privacy & security defaults
  qname-minimisation: yes
  harden-glue: yes
  harden-dnssec-stripped: yes
  auto-trust-anchor-file: "/var/lib/unbound/root.key"

  # Cache and prefetch tuning
  prefetch: yes
  prefetch-key: yes
  serve-expired: yes
  serve-expired-ttl: 86400
```

Enabling `prefetch: yes` refreshes popular records in the background when their remaining TTL drops below 10%, keeping tail latency low. Enabling `serve-expired: yes` (RFC 8767) lets Unbound return stale data with a short TTL (typically 30s) while attempting an asynchronous refresh if an upstream authoritative server is temporarily unreachable.

### Authoritative Server Configuration (Knot DNS)

Authoritative-only servers (Knot DNS, NSD, PowerDNS Authoritative, BIND with `recursion no;`) load signed or unsigned zone files into memory and never follow referrals:

```yaml
# /etc/knot/knot.conf
server:
  listen: 198.51.100.53@53

template:
  - id: default
    storage: "/var/lib/knot"
    dnssec-signing: on

zone:
  - domain: example.com
    file: "example.com.zone"
    template: default
```

## Diagnostics and Failure Modes

When resolution fails, isolate whether the fault lies in the **stub**, the **recursive cache**, or the **authoritative delegation chain**.

```bash
# 1. Query a recursive resolver and inspect flags (RA=1, AA=0) and remaining TTL
dig @192.0.2.53 www.example.com A +dnssec

# 2. Walk the iterative delegation chain directly from root (bypasses local cache)
dig +trace www.example.com A

# 3. Query an authoritative server directly with RD=0 (verifies AA=1, RA=0)
dig @ns1.example.com www.example.com A +norecurse
```

Common production failure modes include:

- **Lame delegation:** The parent zone lists `ns3.example.com`, but `ns3.example.com` is not configured to serve `example.com`. It responds with `REFUSED` or a referral back to root (`RA=0, AA=0`), adding seconds of timeout/retry latency when resolvers pick that NS.
- **Parent/child NS mismatch:** Adding or removing a nameserver in the child zone without updating the registrar's parent delegation causes inconsistent answers depending on which NS a resolver caches.
- **DNSSEC `DS` mismatch (`SERVFAIL`):** Updating `DNSKEY` on the authoritative server without updating the `DS` hash at the registrar causes every validating recursive resolver to return `SERVFAIL`. Verify with `dig @192.0.2.53 example.com A +cd` (Checking Disabled): if `+cd` returns `NOERROR` with an IP while normal queries return `SERVFAIL`, the delegation has a DNSSEC validation failure.
- **Anycast/routing asymmetry:** Misconfigured [anycast DNS](19-anycast-services-and-dns.md) announcements or UDP fragmentation on large responses (covered in [DNS Message Size, EDNS, and TCP Fallback](17-dns-message-size-edns-tcp-fallback.md)) can make a healthy zone appear unreachable from specific regions.

> [!TIP]
> Use `delv @192.0.2.53 www.example.com A +rtrace` (from `bind-utils` / `dnsutils`) when debugging DNSSEC failures. Unlike `dig +trace`, `delv` traces and validates the full `DS` -> `DNSKEY` -> `RRSIG` cryptographic chain at each delegation cut.

## Reverse DNS is a separately delegated namespace

Reverse lookups use PTR records beneath `in-addr.arpa` for IPv4 and `ip6.arpa` for IPv6. The network operator that controls an address block must delegate the corresponding reverse zone to the authoritative DNS service; adding a PTR record in a forward zone does not create reverse mapping. Verify both the PTR response and forward-confirmed name when a service or mail system depends on address identity. The [reverse DNS explainer](https://medium.com/codex/reverse-dns-explained-the-one-concept-most-beginners-ignore-but-shouldnt-7482c99898d4) is a brief introduction.

## Related Chapters

- [The Linux Stub Resolver Measured](05b-linux-stub-resolver.md) — how `glibc` and `systemd-resolved` construct queries and handle search lists.
- [Zone Transfers: AXFR, IXFR, NOTIFY and TSIG](05c-zone-transfers-notify-tsig.md) — replicating authoritative zones between primaries and secondaries.
- [Negative Answers in DNS](05e-dns-negative-answers-and-caching.md) — `NXDOMAIN`, `NODATA`, and negative caching rules.
- [DNS Message Size, EDNS, and TCP Fallback](17-dns-message-size-edns-tcp-fallback.md) — UDP buffer limits, fragmentation, and `TC=1` fallback.
