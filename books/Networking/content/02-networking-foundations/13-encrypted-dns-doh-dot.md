---
title: 'Encrypted DNS: DoT, DoH and Discovering Them'
---

# Encrypted DNS: DoT, DoH and Discovering Them

Traditional DNS over UDP/TCP port `53` sends every domain query and response in plaintext. Any on-path observer—an ISP, a public Wi-Fi operator, or a compromised transit router—can log browsing history, inject forged responses, or silently redirect traffic. Encrypted DNS wraps DNS wire messages inside **TLS** or **QUIC** to guarantee confidentiality, integrity, and server authentication against the resolver's certificate.

## Encrypted DNS Transports Compared

| Protocol | RFC | Transport & Port | ALPN | Operational Characteristics |
| --- | --- | --- | --- | --- |
| **DoT (DNS over TLS)** | RFC 7858 | TCP port `853` | `dot` | Dedicated port; easy to identify/allowlist in enterprise firewalls; supports pipelining and out-of-order responses |
| **DoH (DNS over HTTPS)** | RFC 8484 | TCP/UDP port `443` (HTTP/2 or HTTP/3) | `h2`, `h3` | Blends with HTTPS web traffic; traverses restrictive proxies/firewalls; carries HTTP header overhead |
| **DoQ (DNS over QUIC)** | RFC 9250 | UDP port `853` | `doq` | Zero TCP head-of-line blocking across concurrent queries; 1-RTT/0-RTT setup; fast connection migration |

> [!NOTE]
> Encrypted DNS protects the **stub-to-recursive** (or recursive-to-authoritative via RFC 9539 opportunistic ADoT) hop. It does **not** replace **DNSSEC**: TLS authenticates the *resolver* you are talking to, whereas DNSSEC cryptographically signs the *DNS records* themselves so even a compromised upstream cache cannot forge answers undetected.

## Client Configuration and Verification on Linux

Modern Linux distributions manage local stub resolution through `systemd-resolved` (`/etc/systemd/resolved.conf`), which natively supports **DoT** (`DNSOverTLS=yes` or `opportunistic`). For **DoH** or **DoQ**, operators typically run `dnscrypt-proxy`, `cloudflared`, `AdGuardHome`, or `CoreDNS` locally on `127.0.0.1:53`.

### Enabling Strict DoT in `systemd-resolved`

```ini
# /etc/systemd/resolved.conf.d/dot.conf
[Resolve]
DNS=1.1.1.1#cloudflare-dns.com 9.9.9.9#dns.quad9.net
DNSOverTLS=yes
DNSSEC=allow-downgrade
```

Note the `#hostname` suffix after each IP: in strict mode (`DNSOverTLS=yes`), `systemd-resolved` uses that hostname for TLS **SNI** and **certificate SAN verification**. Without `#hostname`, strict certificate verification fails against resolvers whose certs only list a domain name rather than an IP SAN.

Apply and verify live DoT status:

```bash
sudo systemctl restart systemd-resolved
resolvectl status
resolvectl query example.com
```

### Testing DoT, DoH, and DoQ Directly

Verify a DoT endpoint with `kdig` (from `knot-dnsutils`):

```bash
# DNS over TLS (port 853) with strict hostname verification
kdig -d @1.1.1.1 +tls-ca +tls-host=cloudflare-dns.com example.com A

# DNS over HTTPS (RFC 8484 POST/GET)
kdig -d @1.1.1.1 +https=/dns-query +tls-host=cloudflare-dns.com example.com A

# DNS over QUIC (port 853/UDP)
kdig -d @dns.adguard-dns.com +quic example.com A
```

Or test DoH directly using `curl` with `application/dns-message` (wire format) or DNS JSON:

```bash
# Query DoH using application/dns-json for quick debugging
curl -sS -H 'accept: application/dns-json' \
  'https://cloudflare-dns.com/dns-query?name=example.com&type=A' | jq .
```

