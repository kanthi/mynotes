---
title: 'EDNS Client Subnet: Geo-Answers, Cache Scope, Privacy and Split-Horizon Pitfalls'
---

# EDNS Client Subnet: Geo-Answers, Cache Scope, Privacy and Split-Horizon Pitfalls

When an endpoint queries a remote recursive resolver (such as `8.8.8.8` or a centralized ISP resolver in another region), the authoritative CDN nameserver sees only the **recursive resolver's IP address**, not the client's IP. Without knowing where the client actually sits, GeoDNS steers traffic to the wrong continent's edge POP. **EDNS Client Subnet (ECS)** solves that routing problem at the cost of cache fragmentation and client-prefix exposure, while **Split-Horizon DNS** solves internal/external routing at the cost of DNSSEC and resolver-bypass fragility.

## EDNS Client Subnet Mechanics (RFC 7871)

ECS is carried inside the `OPT` pseudo-record (EDNS0, option code `8`, `CLIENT-SUBNET`). It transmits a **truncated** client network prefix—never a full `/32` or `/128` host address—so the authoritative server can return a topologically close answer without learning the exact client host.

```text
+---------------------------------------------------------------+
| OPTION-CODE = 8 (ECS)          | OPTION-LENGTH                |
+---------------------------------------------------------------+
| FAMILY (1=IPv4, 2=IPv6)        | SOURCE PREFIX-LENGTH         |
+---------------------------------------------------------------+
| SCOPE PREFIX-LENGTH            | ADDRESS (variable, padded)   |
+---------------------------------------------------------------+
```

- **`SOURCE PREFIX-LENGTH`:** Set by the recursive resolver in the query. Industry standard is `/24` for IPv4 and `/56` for IPv6. Setting `SOURCE = 0` signals an explicit **opt-out** (do not personalize the answer by client subnet).
- **`SCOPE PREFIX-LENGTH`:** Set to `0` in the query, and populated by the **authoritative server** in the response to declare how broadly the answer is valid:
  - `SCOPE = 0`: The answer is globally valid (no geo-variance); the resolver can cache it once for all clients.
  - `SCOPE = 24` (or `/16`, `/20`): The answer is specific to that client subnet and must be cached **only** for clients matching that prefix.

## Cache Partitioning and Memory Impact

Without ECS, a recursive resolver keys its cache on `(QNAME, QTYPE, QCLASS)`—one entry serves every user behind that resolver.

With ECS enabled, the cache key expands to:

$$\text{Cache Key} = (\text{QNAME},\ \text{QTYPE},\ \text{QCLASS},\ \text{Client Subnet} / \text{SCOPE})$$

If an authoritative CDN returns `SCOPE=24` for a popular domain, a large ISP resolver serving 50,000 `/24` customer prefixes must store **50,000 separate cache entries** and send 50,000 upstream queries instead of 1. That drops cache hit ratios sharply and amplifies upstream latency for long-tail `/24`s.

### Privacy Posture Across Public Resolvers

Because ECS reveals the user's `/24` (roughly neighborhood/ISP-PoP granularity) to third-party authoritative servers—and is visible in plaintext if upstream authoritative queries run over UDP/53—major public resolvers take different stances:

| Resolver | Default ECS Behavior | Rationale |
| :--- | :--- | :--- |
| **Cloudflare (`1.1.1.1`)** | Disabled (never sends ECS) | Prioritizes client IP privacy and maximum cache hit ratio; relies on anycast PoP proximity. |
| **Quad9 (`9.9.9.9`)** | Disabled by default (optional ECS endpoint available) | Avoids leaking client subnets to third-party authoritative servers. |
| **Google (`8.8.8.8`)** | Enabled (`/24` IPv4, `/56` IPv6) for supporting/allowlisted auth servers | Optimizes CDN steering when clients are far from the Google PoP. |

### Configuring ECS in Unbound

Unbound requires the `subnetcache` module (compiled in with `--enable-subnet`) to handle ECS safely:

