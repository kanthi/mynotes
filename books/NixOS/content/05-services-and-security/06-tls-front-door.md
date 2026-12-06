---
title: TLS and reverse-proxy front door
---

# TLS and reverse-proxy front door

Exposing application servers directly to the internet duplicates TLS certificate management, header sanitization, rate limiting, and connection-timeout logic across every runtime. A dedicated reverse-proxy front door terminates TLS 1.3 (and HTTP/3 QUIC) at the host boundary, automates ACME certificate lifecycle, enforces security headers, and forwards traffic to backend services bound strictly to loopback (`127.0.0.1`) or Unix domain sockets.

## Choosing a reverse proxy on NixOS

| Proxy | ACME Integration | Config Reload | Best Fit |
| :--- | :--- | :--- | :--- |
| **Caddy** (`services.caddy`) | Built-in automatic HTTPS (HTTP-01, TLS-ALPN-01, DNS-01 via plugins) | Zero-downtime admin API / `caddy reload` | Most single-host and homelab deployments; minimal boilerplate |
| **Nginx** (`services.nginx`) | External via NixOS `security.acme` module | Graceful worker reload (`SIGHUP`) | High-throughput static serving, complex `location` rewrites, strict mTLS |
| **Traefik** (`services.traefik`) | Built-in ACME + dynamic providers | Dynamic file/socket watch | Container-heavy hosts needing label-driven routing |

## Pattern 1: Caddy with automatic TLS and Unix sockets

Caddy handles TLS 1.3, OCSP stapling, HTTP-to-HTTPS redirects, and ACME renewals out of the box without separate `security.acme` units. Binding upstreams to Unix domain sockets eliminates local TCP port collisions and allows kernel-enforced filesystem permissions between the proxy and the backend.

```nix
{ config, pkgs, ... }:
{
  services.caddy = {
    enable = true;
    email = "ops@example.com";

    # Optional: build Caddy with a DNS-01 provider plugin for wildcard or private LAN certs
    # package = pkgs.caddy.withPlugins {
    #   plugins = [ "github.com/caddy-dns/cloudflare@v0.2.1" ];
    #   hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
    # };

    globalConfig = ''
      servers {
        protocols h1 h2 h3
      }
    '';

    virtualHosts."app.example.com".extraConfig = ''
      encode zstd gzip

      header {
        Strict-Transport-Security "max-age=31536000; includeSubDomains; preload"
        X-Content-Type-Options "nosniff"
        Referrer-Policy "strict-origin-when-cross-origin"
        -Server
      }

      reverse_proxy unix//run/myapp/http.sock {
        header_up X-Real-IP {remote_host}
      }
    '';
  };

  # Grant caddy access to the backend's runtime socket directory
  users.users.caddy.extraGroups = [ "myapp" ];

  # Open TCP 80 (HTTP->HTTPS + HTTP-01), TCP 443 (TLS), and UDP 443 (HTTP/3 QUIC)
  networking.firewall.allowedTCPPorts = [ 80 443 ];
  networking.firewall.allowedUDPPorts = [ 443 ];
}
```

> [!TIP]
> When using Unix domain sockets for `reverse_proxy`, configure the backend systemd unit with `RuntimeDirectory = "myapp"` and `RuntimeDirectoryMode = "0750"`, and have the backend create its socket with `0660` permissions owned by group `myapp`. That guarantees no unprivileged local user can connect directly to the backend bypassing Caddy.

## Pattern 2: Nginx with `security.acme` DNS-01

For internal services that must not expose port 80 to the public internet, DNS-01 challenges prove domain ownership via TXT records. NixOS's `security.acme` module runs Lego in dedicated systemd timers and automatically wires `useACMEHost` virtual hosts to depend on `acme-finished-<domain>.target`.

```nix
{ config, ... }:
{
  security.acme = {
    acceptTerms = true;
    defaults.email = "ops@example.com";

    certs."internal.example.com" = {
      domain = "*.internal.example.com";
      extraDomainNames = [ "internal.example.com" ];
      dnsProvider = "cloudflare";
      # Provided at runtime by sops-nix or agenix:
      # CLOUDFLARE_DNS_API_TOKEN=...
      environmentFile = config.sops.secrets."acme/cloudflare_env".path;
      group = "nginx";
    };
  };

  services.nginx = {
    enable = true;
    recommendedTlsSettings = true;
    recommendedOptimisation = true;
    recommendedGzipSettings = true;
    recommendedProxySettings = true;

    virtualHosts."grafana.internal.example.com" = {
      useACMEHost = "internal.example.com";
      forceSSL = true;
      http2 = true;
      http3 = true;

      locations."/" = {
        proxyPass = "http://127.0.0.1:3000";
        proxyWebsockets = true;
        extraConfig = ''
          proxy_read_timeout 300s;
        '';
      };
    };
  };

  networking.firewall.allowedTCPPorts = [ 80 443 ];
  networking.firewall.allowedUDPPorts = [ 443 ];
}
```

