# From a URL to a Web Response

Typing a URL into a browser or passing it to `curl` triggers a coordinated pipeline across DNS resolution, transport negotiation, TLS authentication, HTTP framing, and client-side rendering. Each component of the URL is consumed by a different layer of the stack—and never all at once by the server.

![URL components mapped to the DNS resolver, HTTP origin server, and browser DOM](../../images/diagram-url-consumers.svg)

## Anatomy of a URL and Who Reads Each Part

Consider `https://api.example.com:8443/v2/orders?status=open&limit=20#item-42`:

| Component | Value | Consumer | Wire Visibility |
| :--- | :--- | :--- | :--- |
| **Scheme** | `https` | Client application | Selects TLS + TCP/443 or QUIC/UDP/443 |
| **Host** | `api.example.com` | OS/DoH DNS resolver, TLS SNI, HTTP `Host` / `:authority` | Visible in DNS (unless DoH/DoT) and TLS ClientHello (unless ECH) |
| **Port** | `8443` | Client transport stack | Destination port in TCP/UDP header; included in `Host` if non-default |
| **Path** | `/v2/orders` | Origin HTTP server / reverse proxy | Encrypted inside TLS; sent in HTTP request target |
| **Query** | `?status=open&limit=20` | Origin HTTP server / application | Encrypted inside TLS; logged in server access logs |
| **Fragment** | `#item-42` | Client browser / SPA router **only** | **Never transmitted** over the network in HTTP requests |

> [!IMPORTANT]
> Because the fragment (`#...`) never leaves the browser, OAuth2/OIDC implicit flows historically placed tokens in fragments to keep them out of server access logs—though modern 2025-2026 deployments use Authorization Code + PKCE instead because fragments still leak via browser history and client-side JavaScript.

## Step 1: DNS Resolution and `HTTPS` Service Bindings

Before opening a socket, the client resolves `api.example.com`:

1. **Local Cache & `/etc/hosts`**: The stub resolver (`systemd-resolved` on Linux, `mDNSResponder` on macOS) checks its in-memory cache and local hosts file.
2. **Encrypted Recursive Query (DoH / DoT)**: Modern clients and OS resolvers send `A` (IPv4), `AAAA` (IPv6), and `HTTPS` (RFC 9460) queries in parallel over DoH (port 443) or DoT (port 853).
3. **`HTTPS` / `SVCB` Resource Records**: Introduced to eliminate round trips, the `HTTPS` RR tells the client before the first packet:
   - Supported ALPN protocols (`alpn="h3,h2"`), avoiding blind UDP-to-TCP probing.
   - IPv4/IPv6 hints (`ipv4hint`, `ipv6hint`).
   - **Encrypted ClientHello (ECH)** public key configuration (`ech=...`), allowing the client to encrypt the true SNI inside the TLS `ClientHello`.

```bash
# Query A, AAAA, and HTTPS service binding records for a modern domain
dig +short A cloudflare.com
dig +short AAAA cloudflare.com
dig +short HTTPS cloudflare.com
```

## Step 2: Transport Selection — Happy Eyeballs v2 and QUIC

If both IPv6 and IPv4 addresses return, the client runs **Happy Eyeballs v2 (RFC 8305)** instead of waiting for a broken IPv6 path to time out:

- Sort candidate addresses with IPv6 preferred (per RFC 6724).
- Start the first IPv6 connection attempt.
- If it does not complete within **Resolution/Connection Attempt Delay** (~250 ms), start an IPv4 attempt in parallel.
- Adopt whichever socket completes its handshake first and cancel the other.

Simultaneously, if the `HTTPS` DNS record advertises `h3` (or a prior response carried an `Alt-Svc: h3=":443"` header), modern browsers race **QUIC (UDP/443)** against **TCP+TLS (TCP/443)** with a slight head start for QUIC.

## Step 3: Handshake and Encryption (TLS 1.3 vs. HTTP/3)

Modern web traffic runs on TLS 1.3 (RFC 8446) over TCP (HTTP/1.1 or HTTP/2) or directly integrated into QUIC (HTTP/3, RFC 9114):

- **TCP + TLS 1.3 (2 RTTs cold, 1 RTT with TCP Fast Open)**:
  1. TCP `SYN` -> `SYN-ACK` -> `ACK` (1 RTT).
  2. TLS 1.3 `ClientHello` (with SNI, ALPN `h2`, key share) -> `ServerHello` + encrypted `Certificate` + `CertificateVerify` + `Finished` -> client `Finished` (1 RTT). Application HTTP/2 data rides immediately behind client `Finished`.