```yaml
server:
  module-config: "subnetcache validator iterator"
  send-client-subnet: 0.0.0.0/0
  send-client-subnet: ::/0
  max-client-subnet-ipv4: 24
  max-client-subnet-ipv6: 56
  client-subnet-always-forward: no
```

Setting `client-subnet-always-forward: no` ensures Unbound checks its global (non-ECS) cache before forwarding an ECS query upstream.

## Inspecting ECS with `dig`

Use `dig +subnet` to simulate a client prefix and observe how an authoritative server adjusts `SCOPE` and the returned IP:

```bash
# Query with a simulated North American /24 prefix
dig @8.8.8.8 www.example.com A +subnet=192.0.2.0/24

# Look for CLIENT-SUBNET in the OPT PSEUDOSECTION:
# ; CLIENT-SUBNET: 192.0.2.0/24/24  (Source=24, Scope=24)
```

If the authoritative server does not support ECS or serves a single global IP, it either omits `CLIENT-SUBNET` from the response or returns `Scope=0`.

## Split-Horizon DNS Architecture and Pitfalls

**Split-Horizon (Split-View) DNS** serves different answers for the same domain name depending on the client's source IP:

- **Internal view** (LAN / VPN clients): `app.corp.example` → `10.20.30.40` (private RFC 1918 IP).
- **External view** (Internet clients): `app.corp.example` → `198.51.100.40` (public load balancer VIP).

In **BIND 9**, this is implemented with `view` blocks and `match-clients`:

```text
view "internal" {
    match-clients { 10.0.0.0/8; 192.168.0.0/16; };
    zone "corp.example" {
        type primary;
        file "/etc/bind/zones/corp.example.internal";
    };
};

view "external" {
    match-clients { any; };
    recursion no;
    zone "corp.example" {
        type primary;
        file "/etc/bind/zones/corp.example.external";
    };
};
```

### Five Production Pitfalls of Split-Horizon

1. **Browser DoH / DoT bypass:** Modern browsers enable DNS-over-HTTPS (`1.1.1.1`, `8.8.8.8`) by default. A laptop on the corporate VPN that sends DNS to `1.1.1.1` receives the *external* IP (or `NXDOMAIN` for internal-only names) instead of the internal view.
2. **DNSSEC validation breakage:** If `corp.example` is DNSSEC-signed externally (with a `DS` record in `.example`), but the internal view is unsigned—or signed with a different ZSK/KSK—any validating internal resolver will reject the internal answer as `SERVFAIL`. Both views must either share the signing keys or use an unsigned delegated subzone (`internal.corp.example`).
3. **Cross-view cache poisoning:** Never forward both internal and external clients through the same recursive cache instance without view-aware cache separation; the first client's answer poisons the cache for everyone else.
4. **TSIG view routing on zone transfers:** When a primary and secondary share IP addresses across views, `match-clients` must match **distinct TSIG keys** (`key "xfr-internal";` vs `key "xfr-external";`) so the internal secondary does not accidentally pull the external zone file.
5. **NAT hairpinning failures:** If an internal client caches the external VIP while on cellular/home Wi-Fi and then connects to the corporate VPN, its browser may hit the public VIP from inside the LAN and fail if the edge firewall lacks NAT hairpinning.

> [!TIP]
> Avoid split-horizon on the same FQDN in greenfield designs. Instead, place internal-only services under a dedicated subdomain (`api.internal.corp.example` or `corp.internal` per RFC 9476 / ICANN reserved `.internal`) and keep `app.corp.example` globally consistent over TLS/Zero-Trust proxies.

## Related Chapters

- [DNS Authoritative and Recursive](05-dns-authoritative-and-recursive.md) — recursive caching and authoritative separation.
- [The Linux Stub Resolver Measured](05b-linux-stub-resolver.md) — why `resolv.conf` must never mix internal and external resolvers.
- [Zone Transfers: AXFR, IXFR, NOTIFY and TSIG](05c-zone-transfers-notify-tsig.md) — using distinct TSIG keys to isolate multi-view zone transfers.
