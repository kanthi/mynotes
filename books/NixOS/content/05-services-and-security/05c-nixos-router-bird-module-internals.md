# NixOS Router: the typed BIRD module

Writing `services.bird.config` as a monolithic raw string works for a single BGP peer, but it breaks down in production multi-homed routers. Raw strings cannot compose across NixOS modules, cannot derive matching `nftables` rules from peer definitions, and risk leaking BGP MD5/TCP-AO secrets into the world-readable `/nix/store`. Wrapping `services.bird` in a typed NixOS module using `lib.types.submodule` turns routing policy into validated, composable data.

## Designing the typed option schema

A clean router module models the control plane as structured Nix attributes and compiles them into BIRD configuration, kernel sysctls, and firewall rules in a single pass. Every field gets a strict type so invalid ASNs, malformed CIDRs, or unsupported peer roles fail at Nix evaluation time rather than at `birdc configure`.

Create a module at `modules/router-bgp.nix`:

```nix
{ config, lib, pkgs, ... }:

let
  cfg = config.services.routerBgp;

  peerOpts = { name, ... }: {
    options = {
      description = lib.mkOption {
        type = lib.types.str;
        default = name;
        description = "Human-readable peer description.";
      };

      neighborIp = lib.mkOption {
        type = lib.types.str;
        example = "192.0.2.1";
        description = "Neighbor IPv4 or IPv6 address.";
      };

      remoteAsn = lib.mkOption {
        type = lib.types.ints.u32;
        example = 64496;
        description = "Remote 32-bit Autonomous System Number.";
      };

      family = lib.mkOption {
        type = lib.types.enum [ "ipv4" "ipv6" ];
        default = "ipv4";
        description = "Address family for this BGP session.";
      };

      role = lib.mkOption {
        type = lib.types.enum [ "transit" "ixp" "customer" "ibgp" ];
        description = "Routing policy role controlling import/export filters.";
      };

      bfd = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Enable Bidirectional Forwarding Detection for sub-second failover.";
      };

      maxPrefixes = lib.mkOption {
        type = lib.types.ints.positive;
        default = 1000;
        description = "Maximum accepted prefixes before triggering restart.";
      };

      passwordFile = lib.mkOption {
        type = lib.types.nullOr lib.types.path;
        default = null;
        description = "Path to a runtime secret file containing the BGP MD5 password.";
      };
    };
  };
in
{
  options.services.routerBgp = {
    enable = lib.mkEnableOption "typed BIRD BGP router";

    localAsn = lib.mkOption {
      type = lib.types.ints.u32;
      description = "Local 32-bit ASN.";
    };

    routerId = lib.mkOption {
      type = lib.types.str;
      example = "198.51.100.1";
      description = "32-bit BGP router ID (typically loopback IPv4).";
    };

    announcedPrefixesV4 = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      example = [ "198.51.100.0/24" ];
      description = "Owned IPv4 prefixes originated via static blackhole routes.";
    };

    rpkiServer = lib.mkOption {
      type = lib.types.nullOr (lib.types.submodule {
        options = {
          host = lib.mkOption {
            type = lib.types.str;
            default = "127.0.0.1";
          };
          port = lib.mkOption {
            type = lib.types.port;
            default = 3323;
          };
        };
      });
      default = null;
      description = "Optional local RTR server for RPKI Route Origin Validation.";
    };

    peers = lib.mkOption {
      type = lib.types.attrsOf (lib.types.submodule peerOpts);
      default = { };
      description = "Declarative map of BGP neighbors.";
    };
  };
```

## Compiling Nix options into BIRD config and nftables

With the schema defined, the `config` block of the module translates `cfg` into three coordinated outputs:
1. A base BIRD configuration file in `/nix/store` (without secrets).
2. Per-peer `nftables` ingress rules allowing TCP/179 only from declared `neighborIp` addresses.
3. A `systemd` `ExecStartPre` step that substitutes `passwordFile` placeholders into `/run/bird/bird.conf` with `0600` permissions.