## Mutual TLS (mTLS) for administrative endpoints

Publicly reachable admin panels (Prometheus, Grafana, Vault UI) benefit from mTLS at the front door so unauthenticated clients fail during the TLS handshake before reaching the application parser:

```nix
{ ... }:
{
  services.nginx.virtualHosts."admin.example.com" = {
    useACMEHost = "internal.example.com";
    forceSSL = true;
    extraConfig = ''
      ssl_client_certificate /etc/pki/internal-client-ca.crt;
      ssl_verify_client on;
      ssl_verify_depth 2;
    '';
    locations."/" = {
      proxyPass = "http://127.0.0.1:9090";
      extraConfig = ''
        proxy_set_header X-Client-CN $ssl_client_s_dn_cn;
      '';
    };
  };
}
```

## Operational verification

Verify TLS negotiation, ALPN protocol selection, certificate chain validity, and ACME timer status from both the host and an external client:

```bash
# Inspect TLS 1.3 handshake, ALPN, and certificate chain
openssl s_client -connect app.example.com:443 -servername app.example.com -alpn h2 </dev/null

# Verify HTTP/3 (QUIC) over UDP 443 (requires curl built with HTTP/3 support)
curl -vI --http3-only https://app.example.com

# Check ACME renewal timers and last execution logs (Nginx + security.acme)
systemctl list-timers 'acme-*'
journalctl -u acme-internal.example.com.service -n 50 --no-pager

# Check Caddy ACME state and reload status
journalctl -u caddy.service -n 50 --no-pager
```

## Failure-mode analysis

1. **Let's Encrypt production rate limits**: Testing broken DNS-01 credentials or flapping hostnames against the production ACME directory triggers a 7-day lockout (50 certificates per registered domain per week). Always validate new setups first with `security.acme.defaults.server = "https://acme-staging-v02.api.letsencrypt.org/directory";` (or Caddy's `acme_ca https://acme-staging-v02.api.letsencrypt.org/directory`).
2. **Nginx boot race before initial certificate issuance**: On a fresh host, `nginx` cannot start until `/var/lib/acme/<domain>/fullchain.pem` exists. NixOS prevents this with `acme-finished-<domain>.target`, which blocks `nginx.service` until the self-signed bootstrap or ACME cert is written. If you override `systemd.services.nginx.after` manually, preserve that dependency or Nginx will crash-loop on first boot.
3. **Broken WebSockets, gRPC, or Server-Sent Events (SSE)**: Default Nginx proxy buffering stalls SSE and drops WebSocket upgrades. Set `proxyWebsockets = true` in NixOS `services.nginx`, and add `proxy_buffering off;` for SSE endpoints; in Caddy, use `flush_interval -1` inside `reverse_proxy` for streaming responses.
4. **Bypassing the front door via `0.0.0.0` backend bindings**: If a backend listens on `0.0.0.0:3000` and a firewall rule is overly permissive, clients can hit port 3000 directly over plaintext HTTP, bypassing TLS and mTLS checks. Always bind backends to `127.0.0.1` or a Unix socket.

For host firewall rules and nftables integration, see [firewall discipline](05-firewall-discipline.md). For isolating the proxy and backend services with systemd sandboxing, see [hardening](04-hardening.md), and for provisioning DNS-01 API tokens safely, see [sops-nix](02-sops-nix.md).

## Nginx configuration under NixOS

The NixOS Nginx module assembles configuration from typed options and generated snippets; it is not simply a pointer to an arbitrary `nginx.conf`. Model virtual hosts, upstreams, TLS, and locations through module options where possible, and use carefully scoped extra configuration for directives the module does not expose. Validate the generated configuration before activation, bind application backends to loopback or a Unix socket, and let the reverse proxy own the public TLS boundary. This keeps the host declaration reviewable while still allowing standard Nginx behavior. Reference: [a production Nginx setup on NixOS](https://bkiran.com/blog/using-nginx-in-nixos).