## Discovering Encrypted Resolvers: DDR and DNR

Historically, clients could not securely discover whether a local DHCP/SLAAC network offered DoT, DoH, or DoQ, forcing browsers to hardcode centralized public DoH providers and bypass local split-horizon DNS. Two IETF standards solve automatic discovery:

### 1. DDR (Discovery of Designated Resolvers — RFC 9462)

DDR allows a client that only knows an unencrypted resolver IP (for example, `192.0.2.53` learned via DHCP) to upgrade securely:

1. Client sends a standard DNS query for the special name **`_dns.resolver.arpa`** with record type **`SVCB`** (`TYPE64`) to `192.0.2.53`.
2. The resolver replies with `SVCB` records advertising supported encrypted endpoints (`alpn="h2,h3"`, `dohpath="/dns-query{?dns}"`, `port=853`, `ipv4hint=...`, `ipv6hint=...`).
3. **Authentication check**: Before trusting the upgrade, the client connects to the advertised encrypted endpoint and verifies that the resolver's TLS certificate contains a Subject Alternative Name (SAN) matching the **original IP address** (`192.0.2.53`) in its `IP Address` SAN field. This prevents an on-path attacker from hijacking `_dns.resolver.arpa` to redirect queries to a rogue DoH server.

Test DDR against a public resolver supporting RFC 9462:

```bash
dig _dns.resolver.arpa SVCB @1.1.1.1 +short
```

### 2. DNR (Discovery of Network-designated Resolvers — RFC 9463)

DNR pushes encrypted resolver configuration directly inside **DHCPv4** (Option `162`), **DHCPv6** (Option `144`), and **IPv6 Router Advertisements** (RAs, Option `42` `Encrypted DNS`). Because the network operator explicitly provisions the Authentication Domain Name (ADN), target IPs, and SVCB parameters (`alpn`, `dohpath`), the client can verify a normal domain-name TLS certificate without needing an IP SAN on the certificate.

## Enterprise and Split-Horizon Failure Modes

| Failure Mode | Cause | Impact | Resolution |
| --- | --- | --- | --- |
| Internal corporate domains (`*.corp.internal`) fail to resolve | Browser or OS uses public DoH (`1.1.1.1` / `8.8.8.8`), bypassing local DNS | Internal services unreachable; VPN split-DNS broken | Deploy internal DoH/DoT with DNR/DDR, or use the canary domain (`use-application-dns.net` returning `NXDOMAIN`) where policy dictates |
| `DNSOverTLS=yes` breaks on captive portals | Captive portal blocks TCP/853 and intercepts UDP/53 | Wi-Fi login page never loads | Use `DNSOverTLS=opportunistic` on roaming laptops or handle captive portal via RFC 8910 DHCP option `114` |
| `DNSOverTLS=yes` fails with certificate error | Missing `#hostname` in `resolved.conf` or `IP SAN` absent on private resolver | All DNS lookups fail with `SERVFAIL` | Specify `IP#adn-hostname` in `resolved.conf` and ensure server cert includes both DNS and IP SANs |
| High latency on first query after idle | TCP/TLS/QUIC connection torn down by NAT; 2-RTT cold setup | Periodic 50–150 ms tail spikes | Enable TLS session resumption (`SessionTicket`) and keepalive/idle timeouts aligned with NAT state |

> [!WARNING]
> Setting `DNSOverTLS=opportunistic` in `systemd-resolved` provides **no protection against active downgrade attacks**: an on-path attacker simply drops TCP/853 `SYN` packets, forcing `systemd-resolved` to fall back silently to plaintext UDP/53. Use `DNSOverTLS=yes` (strict) on servers and managed endpoints whenever the upstream resolver is known to support TLS.

See [Common Application Protocols](10-common-application-protocols.md) for classic DNS UDP/TCP framing and [From a URL to a Web Response](15-from-a-url-to-a-web-response.md) for how stub resolution fits into the full connection lifecycle.