```nix
  config = lib.mkIf cfg.enable (
    let
      renderPeer = name: p:
        let
          familyBlock = if p.family == "ipv4" then "ipv4" else "ipv6";
          importFilter =
            if p.role == "ibgp" then "accept;"
            else "if roa_check(${if p.family == "ipv4" then "r4" else "r6"}, net, bgp_path.last) = ROA_INVALID then reject; accept;";
          exportFilter =
            if p.role == "ibgp" then "accept;"
            else if p.role == "transit" || p.role == "ixp" then "if source = RTS_STATIC then accept; reject;"
            else "accept;";
          pwLine = lib.optionalString (p.passwordFile != null) ''password "@SECRET_${name}@";'';
        in
        ''
          protocol bgp ${name} {
            description "${p.description}";
            local as ${toString cfg.localAsn};
            neighbor ${p.neighborIp} as ${toString p.remoteAsn};
            ${lib.optionalString (p.role != "ibgp") "ttl security on;"}
            ${lib.optionalString p.bfd "bfd on;"}
            ${pwLine}
            graceful restart on;
            ${familyBlock} {
              import filter { ${importFilter} };
              import limit ${toString p.maxPrefixes} action restart;
              export filter { ${exportFilter} };
              next hop self;
            };
          }
        '';

      staticRoutesV4 = lib.concatMapStringsSep "\n" (pfx: "  route ${pfx} blackhole;") cfg.announcedPrefixesV4;

      rawBirdTemplate = pkgs.writeText "bird-template.conf" ''
        router id ${cfg.routerId};

        roa4 table r4;
        roa6 table r6;

        protocol device { scan time 10; }

        protocol kernel {
          ipv4 { import none; export all; };
          merge paths on;
          graceful restart;
        }

        protocol kernel {
          ipv6 { import none; export all; };
          merge paths on;
          graceful restart;
        }

        ${lib.optionalString (cfg.rpkiServer != null) ''
          protocol rpki {
            roa4 { table r4; };
            roa6 { table r6; };
            remote ${cfg.rpkiServer.host} port ${toString cfg.rpkiServer.port};
          }
        ''}

        ${lib.optionalString (cfg.announcedPrefixesV4 != [ ]) ''
          protocol static {
            ipv4;
          ${staticRoutesV4}
          }
        ''}

        protocol bfd {}

        ${lib.concatStringsSep "\n" (lib.mapAttrsToList renderPeer cfg.peers)}
      '';

      v4PeerIps = lib.mapAttrsToList (_: p: p.neighborIp)
        (lib.filterAttrs (_: p: p.family == "ipv4") cfg.peers);
      v6PeerIps = lib.mapAttrsToList (_: p: p.neighborIp)
        (lib.filterAttrs (_: p: p.family == "ipv6") cfg.peers);
    in
    {
      services.bird = {
        enable = true;
        # Point BIRD at the runtime-rendered config containing secrets
        config = lib.mkForce "";
      };

      # Override ExecStart/ExecStartPre to render secrets into /run/bird/bird.conf
      systemd.services.bird.serviceConfig =
        let
          substCmds = lib.concatStringsSep "\n" (lib.mapAttrsToList (name: p:
            lib.optionalString (p.passwordFile != null) ''
              pw_${name}=$(tr -d '\n' < ${lib.escapeShellArg (toString p.passwordFile)})
              sed -i "s|@SECRET_${name}@|$pw_${name}|g" /run/bird/bird.conf
            ''
          ) cfg.peers);
          renderScript = pkgs.writeShellScript "render-bird-conf" ''
            set -euo pipefail
            install -d -m 0750 -o bird -g bird /run/bird
            cp ${rawBirdTemplate} /run/bird/bird.conf
            chmod 0600 /run/bird/bird.conf
            chown bird:bird /run/bird/bird.conf
            ${substCmds}
            ${pkgs.bird2}/bin/bird -p -c /run/bird/bird.conf
          '';
        in
        {
          ExecStartPre = [ "+${renderScript}" ];
          ExecStart = lib.mkForce "${pkgs.bird2}/bin/bird -f -u bird -g bird -c /run/bird/bird.conf";
          ExecReload = lib.mkForce "+${renderScript} && ${pkgs.bird2}/bin/birdc -s /run/bird/bird.ctl configure";
        };

      networking.nftables.tables.bgp-peers = {
        family = "inet";
        content = ''
          chain input {
            type filter hook input priority filter - 5; policy accept;
            ${lib.optionalString (v4PeerIps != [ ]) "ip saddr { ${lib.concatStringsSep ", " v4PeerIps} } tcp dport 179 accept"}
            ${lib.optionalString (v6PeerIps != [ ]) "ip6 saddr { ${lib.concatStringsSep ", " v6PeerIps} } tcp dport 179 accept"}
          }
        '';
      };
    }
  );
}
```

> [!IMPORTANT]
> Never place BGP MD5 or TCP-AO passwords inside `services.bird.config` directly. Everything evaluated into `pkgs.writeText` or `/etc/bird/bird.conf` via Nix is copied into `/nix/store` with world-readable `0444` permissions. Using `ExecStartPre` with `+` (root privileges) to read `sops-nix` or `agenix` files from `/run/secrets/` into a `0600` runtime file keeps credentials out of the Nix store.

