---
title: 'CNAME Chains and Answer Order: What the RFCs Say and What glibc Does'
---
# CNAME Chains and Answer Order: What the RFCs Say and What glibc Does

A `CNAME` (Canonical Name) record aliases one domain name to another. While the concept is simple, `CNAME` rules interact subtly with zone structure, caching, recursive resolution, and client stub resolvers—especially GNU `libc` (`glibc`), whose historical assumptions about answer ordering have broken production services when resolvers or load balancers returned valid but unexpected packet layouts.

## RFC Rules for CNAME Records

RFC 1034 and RFC 1035 define strict constraints on where `CNAME` records may exist and how resolvers must process them:

1. **Exclusivity (No Coexistence):** If a `CNAME` RR is present at an owner name, **no other data** may exist at that same owner name (RFC 1034 §3.6.2, RFC 2181 §10.1). The only exceptions are DNSSEC records (`RRSIG`, `NSEC`, `NSEC3`) that sign or prove the `CNAME` itself.
2. **No Zone Apex CNAME:** Because a zone apex must contain `SOA` and `NS` records, placing a `CNAME` at the apex (such as `example.com`) violates the exclusivity rule. Authoritative servers reject it, or misbehave unpredictably if forced. Modern DNS works around this using `SVCB`/`HTTPS` `AliasMode` (RFC 9460) or proprietary `ALIAS`/`ANAME` flattening at the authoritative server.
3. **Target Must Not Be Another CNAME (in theory) vs. Chaining (in practice):** RFC 1034 advises against pointing a `CNAME` at another `CNAME` to avoid extra lookups and loops, but real-world CDNs and SaaS providers routinely chain 2–5 `CNAME`s (`app.example.com -> edge.cdn.net -> geo.cdn.net -> A/AAAA`). Recursive resolvers must follow chains up to a configured depth limit (typically 8–16 restarts) and abort if a loop is detected.

> [!WARNING]
> An `MX`, `NS`, or `SRV` record must never point to a `CNAME`. RFC 2181 §10.3 forbids it because mail transfer agents and resolvers may refuse delivery or trigger extra uncached lookups.

## What Resolvers Return in the Answer Section

When a client queries `app.example.com` (`IN A`) and it chains through `edge.cdn.net` to `198.51.100.10`, a recursive resolver includes **every `CNAME` in the chain plus the terminal `A` RRset** in the `ANSWER` section:

```text
;; ANSWER SECTION:
app.example.com.    300  IN  CNAME  edge.cdn.net.
edge.cdn.net.       60   IN  CNAME  geo.cdn.net.
geo.cdn.net.        30   IN  A      198.51.100.10
```

Two details matter here:

- **Independent TTLs:** Each record carries its own TTL. A cache stores each RRset independently. Once `geo.cdn.net`'s 30-second TTL expires, the resolver re-queries `geo.cdn.net` directly without re-querying `app.example.com`.
- **Negative terminal results:** If the final target exists but has no records of the queried type (e.g., `AAAA` queried when only `A` exists), the resolver returns the `CNAME` chain in `ANSWER` and the target's `SOA` in `AUTHORITY` with `RCODE=NOERROR` (`NODATA`). If the final target does not exist at all, the resolver returns the `CNAME` chain in `ANSWER` and `RCODE=NXDOMAIN` (see [DNS Negative Answers and Caching](05e-dns-negative-answers-and-caching.md)).

### Does Answer Section Order Matter?

RFC 1035 does **not** require `CNAME` records to appear before the terminal `A`/`AAAA` records, nor does it preserve RRset order (RFC 2181 §5.4). An authoritative or recursive server is technically free to return `geo.cdn.net. IN A 198.51.100.10` **before** `app.example.com. IN CNAME edge.cdn.net.`.

In practice, mainstream recursive resolvers (Unbound, BIND, Knot Resolver) emit `CNAME`s in chain traversal order followed by the terminal RRset because many stub resolvers expect it.

## What glibc Actually Does

On Linux, applications calling `getaddrinfo()` pass through NSS (`nsswitch.conf`) to `libnss_dns` and `libresolv` (see [The Linux Stub Resolver](05b-linux-stub-resolver.md)). Historically, `glibc`'s DNS answer parser (`getanswer_r` / `_nss_dns_gethostbyname3_r` in `resolv/nss_dns/dns-host.c`) walked the `ANSWER` section **linearly in a single pass**, tracking a `canonical` name pointer:

