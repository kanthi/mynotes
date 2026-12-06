---
title: 'SVCB and HTTPS Records: Service Binding in the DNS (RFC 9460 and 9461)'
---

# SVCB and HTTPS Records: Service Binding in the DNS (RFC 9460 and 9461)

Legacy DNS `A` and `AAAA` records answer only one question: *which IP address hosts this name?* They tell a client nothing about which transport protocol to speak (TCP vs. QUIC/HTTP/3), which port to connect to, or which **Encrypted Client Hello (ECH)** public key to use before sending the TLS `ClientHello`. Clients previously discovered HTTP/3 via an extra HTTP `Alt-Svc` header round trip and could not encrypt SNI on the first packet. **`SVCB`** (RRTYPE `64`) and **`HTTPS`** (RRTYPE `65`) solve this by packing service-binding metadata directly into DNS (RFC 9460).

## `SVCB` and `HTTPS` Record Structure

`SVCB` is the generic service-binding record (for any protocol scheme, or DNS resolvers via RFC 9461), while `HTTPS` is a specialized alias of `SVCB` dedicated to `https://` and `http://` origins. Both share the exact same wire format:

```text
<OwnerName>  <TTL>  IN  HTTPS  <SvcPriority>  <TargetName>  <SvcParams...>
```

There are two operational modes determined by `SvcPriority`:

### 1. AliasMode (`SvcPriority = 0`)

When `SvcPriority` is `0`, the record acts as an **apex-safe `CNAME`**. Standard `CNAME` records are illegal at a zone apex (`example.com`) because `CNAME` cannot coexist with `SOA`, `NS`, or `MX` records. `HTTPS` `SvcPriority=0` has no such restriction:

```text
example.com.  300  IN  HTTPS  0  edge.cdn.example.net.
```

A client resolving `https://example.com` follows the `HTTPS` AliasMode pointer to `edge.cdn.example.net` and uses its `HTTPS` ServiceMode (or `A`/`AAAA`) records, while `example.com`'s `SOA`, `NS`, and `MX` records remain intact.

### 2. ServiceMode (`SvcPriority >= 1`)

When `SvcPriority` is `1` or greater (lower numbers have higher preference), the record provides concrete connection parameters (`SvcParams`) for `TargetName` (`.` is shorthand for the owner name itself):

```text
www.example.com.  300  IN  HTTPS  1  .  (
    alpn="h3,h2"
    ipv4hint=198.51.100.10
    ipv6hint=2001:db8::10
    ech="AEX+DQBB..."
)
```

| `SvcParam` Key | Purpose | Example Value |
| :--- | :--- | :--- |
| `alpn` | Ordered list of supported Application-Layer Protocol Negotiation IDs. | `alpn="h3,h2"` (try QUIC HTTP/3 immediately, fall back to HTTP/2) |
| `no-default-alpn` | Prevents falling back to the scheme's default ALPN (`http/1.1` / `h2`) if `alpn` fails. | Flag (no value) |
| `port` | Overrides the default port (`443` for `HTTPS`) without needing `SRV`. | `port=8443` |
| `ipv4hint` / `ipv6hint` | Advisory IP addresses included to avoid waiting for separate `A`/`AAAA` lookups if they arrive later. | `ipv4hint=198.51.100.10` |
| `ech` | Base64-encoded `ECHConfigList` for TLS 1.3 **Encrypted Client Hello**, hiding the real SNI from passive observers. | `ech="AEX+DQBB..."` |
| `dohpath` | URI template for DNS-over-HTTPS endpoints (RFC 9461). | `dohpath="/dns-query{?dns}"` |

> [!NOTE]
> `ipv4hint` and `ipv6hint` are **hints**, not authoritative overrides. Compliant clients still issue `A` and `AAAA` queries in parallel with `HTTPS` and prefer the actual `A`/`AAAA` answers when available. Authoritative and recursive servers should also populate the `Additional` section of an `HTTPS` response with the `TargetName`'s `A`/`AAAA` records so everything arrives in a single packet.

## How Clients Connect with `HTTPS` Records

When a modern browser navigates to `https://www.example.com/`:

1. The stub resolver issues **`A`**, **`AAAA`**, and **`HTTPS`** queries **concurrently** in parallel.
2. When the `HTTPS` record returns `alpn="h3,h2" ech="..."`, the browser immediately:
   - Opens a **QUIC (UDP/443)** socket for HTTP/3 on the very first packet—zero `Alt-Svc` warm-up round trips required.
   - Encrypts the inner TLS `ClientHello` (containing `www.example.com` SNI) using the `ech` public key, placing only a public-facing outer SNI on the wire.
3. If `h3` is blocked by a corporate UDP/443 firewall, Happy Eyeballs races TCP/443 (`h2`) seamlessly.

## Discovery of Designated Resolvers (DDR, RFC 9461)

RFC 9461 uses `SVCB` records at the special name `_dns.resolver.arpa` so stub resolvers can automatically upgrade plaintext UDP/53 to encrypted **DoH**, **DoT**, or **DoQ**:

1. A client configured with an unencrypted resolver IP (e.g., `1.1.1.1` or `8.8.8.8` learned via DHCP) queries `SVCB _dns.resolver.arpa` against that resolver.
2. The resolver returns `SVCB` records advertising its encrypted endpoints:
   - `1 dns.google. alpn="h2,h3" port=443 dohpath="/dns-query{?dns}"`
   - `2 dns.google. alpn="dot" port=853`
3. The client connects over TLS to `dns.google` and verifies that the server's X.509 certificate contains **both** the `TargetName` (`dns.google`) and the original resolver IP (`8.8.8.8`) in its Subject Alternative Name (SAN) before trusting the upgrade.

## Querying `HTTPS` and `SVCB` Records

Modern `dig` (BIND 9.16+) and `kdig` decode `SVCB`/`HTTPS` parameters natively:

```bash
# Inspect HTTPS records (ALPN, IP hints, and ECH config) for a production domain
dig @1.1.1.1 cloudflare.com HTTPS +noall +answer +additional

# Query DDR (RFC 9461) SVCB record to discover encrypted DNS endpoints
dig @8.8.8.8 _dns.resolver.arpa SVCB +noall +answer +additional
```

## Production Failure Modes

- **Middlebox drops on RRTYPE 65 (`HTTPS`):** Older enterprise DNS proxies or CPE routers that do not recognize RRTYPE `65` sometimes drop the query silently or return `FORMERR`/`NOTIMP` instead of `NODATA`. If a client's Happy Eyeballs timer waits indefinitely for the `HTTPS` reply before starting TCP, connection setup stalls by several seconds. Modern clients bound the `HTTPS` wait window tightly (e.g., 50 ms after `A`/`AAAA` arrive).
- **Stale `ech` keys in DNS:** Rotating an ECH key pair on the CDN edge while old `HTTPS` records remain cached in recursive resolvers causes TLS handshakes to fail decryption. TLS 1.3 ECH handles this via **`retry_configs`**: the server completes a fallback handshake using the outer public name and returns fresh `ECHConfigList` bytes inside the encrypted `EncryptedExtensions`, allowing the client to retry securely.
- **AliasMode loops or mixed `CNAME` + `HTTPS`:** Never configure both a `CNAME` and an `HTTPS` record at the same owner name (RFC 1034 forbids `CNAME` coexisting with any other RRtype except DNSSEC records). Use `HTTPS` `SvcPriority=0` at the apex instead.
- **Forged `HTTPS` / `ech` downgrade:** Without DNSSEC, an on-path attacker can strip the `HTTPS` record (returning `NODATA`) to force an ECH downgrade back to plaintext SNI, or alter `ipv4hint`/`port`. Pair `HTTPS` records with DNSSEC signing so validating resolvers protect service-binding integrity.

## Related Chapters

- [DNS Authoritative and Recursive](05-dns-authoritative-and-recursive.md) — how recursive resolvers fetch and cache records.
- [Negative Answers in DNS](05e-dns-negative-answers-and-caching.md) — why `HTTPS` queries to domains without `HTTPS` records generate high `NODATA` volume.
- [DNS Cache Poisoning After Kaminsky](05g-dns-cache-poisoning-0x20-cookies.md) — protecting `HTTPS` and `ech` parameters with DNSSEC.
