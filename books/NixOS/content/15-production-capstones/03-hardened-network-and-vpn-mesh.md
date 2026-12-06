---
title: Hardened Networking and WireGuard Mesh
---

# Hardened Networking and WireGuard Mesh

Production NixOS fleets should never expose internal RPCs, database ports, Prometheus exporters, or SSH administrative endpoints on public or shared-datacenter interfaces. Declarative `systemd-networkd` paired with `nftables` default-drop rules and an encrypted WireGuard mesh establishes a zero-trust transport layer where every inter-node packet is cryptographically authenticated.

## `systemd-networkd` and Deterministic Interface Naming

Disable `networking.networkmanager` on servers and use `systemd-networkd` for deterministic, event-driven interface bring-up. Match physical interfaces by MAC address or PCI path via `systemd.network.links` so kernel interface renames never break firewall or routing rules across hardware revisions.

```nix
# modules/network/base-networkd.nix
{ ... }:
{
  networking = {
    useNetworkd = true;
    useDHCP = false;
    firewall.enable = false; # Replaced by declarative nftables below
  };

  systemd.network.enable = true;

  systemd.network.networks."10-wan" = {
    matchConfig.Name = "enp1s0";
    networkConfig = {
      DHCP = "ipv4";
      IPv6AcceptRA = true;
      DNSSEC = "allow-downgrade";
    };
    dhcpV4Config.UseDNS = false;
    linkConfig.RequiredForOnline = "routable";
  };

  services.resolved = {
    enable = true;
    dnssec = "allow-downgrade";
    fallbackDns = [ "9.9.9.9#dns.quad9.net" "1.1.1.1#cloudflare-dns.com" ];
  };
}
```

## Encrypted WireGuard Mesh via `systemd-networkd`

Configuring WireGuard directly inside `systemd.network.netdevs` and `systemd.network.networks` keeps interface lifecycle synchronized with `systemd-networkd-wait-online.service` and avoids race conditions with services binding to mesh IPs.

Store the node's WireGuard private key outside `/nix/store` using `sops-nix` and grant `systemd-network` read access (`0440`, group `systemd-network`).

```nix
# modules/network/wireguard-mesh.nix
{ config, ... }:
{
  sops.secrets."wireguard-privkey" = {
    owner = "systemd-network";
    group = "systemd-network";
    mode = "0440";
  };

  systemd.network.netdevs."20-wg0" = {
    netdevConfig = {
      Kind = "wireguard";
      Name = "wg0";
      MTUBytes = "1420";
    };
    wireguardConfig = {
      PrivateKeyFile = config.sops.secrets."wireguard-privkey".path;
      ListenPort = 51820;
    };
    wireguardPeers = [
      {
        # obs-01
        PublicKey = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
        AllowedIPs = [ "10.100.0.10/32" ];
        Endpoint = "obs-01.example.net:51820";
        PersistentKeepalive = 25;
      }
      {
        # db-01
        PublicKey = "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";
        AllowedIPs = [ "10.100.0.20/32" ];
        Endpoint = "db-01.example.net:51820";
        PersistentKeepalive = 25;
      }
    ];
  };

  systemd.network.networks."20-wg0" = {
    matchConfig.Name = "wg0";
    address = [ "10.100.0.11/24" ];
    networkConfig.IPMasquerade = "no";
    linkConfig.RequiredForOnline = "no";
  };
}
```

> [!TIP]
> Set `MTUBytes = "1420"` (or `1380` if traversing PPPoE/encapsulated cloud VPCs) on `wg0`. Oversized WireGuard packets trigger silent PMTUD blackholes when ICMP `Fragmentation Needed` is dropped by upstream firewalls.

## Default-Drop `nftables` Firewall with Per-Interface Policy

NixOS's legacy `networking.firewall` uses `iptables-nft` translation rules that can be awkward to scope strictly per interface and protocol family. Native `networking.nftables` evaluates a single atomic ruleset on activation, eliminating transient open windows during reloads.