1. It starts expecting records matching the queried `qname`.
2. When it encounters a `CNAME` matching the current expected name, it updates the expected name to the `CNAME` target and continues scanning forward.
3. When it encounters an `A` or `AAAA` record matching the current expected name, it appends the IP address to the result list.

Because older `glibc` versions scanned linearly without re-scanning earlier records:

- If a custom DNS server or load balancer placed the `A` record **before** the `CNAME` record, `glibc` ignored the `A` record (its owner name did not match `qname` yet), then followed the `CNAME`, reached the end of the packet with zero IPs, and failed resolution (`EAI_AGAIN` or `EAI_NODATA`).
- If two `CNAME`s in a chain arrived in reverse order, the second hop was never matched.

Modern `glibc` (2.34+ and recent maintenance releases) improved `CNAME` handling and `RES_TRUSTAD` / `getaddrinfo` robustness, and `systemd-resolved` (when queried via `nss-resolve` over D-Bus/varlink) performs its own full chain resolution before handing IPs to `glibc`. However, static binaries, older container base images (e.g., Debian 10/11, RHEL 8), and embedded systems still run single-pass stub parsers.

### Address Sorting After Resolution

Once `glibc` extracts the terminal `A` and `AAAA` addresses, `getaddrinfo()` **reorders** them according to **RFC 6724** (Default Address Selection, configurable in `/etc/gai.conf`), preferring IPv6 over IPv4 and longest-prefix matches with the host's source addresses. If `options rotate` is set in `/etc/resolv.conf`, `glibc` rotates the returned list round-robin per query—unless RFC 6724 sorting overrides it.

## Verifying CNAME Chains and Stub Behavior

Inspect a real CNAME chain and verify record order with `dig`:

```bash
# Show the full ANSWER section in wire order
dig www.github.com A +noall +answer

# Trace delegation and CNAME resolution from the root
dig +trace www.github.com A
```

Compare what `getaddrinfo()` returns to applications on your host using `getent`:

```bash
# Uses /etc/nsswitch.conf (nss-resolve or dns) and applies RFC 6724 sorting
getent ahosts www.github.com
```

To inspect the raw DNS packet order and verify whether a server emits out-of-order `CNAME`s, use Python with `dnspython`:

```python
import dns.message
import dns.query
import dns.rdatatype

q = dns.message.make_query("www.github.com", dns.rdatatype.A)
resp = dns.query.udp(q, "1.1.1.1", timeout=3.0)

print(f"RCODE: {dns.rcode.to_text(resp.rcode())}")
for rrset in resp.answer:
    print(f"  {rrset.name} {rrset.ttl} {dns.rdatatype.to_text(rrset.rdtype)} -> "
          f"{[r.to_text() for r in rrset]}")
```

## Common Failure Modes

| Failure Mode | Symptom | Root Cause | Fix |
| :--- | :--- | :--- | :--- |
| **Out-of-order `A` before `CNAME`** | `dig` shows an IP, but `curl` / `getaddrinfo()` fails with `Name or service not known` | Broken authoritative/proxy server emits `A` before `CNAME` to a single-pass `glibc` stub | Order `CNAME`s in chain order before terminal RRsets; route through Unbound/BIND |
| **CNAME loop** | Resolver returns `SERVFAIL` after a delay | `a.example.com -> b.example.com -> a.example.com` | Fix zone records; verify with `dig +trace` |
| **Dangling CNAME** | Subdomain serves attacker-controlled content or `NXDOMAIN` | `app.example.com` points to a deprovisioned SaaS/cloud hostname | Audit DNS zones and delete `CNAME`s before releasing cloud/SaaS resources |
| **Apex CNAME rejected** | Zone fails to load or `NS`/`SOA` lookups break | `CNAME` placed at zone apex alongside `SOA`/`NS` | Use `HTTPS`/`SVCB` `AliasMode` or provider `ALIAS`/`ANAME` flattening |
| **Excessive chain depth** | High first-packet latency or `SERVFAIL` | 10+ chained `CNAME`s exceed resolver `max-cname-restarts` or bloat UDP packet past 1232 bytes | Flatten internal `CNAME` chains to 1–2 hops |
