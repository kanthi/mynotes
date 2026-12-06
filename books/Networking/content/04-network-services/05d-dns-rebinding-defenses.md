---
title: 'DNS Rebinding: How a Web Page Reaches Your LAN, and the Three Places to Stop
  It'
---

# DNS Rebinding: How a Web Page Reaches Your LAN, and the Three Places to Stop It

DNS rebinding turns any user's web browser into an authenticated proxy into their localhost (`127.0.0.1`), home router (`192.168.1.1`), or cloud instance metadata endpoint (`169.254.169.254`). Because the browser's Same-Origin Policy (SOP) enforces isolation by **origin tuple** `(scheme, hostname, port)` rather than by resolved IP address, changing the IP behind a hostname mid-session bypasses SOP completely.

## How the Attack Works

Suppose a developer runs an unauthenticated admin API on `http://127.0.0.1:8080/api/secrets` or an internal dashboard on `http://192.168.1.1:8080/`. The user visits `http://rebind.attacker.example:8080/`:

1. **Initial resolution (public IP):** The browser resolves `rebind.attacker.example` and receives `198.51.100.10` with `TTL=0` (or `TTL=1`). The browser loads HTML and JavaScript from `198.51.100.10:8080`.
2. **Cache eviction or failover:** The JavaScript waits for the short DNS TTL to expire—or bypasses browser DNS pinning (often 60 seconds) by either:
   - Returning **two `A` records** (`198.51.100.10` and `127.0.0.1`): once the JS loads, the attacker's server drops or `RST`s port `8080` on `198.51.100.10`, causing the browser's connection failover to immediately try `127.0.0.1:8080`.
   - Issuing hundreds of `fetch()` requests to random subdomains (`x1.rebind.attacker.example` … `x1000.rebind.attacker.example`) to evict the pinned entry from the browser's fixed-size host cache.
3. **Second resolution (private IP):** The browser sends `GET /api/secrets HTTP/1.1` with `Host: rebind.attacker.example:8080` to `127.0.0.1:8080`.
4. **Same-Origin read:** Because the origin is still `http://rebind.attacker.example:8080`, the browser allows the attacker's JavaScript to read the full HTTP response and exfiltrate it back to the attacker.

Stopping DNS rebinding reliably requires defense-in-depth at **three independent layers**: the recursive resolver, the browser, and the target service itself.

## Defense 1: The Recursive Resolver (Rebind Protection)

Your local or corporate recursive resolver sits on the DNS resolution path and can strip or refuse responses that map public domain names to private, loopback, or link-local IP ranges.

### Filtering Rules and IPv4-Mapped IPv6 Bypass

Rebind filters must block **all** non-global ranges—not only RFC 1918—including:

- IPv4 loopback (`127.0.0.0/8`), unspecified (`0.0.0.0/8`), RFC 1918 (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), link-local / cloud metadata (`169.254.0.0/16`), and CGNAT (`100.64.0.0/10`).
- IPv6 loopback (`::1/128`), unspecified (`::/128`), Unique Local Addresses (`fc00::/7`), link-local (`fe80::/10`), and **IPv4-mapped IPv6 addresses** (`::ffff:0:0/96`, such as `::ffff:127.0.0.1`).

In **Unbound** (`/etc/unbound/unbound.conf`), configure `private-address` for all non-global prefixes and `private-domain` only for your own internal zones:

```yaml
server:
  private-address: 0.0.0.0/8
  private-address: 10.0.0.0/8
  private-address: 100.64.0.0/10
  private-address: 127.0.0.0/8
  private-address: 169.254.0.0/16
  private-address: 172.16.0.0/12
  private-address: 192.168.0.0/16
  private-address: ::1/128
  private-address: fc00::/7
  private-address: fe80::/10
  private-address: ::ffff:0:0/96

  # Explicitly allow internal domains to resolve to private IPs
  private-domain: "corp.example"
  private-domain: "home.arpa"
```

In **dnsmasq**, enable `stop-dns-rebind` (and `rebind-localhost-ok` only if needed for RBLs):

```text
stop-dns-rebind
rebind-domain-ok=/corp.example/home.arpa/
```

> [!WARNING]
> Resolver-level rebind protection is **bypassed** whenever a browser or application uses DNS-over-HTTPS (DoH) or DNS-over-TLS (DoT) directly to a public resolver (`1.1.1.1`, `8.8.8.8`), because public resolvers do not strip RFC 1918 answers by default. Enterprise networks must pair resolver filtering with browser policy or Layer 2/3 defenses.