- **QUIC + TLS 1.3 / HTTP/3 (1 RTT cold, 0 RTT resumed)**:
  - QUIC merges transport and cryptographic handshakes into a single exchange over UDP.
  - Because each HTTP/3 request uses an independent QUIC stream, a lost UDP packet stalls only the affected stream—eliminating TCP's head-of-line blocking across multiplexed streams.
  - QUIC connections are identified by a **Connection ID (CID)** rather than the 4-tuple, enabling seamless connection migration when a mobile client switches from Wi-Fi to 5G.

## Step 4: HTTP Request, Routing, and Response

Once the TLS session is established, the client transmits the HTTP request:

```http
GET /v2/orders?status=open&limit=20 HTTP/2
Host: api.example.com
Accept: application/json
Accept-Encoding: zstd, br, gzip
```

In HTTP/2 and HTTP/3, headers are binary-encoded and compressed (HPACK in HTTP/2, QPACK in HTTP/3), and `Host` is replaced by the `:authority` pseudo-header.

At the edge or origin:
1. **TLS Termination / Reverse Proxy** (Envoy, NGINX, Caddy, Cloudflare) terminates TLS, inspects `:authority` and `:path`, enforces rate limits or WAF rules, and forwards to an upstream backend.
2. **Application Handler** parses query parameters, validates auth tokens, queries databases, and returns a status code (`200 OK`, `304 Not Modified`, `429 Too Many Requests`), caching headers (`Cache-Control: max-age=60, stale-while-revalidate=30`, `ETag`), and compressed body (`zstd` or `br`).
3. **Client Rendering**: If the response is HTML, the browser's speculative parser discovers linked CSS/JS/images, opens additional streams on the *same* HTTP/2 or HTTP/3 connection (connection coalescing), and finally scrolls to `#item-42` using the local fragment.

## Hands-On Verification with `curl`

Modern `curl` (8.x built with `nghttp3`/`quiche`) exposes exact DNS, TCP, TLS, and HTTP/3 timing breakdowns:

```bash
# Trace DNS, TCP/QUIC, TLS handshake, and TTFB timings over HTTP/2
curl -sS -o /dev/null -w "\
dns:      %{time_namelookup}s\n\
connect:  %{time_connect}s\n\
tls:      %{time_appconnect}s\n\
ttfb:     %{time_starttransfer}s\n\
total:    %{time_total}s\n\
http_ver: %{http_version}\n\
remote:   %{remote_ip}:%{remote_port}\n" \
  https://cloudflare.com/

# Force HTTP/3 (QUIC) if supported by your local curl build
curl -I --http3-only https://cloudflare.com/
```

## Production Failure Modes

### 1. UDP/443 Blocked or MTU Black-Holed for HTTP/3

Enterprise firewalls frequently block outbound UDP/443 or drop fragmented UDP packets, and QUIC implementations pad initial `ClientHello` packets to 1200+ bytes to enforce path MTU minimums. If UDP/443 is black-holed, browsers fall back to TCP+TLS after ~300 ms, adding tail latency unless `Alt-Svc` fallback caching is tuned.

### 2. HTTP/2 Connection Coalescing Collisions

Browsers reuse a single HTTP/2 or HTTP/3 connection for two different hostnames (e.g., `a.example.com` and `b.example.com`) if both resolve to the same IP and share a wildcard or SAN TLS certificate. If `b.example.com` is routed to a different backend pool behind the same edge VIP, requests for `b` can hit `a`'s backend and trigger `421 Misdirected Request`.

### 3. TLS SNI vs. HTTP `Host` Mismatch (Domain Fronting Rejection)

Modern CDNs and reverse proxies (Cloudflare, Fastly, AWS CloudFront) enforce strict equality between the TLS SNI hostname and the HTTP `Host`/`:authority` header, returning `400`/`403`/`421` when they diverge.

### 4. Stale `Cache-Control` and Vary-Header Omissions

Returning `Content-Encoding: br` or `zstd` without `Vary: Accept-Encoding` causes shared CDNs to serve Brotli-compressed bytes to legacy clients that only support `gzip`. Always pair content negotiation with accurate `Vary` headers and explicit `Cache-Control` directives.
