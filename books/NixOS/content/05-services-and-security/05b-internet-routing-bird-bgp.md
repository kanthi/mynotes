---
title: Internet-scale routing with BIRD and BGP
---

# Internet-scale routing with BIRD and BGP

Linux routers running BIRD (BIRD Internet Routing Daemon) separate control-plane route computation from data-plane packet forwarding. BIRD maintains its own Routing Information Bases (RIBs), speaks BGP, OSPF, and BFD with network peers, evaluates import and export filters, and programs the winning best paths into the Linux kernel's Forwarding Information Base (FIB) over Netlink. On NixOS, this entire routing stack—kernel sysctls, interface addressing, nftables policy, RPKI validation, and BIRD configuration—is declared in a single reproducible closure.

## Control plane vs. data plane on Linux

Understanding the boundary between BIRD and the Linux kernel prevents the most common routing misconfigurations:

- **Control plane (BIRD)**: Runs in user space (`bird` daemon). Speaks TCP/179 for BGP, UDP/3784–3785 for BFD, and TCP/323 (or 8282) for RPKI-to-Router (RTR). BIRD stores candidate routes in protocol-specific or master tables (`master4`, `master6`), runs `import` and `export` filters, and selects best paths using BGP path selection attributes (Local Preference, AS-Path length, Origin, MED, IGP cost, Router ID).
- **Data plane (Linux kernel)**: Forwards packets in kernel space (or offloaded via XDP/switchdev) using the FIB (`ip route` / `ip -6 route`). BIRD only touches the FIB through `protocol kernel`, which synchronizes selected routes between BIRD's master tables and the kernel routing table.

> [!NOTE]
> Nixpkgs provides both `services.bird` (BIRD 2.x, single-threaded event loop) and `services.bird3` (BIRD 3.x, multi-threaded routing tables introduced for high-core-count full-table routers). The configuration syntax for BGP, filters, and kernel protocols is largely compatible, though BIRD 3 introduces per-table thread groups for full-table convergence under churn.

## Kernel sysctls and firewall prerequisites

A Linux host cannot act as an internet BGP router with default workstation sysctls or default NixOS firewall rules. Asymmetric routing is normal on the internet: outbound packets may leave via Transit A while return packets arrive via Transit B.

```nix
{ ... }:
{
  boot.kernel.sysctl = {
    # Enable forwarding for both address families
    "net.ipv4.conf.all.forwarding" = 1;
    "net.ipv6.conf.all.forwarding" = 1;

    # Disable strict Reverse Path Filtering; asymmetric BGP paths will otherwise be dropped
    "net.ipv4.conf.all.rp_filter" = 0;
    "net.ipv4.conf.default.rp_filter" = 0;

    # Hash ECMP multipath routes on L4 5-tuple (src/dst IP + src/dst port + proto)
    # rather than L3-only, preventing flow polarization
    "net.ipv4.fib_multipath_hash_policy" = 1;
    "net.ipv6.fib_multipath_hash_policy" = 1;

    # Prevent ICMP redirects from polluting routing state
    "net.ipv4.conf.all.accept_redirects" = 0;
    "net.ipv4.conf.all.send_redirects" = 0;
    "net.ipv6.conf.all.accept_redirects" = 0;

    # Increase socket buffer limits for full-table BGP bursts and Netlink dumps
    "net.core.rmem_max" = 16777216;
    "net.core.wmem_max" = 16777216;
  };

  networking.nftables.enable = true;
  networking.firewall = {
    enable = true;
    # Disable NixOS's automatic rpfilter check in nftables for transit interfaces
    checkReversePath = false;
  };
}
```

> [!WARNING]
> Setting `net.ipv4.conf.all.rp_filter = 0` in sysctl is not enough if `networking.firewall.checkReversePath` remains `true` (its default in NixOS). When `nftables` is enabled, NixOS emits a `fib saddr . iif oif` check in the prerouting/input chains that drops asymmetric packets just like kernel `rp_filter = 1`. Set `checkReversePath = false` (or `"loose"` if you only want to verify a route exists in any table).

For router IDs and anycast VIPs that must stay reachable regardless of which physical NIC flaps, bind a persistent dummy interface via `systemd.network`:

```nix
{ ... }:
{
  systemd.network.enable = true;
  systemd.network.netdevs."10-dummy0" = {
    netdevConfig = {
      Kind = "dummy";
      Name = "dummy0";
    };
  };
  systemd.network.networks."10-dummy0" = {
    matchConfig.Name = "dummy0";
    address = [
      "198.51.100.1/32"
      "2001:db8:ffff::1/128"
    ];
    networkConfig.KeepConfiguration = "static";
  };
}
```

## Declarative BIRD configuration with RPKI and filtering

A production BGP configuration must never accept or announce unfiltered prefixes. Every eBGP session needs four guardrails: bogon/martian filtering, prefix-length bounds, RPKI Route Origin Validation (ROV), and explicit `max prefix` limits.

Run a local RPKI-to-Router (RTR) cache such as `stayrtr` or `routinator` on loopback (`127.0.0.1:3323`), then point BIRD's `protocol rpki` at it:

```nix
{ pkgs, ... }:
{
  services.bird = {
    enable = true;
    checkConfig = true;
    config = ''
      router id 198.51.100.1;

      roa4 table r4;
      roa6 table r6;

      protocol device {
        scan time 10;
      }

      protocol direct {
        ipv4;
        ipv6;
        interface "dummy0";
      }

      protocol kernel {
        ipv4 {
          import none;
          export filter {
            if source = RTS_STATIC then reject;
            krt_prefsrc = 198.51.100.1;
            accept;
          };
        };
        merge paths on;
        graceful restart;
      }

      protocol kernel {
        ipv6 {
          import none;
          export filter {
            if source = RTS_STATIC then reject;
            krt_prefsrc = 2001:db8:ffff::1;
            accept;
          };
        };
        merge paths on;
        graceful restart;
      }

      protocol rpki rpki_local {
        roa4 { table r4; };
        roa6 { table r6; };
        remote 127.0.0.1 port 3323;
        retry keep 90;
        refresh keep 900;
        expire keep 172800;
      }

      function is_bogon_v4() -> bool {
        return net ~ [
          0.0.0.0/8+,
          10.0.0.0/8+,
          100.64.0.0/10+,
          127.0.0.0/8+,
          169.254.0.0/16+,
          172.16.0.0/12+,
          192.0.2.0/24+,
          192.168.0.0/16+,
          198.18.0.0/15+,
          198.51.100.0/24+,
          203.0.113.0/24+,
          224.0.0.0/4+,
          240.0.0.0/4+
        ];
      }

      function is_bogon_v6() -> bool {
        return net ~ [
          ::/8+,
          100::/64+,
          2001:2::/48+,
          2001:db8::/32+,
          fc00::/7+,
          fe80::/10+,
          ff00::/8+
        ];
      }

      filter transit_import_v4 {
        if is_bogon_v4() then reject;
        if net.len < 8 || net.len > 24 then reject;
        if bgp_path.len > 64 then reject;
        if roa_check(r4, net, bgp_path.last) = ROA_INVALID then {
          print "Rejecting RPKI invalid IPv4 prefix ", net, " from AS", bgp_path.last;
          reject;
        }
        accept;
      }

      filter transit_export_v4 {
        # Announce only our own aggregate; never re-advertise transit routes
        if net ~ [ 198.51.100.0/24 ] && source = RTS_STATIC then accept;
        reject;
      }

      protocol static static_v4 {
        ipv4;
        route 198.51.100.0/24 blackhole;
      }

      protocol bfd {
        interface "eth0" {
          min rx interval 100 ms;
          min tx interval 100 ms;
          multiplier 3;
        };
      }

      template bgp transit_v4 {
        local as 65001;
        graceful restart on;
        bfd on;
        ttl security on;
        ipv4 {
          import filter transit_import_v4;
          import limit 1200000 action restart;
          export filter transit_export_v4;
          next hop self;
        };
      }

      protocol bgp upstream_a from transit_v4 {
        description "Transit Provider A";
        neighbor 192.0.2.1 as 64496;
      }
    '';
  };
}
```

### Security and session hardening

- **`ttl security on` (GTSM, RFC 5082)**: Sets the outgoing IP TTL to 255 and drops incoming BGP packets with TTL below `255 - hops` (254 for directly connected eBGP peers). Off-path spoofed packets cannot arrive with TTL 255.
- **BFD (`protocol bfd`)**: BGP's default hold timer is 90–180 seconds. BFD detects link-layer or L2-switch blackholes in 300 ms (`100 ms * 3`) and tears down the BGP session immediately instead of waiting for hold-timer expiry.
- **Explicit export filters**: Without `transit_export_v4` checking `source = RTS_STATIC` (or an explicit prefix set), a router with two transit peers becomes an unintended transit AS, leaking full tables between providers.

## Operational verification

Use `birdc` to inspect the control plane and `ip` to verify what reached the Linux kernel FIB:

```bash
# Check protocol session states, uptime, and prefix counts
sudo birdc show protocols all upstream_a

# Inspect all candidate paths and BGP attributes for a destination
sudo birdc show route for 1.1.1.0/24 all

# Verify RPKI ROA table population
sudo birdc show route table r4 count

# Confirm routes programmed into the kernel FIB by BIRD
ip route show proto bird | head -n 20
ip -6 route show proto bird | head -n 20

# Verify TCP/179 socket state and TTL security options
ss -tnp sport = :179 or dport = :179
```

During a `nixos-rebuild switch`, NixOS reloads BIRD with `birdc configure` when the configuration changes rather than restarting the unit, preserving active BGP sessions when `graceful restart` is enabled.

## Failure-mode analysis

1. **Silent packet drops on asymmetric paths**: Leaving `networking.firewall.checkReversePath = true` or `rp_filter = 1` causes the kernel to drop valid return packets arriving on an interface different from the outbound default route. Symptoms include TCP SYN-ACKs visible in `tcpdump` on the ingress NIC that never reach local sockets or forwarded interfaces.
2. **Route leaks from missing export guards**: Writing `export all;` on an eBGP neighbor re-advertises routes learned from Transit A to Transit B. Always invert the default to `reject` and explicitly match owned prefixes or customer-cone communities.
3. **Session flaps on `import limit` exhaustion**: If an upstream leaks more prefixes than `import limit` (for example, a full table exceeding a 1,000,000 limit), `action restart` tears down the session repeatedly. Monitor `birdc show protocols` for `Import limit exceeded` and size limits with headroom above current global table size (~980k IPv4, ~220k IPv6).
4. **RPKI RTR cache outage**: If the local RTR daemon stops, BIRD retains cached ROAs until `expire keep` (48 hours above), after which `r4`/`r6` empty out and `roa_check` returns `ROA_UNKNOWN` (not `ROA_INVALID`), failing open rather than blackholing the internet.

For generating this BIRD configuration safely from typed Nix options without raw string duplication, see [NixOS Router: the typed BIRD module](05c-nixos-router-bird-module-internals.md). For host firewall construction, see [firewall discipline](05-firewall-discipline.md), and for systemd unit lifecycle behavior during rebuilds, see [systemd via Nix](../03-nixos-host/07-systemd-via-nix.md).