## Defense 2: The Browser (Private Network Access)

Modern browsers enforce **Private Network Access (PNA)** / Local Network Access controls that classify IP destinations into three scopes: `local` (loopback), `private` (RFC 1918 / ULA / link-local), and `public` (globally routable).

When a `public` website attempts to fetch a `private` or `local` address (even via DNS rebinding):

1. The browser requires a **secure context** (`https://`), blocking plain `http://` rebinding pages from reaching private/local targets in enforced configurations.
2. Before sending the actual request, the browser sends a **CORS preflight `OPTIONS` request** with `Access-Control-Request-Private-Network: true`.
3. Unless the target service explicitly replies with `Access-Control-Allow-Private-Network: true` and valid CORS origin headers, the browser aborts the request.
4. Browsers also explicitly block fetches targeting `0.0.0.0` (which Linux/macOS route to `localhost`), closing the `0.0.0.0`-day bypass against local developer servers.

> [!NOTE]
> Browser PNA enforcement continues to evolve across Chromium, Firefox, and Safari, and older or embedded HTTP clients (`curl`, Electron apps without PNA, IoT webviews) do not enforce it. Never rely on the browser alone.

## Defense 3: The Target Service (`Host` Header, TLS, and Auth)

The target HTTP service always receives the attacker's hostname in the HTTP `Host` header (`Host: rebind.attacker.example:8080`). Validating the `Host` header on every request stops DNS rebinding regardless of which DNS server or browser the victim used.

### Mandatory Service Controls

1. **Strict `Host` header allowlist:** Reject any request whose `Host` header (normalized without port, or exact `host:port`) does not match an explicit allowlist (`localhost`, `127.0.0.1`, `[::1]`, or the service's configured FQDN). Return `403 Forbidden` or `421 Misdirected Request`.
2. **Require authentication:** Never treat "bound to `127.0.0.1`" or "on the internal LAN" as authorization. Require a bearer token, session cookie (`SameSite=Lax`/`Strict`), or mTLS.
3. **Serve over HTTPS with a valid certificate:** An attacker's domain (`rebind.attacker.example`) cannot present a valid certificate trusted for `router.corp.example`, and an `https://` attacker page cannot downgrade a subresource fetch to `http://127.0.0.1` due to mixed-content blocking.

### Runnable `Host`-Validation Pattern (Python)

The following minimal HTTP handler demonstrates `Host` header enforcement for local services:

```python
from http.server import BaseHTTPRequestHandler, HTTPServer

ALLOWED_HOSTS = {"localhost:8080", "127.0.0.1:8080", "[::1]:8080"}


class RebindSafeHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        host = self.headers.get("Host", "").lower()
        if host not in ALLOWED_HOSTS:
            self.send_response(421)
            self.end_headers()
            self.wfile.write(b"Misdirected Request: invalid Host header\n")
            return

        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK\n")


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8080), RebindSafeHandler).serve_forever()
```

Verify the defense locally with `curl`:

```bash
# Legitimate local request succeeds (200 OK)
curl -i http://127.0.0.1:8080/

# Simulated DNS rebinding request with attacker Host header is rejected (421)
curl -i -H "Host: rebind.attacker.example:8080" http://127.0.0.1:8080/
```

## Summary of the Three Layers

| Layer | Mechanism | Defeats | Bypassed When |
| :--- | :--- | :--- | :--- |
| **Recursive Resolver** | Strip private/loopback/IPv4-mapped answers (`private-address`) | Plain DNS rebinding for all apps on the host | Client uses external DoH/DoT |
| **Browser** | Private Network Access (`OPTIONS` preflight + `0.0.0.0` block) | Malicious web pages reaching LAN/localhost | Non-browser clients or older browsers |
| **Target Service** | `Host` header allowlist + auth + HTTPS | All DNS rebinding, even with external DoH or `curl` | Service trusts `Host` blindly |

## Related Chapters

- [DNS Authoritative and Recursive](05-dns-authoritative-and-recursive.md) — recursive resolver deployment and hardening.
- [The Linux Stub Resolver Measured](05b-linux-stub-resolver.md) — configuring hosts to use a trusted local recursive resolver.
- [EDNS Client Subnet and Split-Horizon Pitfalls](05f-edns-client-subnet-and-split-horizon.md) — managing internal `private-domain` exceptions safely.