```nix
# modules/network/nftables-strict.nix
{ ... }:
{
  networking.nftables = {
    enable = true;
    ruleset = ''
      table inet filter {
        chain input {
          type filter hook input priority filter; policy drop;

          # Allow loopback and established/related flows
          iifname "lo" accept
          ct state established,related accept
          ct state invalid drop

          # Essential ICMPv4 / ICMPv6 (PMTUD and Neighbor Discovery)
          ip protocol icmp icmp type { echo-request, destination-unreachable, time-exceeded } limit rate 10/second accept
          ip6 nexthdr ipv6-icmp icmpv6 type { echo-request, destination-unreachable, packet-too-big, time-exceeded, nd-router-advert, nd-neighbor-solicit, nd-neighbor-advert } accept

          # Public WAN: allow only WireGuard UDP and HTTPS (if edge node)
          iifname "enp1s0" udp dport 51820 accept

          # WireGuard mesh: allow SSH, Prometheus scraping, and internal RPCs
          iifname "wg0" tcp dport { 22, 9100, 9187 } accept

          # Log and drop everything else
          limit rate 5/minute log prefix "nft-drop-in: "
          counter drop
        }

        chain forward {
          type filter hook forward priority filter; policy drop;
        }

        chain output {
          type filter hook output priority filter; policy accept;
        }
      }
    '';
  };
}
```

> [!IMPORTANT]
> Never block ICMPv6 Neighbor Discovery (`nd-neighbor-solicit`, `nd-neighbor-advert`) or `packet-too-big` on `input`. Dropping them breaks IPv6 connectivity and Path MTU Discovery across the entire host.

## SSH Hardening and Bastion-Only Access

Bind `sshd` strictly to the WireGuard mesh IP (never `0.0.0.0`) or enforce FIDO2/SSH-CA authentication on bastions:

```nix
# modules/base/ssh-ca.nix
{ ... }:
{
  services.openssh = {
    enable = true;
    listenAddresses = [
      { addr = "10.100.0.11"; port = 22; }
    ];
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "prohibit-password";
      AuthenticationMethods = "publickey";
      AllowUsers = [ "ops" "deploy" ];
      X11Forwarding = false;
    };
  };
}
```

### Validating the Mesh and Firewall Ruleset

Verify WireGuard handshakes, effective `nftables` counters, and socket bindings after activation:

```bash
# Check WireGuard peer handshake timestamps and transfer counters
sudo wg show wg0

# Verify nftables ruleset is loaded with zero legacy iptables conflicts
sudo nft list ruleset

# Confirm sshd is bound only to the WireGuard IP
ss -tlnp | grep :22
```

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| `sshd` fails to start on boot | `Cannot assign requested address` in `journalctl -u sshd` | `sshd` started before `wg0` received `10.100.0.11` | Add `after = [ "sys-subsystem-net-devices-wg0.device" ]` or set `net.ipv4.ip_nonlocal_bind = 1` via sysctl |
| WireGuard handshake succeeds but large payloads stall | `ping` works, `ssh` or `psql` hangs after initial banner | Path MTU blackhole over encapsulated WAN | Lower `MTUBytes` on `wg0` to `1360` and test with `ping -M do -s 1300 10.100.0.20` |
| `systemd-networkd` cannot read WireGuard key | `wg0: Could not load private key: Permission denied` | `sops.secrets."wireguard-privkey"` owned by `root:root` `0400` | Set `owner = "systemd-network"; group = "systemd-network"; mode = "0440";` |
| `nftables` blocks WireGuard peer behind dynamic NAT | Handshake drops after NAT mapping expires | Missing `PersistentKeepalive` or `ct state invalid` dropping asymmetric return | Set `PersistentKeepalive = 25` on peers behind NAT and verify `udp dport 51820 accept` on WAN |
