---
title: Firewall discipline
---

# Firewall discipline

A NixOS host defaults to **no open inbound ports** once `networking.firewall.enable = true` is set, but default-deny is easily undermined in practice: opening management ports on `0.0.0.0` instead of a VPN interface, leaving `trustedInterfaces` overly broad, or letting container engines rewrite host firewall chains behind `networking.firewall`'s back.

## Native `nftables` vs. Legacy `iptables` Wrapper

On modern NixOS (25.11+), enable the native `nftables` backend so the kernel evaluates a single atomic ruleset instead of translating legacy `iptables` calls:

```nix
{ ... }:
{
  networking.nftables.enable = true;

  networking.firewall = {
    enable = true;
    # Deny all inbound traffic by default; allow only explicitly listed ports
    allowedTCPPorts = [ 80 443 ];
    allowedUDPPorts = [ 51820 ]; # WireGuard endpoint

    # Never expose SSH, databases, or metrics on public WAN interfaces
    interfaces."wg0".allowedTCPPorts = [ 22 9100 ];
    interfaces."tailscale0".allowedTCPPorts = [ 22 5432 9100 ];

    # Loose reverse-path filtering prevents dropping asymmetric VPN/multi-WAN traffic
    checkReversePath = "loose";
    logRefusedConnections = true;
    logRefusedPackets = false; # Avoid journald flood under internet port scans
  };
}
```

> [!TIP]
> Scope administrative services (`22` for SSH, `9100` for Prometheus `node_exporter`, `5432` for PostgreSQL) to `interfaces."wg0".allowedTCPPorts` rather than global `allowedTCPPorts`. Even if a service binds to `0.0.0.0`, the host firewall blocks packets arriving on `eth0`.

## Custom `nftables` Tables for Rate Limiting and Policy

When `networking.firewall` is too coarse—for example, when you need per-source-IP rate limiting on SSH or custom forwarding rules—attach an atomic `networking.nftables.tables` block alongside `networking.firewall`:

```nix
{ ... }:
{
  networking.nftables.tables."custom-ratelimit" = {
    family = "inet";
    content = ''
      chain input {
        type filter hook input priority filter - 5; policy accept;

        # Rate-limit new SSH connections on public interfaces
        iifname "eth0" tcp dport 22 ct state new limit rate 5/minute burst 10 packets accept
        iifname "eth0" tcp dport 22 ct state new drop
      }
    '';
  };
}
```

Verify the live compiled ruleset at any time with:

```bash
sudo nft list ruleset
```

## Container and VPN Interactions

Container runtimes and VPN meshes interact directly with kernel packet filtering and can silently bypass host rules if misconfigured:

### Podman and Rootless Containers

Podman uses `netavark` with `nftables` by default on NixOS. Allow container-to-host DNS or bridged traffic only on the Podman bridge interface rather than disabling the firewall:

```nix
{ ... }:
{
  virtualisation.podman.enable = true;
  networking.firewall.trustedInterfaces = [ "podman0" ];
}
```

### Docker Bypass Trap

By default, `dockerd` injects its own `DOCKER` chains into `netfilter` at a priority that bypasses `networking.firewall` input rules, exposing `-p 8080:8080` containers to the public internet even when `8080` is not in `allowedTCPPorts`. Always bind published ports explicitly to loopback or a VPN IP (`-p 127.0.0.1:8080:8080`), or disable Docker's automatic iptables manipulation when using a reverse proxy on the host:

```nix
{ ... }:
{
  virtualisation.docker = {
    enable = true;
    daemon.settings = {
      iptables = false;
      ip6tables = false;
    };
  };
}
```

> [!NOTE]
> Setting `iptables = false` in Docker disables automatic NAT masquerading for outbound container traffic. If containers still need internet egress, add an explicit `nftables` masquerade rule for the Docker subnet (`172.17.0.0/16`) or prefer Podman with `netavark`.

## Per-Service Egress Filtering via Systemd

Host firewalls primarily guard **ingress**. To contain lateral movement or SSRF if a web application is compromised, restrict **egress** per daemon using systemd's cgroup-level `IPAddressDeny` and `IPAddressAllow` filters:

```nix
{ ... }:
{
  systemd.services.myapp.serviceConfig = {
    # Block all network access except loopback and the internal PostgreSQL subnet
    IPAddressDeny = "any";
    IPAddressAllow = [
      "127.0.0.1/32"
      "::1/128"
      "10.40.0.0/24"
    ];
  };
}
```

Because systemd enforces `IPAddressAllow` via cgroup eBPF hooks attached to the unit, it cannot be bypassed by the application and requires zero global `nftables` rules.

## Safe Rollout and Failure Modes

Never apply an untested firewall change to a remote host with `nixos-rebuild switch`. Use `nixos-rebuild test` first (or `deploy-rs` with magic rollback enabled); if a rule locks out SSH, a host reboot or automated rollback restores the previous working ruleset.

| Failure Mode | Symptom | Root Cause & Fix |
| :--- | :--- | :--- |
| **Locked out of remote SSH** | `nixos-rebuild switch` hangs and new SSH connections time out | `services.openssh.openFirewall = false` without adding `22` to `allowedTCPPorts` or the active VPN interface; test with `nixos-rebuild test` first |
| **IPv6 connectivity breaks** | Host loses IPv6 default route or neighbor resolution after custom `nftables` rules | Custom `inet` filter dropped `icmpv6` (`nd-neighbor-solicit`, `nd-router-advert`); always allow essential ICMPv6 types in custom chains |
| **WireGuard/VPN packets silently dropped** | Handshake succeeds, but routed packets across `wg0` disappear | Strict `rp_filter = 1` drops asymmetric return paths; set `networking.firewall.checkReversePath = "loose";` |
| **Docker container port exposed to internet** | Port `8080` reachable externally despite `networking.firewall.enable = true` | Docker published `0.0.0.0:8080` via `DOCKER` NAT chain; bind to `127.0.0.1:8080:8080` or use `podman` behind `nginx`/`caddy` |
| **Port open in firewall, still unreachable** | `nft list ruleset` shows `accept`, but clients get `Connection refused` | Daemon is bound to `127.0.0.1` instead of `0.0.0.0` or the VPN IP; verify with `ss -tulpn` |
