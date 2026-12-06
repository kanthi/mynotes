---
title: 'Negative Answers in DNS: NXDOMAIN, NODATA, Negative Caching and Compact Denial'
---

# Negative Answers in DNS: NXDOMAIN, NODATA, Negative Caching and Compact Denial

![DNS Negative Caching (NXDOMAIN / NODATA) and SOA Minimum TTL](../../images/diagram-dns-negative-caching-nsec.svg)

Most DNS queries in production—especially from container `search` lists, IPv6 dual-stack `AAAA` probes, and `HTTPS`/`SVCB` lookups—do not return an IP address. They return a **negative answer**. How authoritative servers signal non-existence and how recursive resolvers cache those proofs directly determines failover speed, DDoS resilience, and zone privacy.

## `NXDOMAIN` vs. `NODATA`

DNS distinguishes two fundamentally different kinds of non-existence (RFC 2308):

| Response | Wire `RCODE` | `ANCOUNT` | Meaning | Cacheable Scope |
| :--- | :--- | :--- | :--- | :--- |
| **`NXDOMAIN`** | `3` | `0` | The queried **domain name does not exist** at all (no RRsets of any type, and no subdomains). | Entire domain name and all descendants (RFC 8020). |
| **`NODATA`** | `0` (`NOERROR`) | `0` | The queried **domain name exists**, but has **no records of the requested `QTYPE`**. | Only the specific `(QNAME, QTYPE)` pair. |

For example, if `mail.example.com` has an `A` record (`203.0.113.25`) and an `MX` record, but no IPv6 address:

- Querying `mail.example.com AAAA` returns **`NODATA`** (`RCODE: NOERROR`, `ANCOUNT: 0`).
- Querying `doesnotexist.example.com A` returns **`NXDOMAIN`** (`RCODE: NXDOMAIN`, `ANCOUNT: 0`).

### Empty Non-Terminals (ENTs) and RFC 8020

If `a.b.example.com` exists, then the intermediate node `b.example.com` is an **Empty Non-Terminal (ENT)**. A query for `b.example.com A` must return **`NODATA`** (`NOERROR`), **never `NXDOMAIN`**.

Under RFC 8020 ("`NXDOMAIN`: There Really Is Nothing Underneath"), an `NXDOMAIN` response for `b.example.com` asserts that **neither `b.example.com` nor any subdomain beneath it exists**. Compliant recursive resolvers synthesize `NXDOMAIN` locally for `a.b.example.com` if they have cached `NXDOMAIN` for `b.example.com`. Broken authoritative servers (often custom GeoDNS or load-balancer responders) that emit `NXDOMAIN` for ENTs break resolution of valid deeper subdomains.

## Negative Caching and the `SOA` Minimum Field (RFC 2308)

Without negative caching, every typo or `search`-list miss would trigger repeated upstream queries. To make negative answers cacheable, an authoritative server includes the zone's `SOA` record in the **Authority section** (`NSCOUNT=1`) of every `NXDOMAIN` and `NODATA` response.

The recursive resolver computes the negative cache TTL as:

$$\text{Negative TTL} = \min(\text{SOA RR TTL},\ \text{SOA MINIMUM})$$

Here, `SOA MINIMUM` is the **7th (last) numeric field** in the `SOA` RDATA:

```text
;; AUTHORITY SECTION:
example.com.    300   IN   SOA   ns1.example.com. hostmaster.example.com. (
                                 2026120401 ; serial
                                 3600       ; refresh
                                 900        ; retry
                                 1209600    ; expire
                                 300 )      ; minimum (negative cache TTL)
```

In this example, `min(300, 300) = 300` seconds.

> [!WARNING]
> Setting `SOA MINIMUM` to `86400` (24 hours) is a common operational hazard. If an application or health check queries `new-api.example.com` *before* the record is published—or during a brief propagation window—recursive resolvers worldwide will cache `NXDOMAIN` for up to 24 hours even after the record is created. Keep `SOA MINIMUM` (and the `SOA` RR TTL) between `60` and `300` seconds on dynamic zones.

## Authenticated Denial of Existence: `NSEC` and `NSEC3`

