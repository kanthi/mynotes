---
title: Networking and firewall
---

# Networking and firewall

NixOS configures networking through two primary backends: **`systemd-networkd`** (declarative, lightweight, ideal for servers, routers, bridges, VLANs, and WireGuard) and **`NetworkManager`** (dynamic, desktop-oriented, Wi-Fi roaming, VPN GUI integration). Running both simultaneously on the same interfaces causes race conditions over DHCP leases, DNS `/etc/resolv.conf`, and default routes.

## Choosing a network stack

| Requirement | Recommended Stack | Rationale |
| :--- | :--- | :--- |
| Server, VM, container host, router | `systemd-networkd` | Purely declarative `.network`/`.netdev` units; zero D-Bus/GUI overhead |
| Laptop with Wi-Fi / roaming VPNs | `NetworkManager` | Roaming, captive portals, GUI applets, dynamic profiles |
| Bonded NICs, VLANs, VRF, BGP | `systemd-networkd` | Native kernel netlink support without imperative scripts |

### Server configuration with `systemd-networkd`

Disable scripted networking (`networking.useDHCP = false`) and let `systemd-networkd` own all interfaces cleanly:

```nix
{
  networking = {
    hostName = "edge-01";
    useDHCP = false;
    useNetworkd = true;
    # Disable legacy resolvconf script interference when using systemd-resolved
    resolvconf.enable = false;
  };

  systemd.network.enable = true;

  systemd.network.networks."10-uplink" = {
    matchConfig.Name = "enp1s0";
    address = [
      "192.0.2.10/24"
      "2001:db8:10::10/64"
    ];
    routes = [
      { Gateway = "192.0.2.1"; }
      { Gateway = "2001:db8:10::1"; }
    ];
    networkConfig = {
      IPv6AcceptRA = false;
      DNSSEC = "allow-downgrade";
    };
  };

  services.resolved = {
    enable = true;
    dnssec = "allow-downgrade";
    fallbackDns = [ "1.1.1.1" "9.9.9.9" ];
  };
}
```

> [!IMPORTANT]
> In `systemd.network.networks`, files are matched lexicographically (`10-uplink` before `99-default`). Use `matchConfig.MACAddress` or `matchConfig.Path` instead of interface names (`eth0`, `enp1s0`) on bare-metal hosts where PCI slot renumbering across kernel upgrades can rename NICs.

### Laptop/workstation configuration with `NetworkManager`

```nix
{
  networking = {
    hostName = "workstation-01";
    networkmanager.enable = true;
    # Ensure systemd-networkd does not compete with NetworkManager
    useNetworkd = false;
  };

  # Allow wheel users to manage Wi-Fi and VPNs without root prompts
  users.users.ops.extraGroups = [ "networkmanager" ];
}
```

## DNS resolution: `systemd-resolved` vs static

With `services.resolved.enable = true`, NixOS symlinks `/etc/resolv.conf` to `/run/systemd/resolve/stub-resolv.conf` (`127.0.0.53`), allowing split-DNS per interface (critical for WireGuard/Tailscale). Without `resolved`, set `networking.nameservers = [ "1.1.1.1" "9.9.9.9" ];` explicitly so static hosts do not end up with an empty `/etc/resolv.conf`.

## The `nftables`-backed NixOS firewall

Since NixOS 23.11+, `networking.nftables.enable = true` replaces legacy `iptables` with a native `nftables` ruleset while preserving the high-level `networking.firewall` options (`allowedTCPPorts`, `allowedUDPPorts`, `interfaces`):

```nix
{
  networking.nftables.enable = true;

  networking.firewall = {
    enable = true;
    # Default-deny inbound; allow established/related and loopback
    allowPing = true;
    logRefusedConnections = false;

    allowedTCPPorts = [ 80 443 ];
    allowedUDPPorts = [ 51820 ]; # WireGuard

    # Restrict administrative or metrics ports to a private/VPN interface
    interfaces."wg0".allowedTCPPorts = [ 22 9100 ];
  };
}
```

NixOS modules can also open ports automatically when `openFirewall = true` is set on a service (for example `services.openssh.openFirewall = true;` or `services.caddy.openFirewall = true;`). Audit the effective ruleset live with:

```bash
sudo nft list ruleset
```

### Custom `nftables` tables alongside `networking.firewall`

When you need rate limiting, source-IP allowlists, or NAT/forwarding rules beyond `allowedTCPPorts`, add a dedicated table via `networking.nftables.tables` rather than writing raw `iptables` commands in `extraCommands`:

```nix
{
  networking.nftables.tables."rate-limit" = {
    family = "inet";
    content = ''
      chain input {
        type filter hook input priority filter - 10; policy accept;
        tcp dport 22 ct state new limit rate 10/minute accept
        tcp dport 22 ct state new drop
      }
    '';
  };
}
```

For deeper multi-zone firewalling, NAT, and router topologies, see [firewall discipline](../05-services-and-security/05-firewall-discipline.md).

## `wait-online` traps and boot timeouts

`systemd-networkd-wait-online.service` blocks `network-online.target` (and therefore many services) until **every** managed interface reaches `configured` state. On hosts with multiple NICs where one cable is unplugged, or on laptops, this stalls boot for 120 seconds:

```nix
{
  # Succeed as soon as any single interface is online, or ignore unused NICs
  systemd.network.wait-online.anyInterface = true;
  systemd.network.wait-online.timeout = 15;
}
```

Alternatively, for an unused physical port, set `networkConfig.RequiredForOnline = false;` in its `systemd.network.networks` entry.

## Failure modes and diagnostics

- **120-second boot hang on `systemd-networkd-wait-online`**: An unplugged secondary NIC is marked `RequiredForOnline=yes` by default. Inspect with `networkctl list` and set `anyInterface = true` or `RequiredForOnline = false`.
- **Two network managers fighting over `/etc/resolv.conf` or routes**: `networking.networkmanager.enable = true` combined with `systemd.network.enable = true` without excluding interfaces. Choose one backend per host.
- **Port open in service config but unreachable**: Check `sudo nft list ruleset` and `ss -tulpn`. Either the service is bound to `127.0.0.1` instead of `0.0.0.0`/`[::]`, or `networking.firewall` is blocking the port on the ingress interface.
- **Loss of SSH after applying firewall or networkd changes**: Use `nixos-rebuild test` with a scheduled rollback timer (`systemd-run --on-active=3m ...`) before `nixos-rebuild switch` on remote hosts.