## Build-time validation and NixOS VM tests

A typed module enables two layers of automated verification before touching a live router:

1. **Syntax check in `flake.checks`**: Verify the generated template (with dummy placeholders) passes `bird -p` during `nix flake check`.
2. **Multi-VM BGP peering test**: Boot two NixOS VMs connected over a virtual Ethernet segment using `pkgs.testers.runNixOSTest` and assert that BGP reaches `Established` and routes propagate between kernel FIBs.

```nix
{ pkgs }:
pkgs.testers.runNixOSTest {
  name = "router-bgp-peering";
  nodes = {
    router1 = { ... }: {
      imports = [ ./modules/router-bgp.nix ];
      virtualisation.vlans = [ 1 ];
      networking.interfaces.eth1.ipv4.addresses = [{ address = "192.0.2.1"; prefixLength = 30; }];
      services.routerBgp = {
        enable = true;
        localAsn = 65001;
        routerId = "198.51.100.1";
        announcedPrefixesV4 = [ "198.51.100.0/24" ];
        peers.r2 = {
          neighborIp = "192.0.2.2";
          remoteAsn = 65002;
          role = "customer";
        };
      };
    };

    router2 = { ... }: {
      imports = [ ./modules/router-bgp.nix ];
      virtualisation.vlans = [ 1 ];
      networking.interfaces.eth1.ipv4.addresses = [{ address = "192.0.2.2"; prefixLength = 30; }];
      services.routerBgp = {
        enable = true;
        localAsn = 65002;
        routerId = "203.0.113.1";
        peers.r1 = {
          neighborIp = "192.0.2.1";
          remoteAsn = 65001;
          role = "transit";
        };
      };
    };
  };

  testScript = ''
    start_all()
    router1.wait_for_unit("bird.service")
    router2.wait_for_unit("bird.service")
    router2.wait_until_succeeds("birdc show protocols r1 | grep -q Established")
    router2.wait_until_succeeds("ip route show 198.51.100.0/24 | grep -q 'via 192.0.2.1'")
  '';
}
```

## Failure-mode analysis

1. **Infinite recursion on module evaluation**: Referencing `config.networking.nftables` conditionally inside a module that also sets `services.bird` can trigger infinite recursion if you inspect `config.networking.firewall` inside `mkIf`. Keep the `mkIf cfg.enable` condition strictly dependent on `cfg` options, never on output options it produces.
2. **Unescaped sed delimiters in secret substitution**: If a generated BGP password contains `|` or `&`, `sed -i "s|...|...|g"` will fail or corrupt the password. Restrict BGP passwords to alphanumeric characters or perform substitution with `python3` / `jq` string replacement instead of `sed`.
3. **Reload vs. restart mismatch**: When `services.bird.config` is set to `lib.mkForce ""` so a custom `ExecStart` can use `/run/bird/bird.conf`, `nixos-rebuild switch` only triggers `bird.service` reload if the unit file itself changed. Include the hash of `rawBirdTemplate` in the `ExecStartPre` script (which already happens because `${rawBirdTemplate}` embeds the store path!) so systemd detects unit changes on every routing policy edit.

For the underlying BGP, BFD, and RPKI protocol mechanics, see [Internet-scale routing with BIRD and BGP](05b-internet-routing-bird-bgp.md). For general module authoring patterns, see [custom modules](../03-nixos-host/09-custom-modules.md), and for secret provisioning, see [sops-nix](02-sops-nix.md) and [flake checks](../04-home-and-flake-layout/08-flake-checks.md).

## Home router design with NixOS

A NixOS router can combine WAN connectivity, VLAN interfaces, DHCP/DNS, Wi-Fi access points, and firewall policy in one versioned configuration. Start by documenting the ISP requirements (for example PPPoE, tagged WAN VLAN, and MTU), mapping physical NICs, and separating trusted, guest, and infrastructure networks. Configure the firewall before exposing routing, and preserve console or out-of-band access when applying changes that can interrupt SSH. Keep wireless hardware support and access-point management in view: routing configuration alone does not turn a host into a complete Wi-Fi router. A detailed build diary is available at [DIY home router with NixOS](https://www.jjpdev.com/posts/home-router-nixos/) and [NixOS as a home router](https://francis.begyn.be/blog/nixos-home-router).

Additional references: [chayleaf/nixos-router module framework](https://github.com/chayleaf/nixos-router).