In DNSSEC-signed zones, an attacker could forge an unsigned `NXDOMAIN` to take a domain offline. Authoritative servers must therefore prove non-existence cryptographically using signed range records:

- **`NSEC` (RFC 4034):** Links every existing owner name in the zone in canonical alphabetical order (`alpha.example.com` → `beta.example.com`) and includes a type bitmap of all RRtypes present at `alpha.example.com`.
  - **Pro:** Fast, no hashing overhead, simple validation.
  - **Con:** Anyone can **walk the entire zone** by following the `NSEC` chain from `example.com` to the end, enumerating every hostname.
- **`NSEC3` (RFC 5155):** Hashes owner names with SHA-1 (plus a salt) and links the sorted hashes instead of plaintext names.
  - **Pro:** Prevents trivial linear zone walking.
  - **Con:** Still vulnerable to offline GPU dictionary cracking against the hash chain; adds CPU cost; **Opt-Out** (`NSEC3` skipping unsigned delegations) weakens non-existence guarantees for un-delegated names. Set `iterations` to `0` per RFC 9276 to avoid CPU exhaustion DoS on resolvers.

### Aggressive Use of DNSSEC Cache (RFC 8198)

During a **random-subdomain DDoS attack** (water-torture / PRSD attack), attackers flood a recursive resolver with `rand1.example.com`, `rand2.example.com`, etc. Without RFC 8198, every unique random name misses the cache and hits the authoritative server.

With **RFC 8198** enabled (default in Unbound, BIND 9.16+, Knot Resolver), once the resolver caches a DNSSEC-validated `NSEC` range (e.g., `a.example.com` → `z.example.com`), it synthesizes `NXDOMAIN` locally for **any** random label falling inside that range without sending a single packet upstream.

## Compact Denial of Existence (RFC 9824)

Large CDN and managed-DNS providers (Cloudflare, NS1, AWS) sign responses on the fly (online signing) and avoid maintaining `NSEC`/`NSEC3` chains. Historically, online signers used **NSEC Black Lies** (synthesizing a tight `NSEC` record covering `qname` to `\000.qname`). However, NSEC Black Lies returned `NODATA` even for non-existent names, preventing resolvers from caching `NXDOMAIN` and breaking RFC 8020/8198 optimizations.

**Compact Denial of Existence** (RFC 9824, 2025) solves this cleanly:

1. For **`NODATA`**: the authoritative server synthesizes an `NSEC` record with `Next Domain Name = \000.<qname>` and the type bitmap containing the existing types at `<qname>` (excluding `QTYPE`).
2. For **`NXDOMAIN`**: the authoritative server synthesizes an `NSEC` record covering `<qname>` to `\000.<qname>` whose type bitmap contains **`RRSIG`**, **`NSEC`**, and the synthetic pseudo-type **`NXNAME`** (RRTYPE 128).
3. Resolvers supporting Compact Denial recognize `NXNAME` in the bitmap as an authenticated proof of `NXDOMAIN` (enabling RFC 8020 negative caching), while legacy validators still treat the signed `NSEC` proof as valid without leaking any other names in the zone.

## Inspecting Negative Answers with `dig`

Observe `RCODE`, `SOA` negative TTL, and `NSEC`/`NSEC3` proofs directly:

```bash
# Inspect NXDOMAIN and the SOA minimum TTL in the Authority section
dig @1.1.1.1 nonexistent-host-check.example.com A +dnssec

# Inspect NODATA (NOERROR with 0 answers) when querying a missing RRTYPE
dig @1.1.1.1 example.com MX +dnssec

# Watch the negative cache TTL count down on a local recursive resolver
dig @127.0.0.1 nonexistent-host-check.example.com A | grep -A2 "AUTHORITY SECTION"
```

## Related Chapters

- [DNS Authoritative and Recursive](05-dns-authoritative-and-recursive.md) — iterative referrals and QNAME minimization.
- [The Linux Stub Resolver Measured](05b-linux-stub-resolver.md) — how `ndots` and `search` lists amplify `NXDOMAIN` traffic.
- [DNS Cache Poisoning After Kaminsky](05g-dns-cache-poisoning-0x20-cookies.md) — why random-subdomain queries are used in cache poisoning and DDoS.
