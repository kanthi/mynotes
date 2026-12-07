---
title: Single-File Multi-Tenant NixOS with Terranix and OpenTofu
---

# Single-File Multi-Tenant NixOS with Terranix and OpenTofu

Provisioning isolated customer or regional environments ("sites") across Google Cloud Platform (GCP) quickly drifts when cloud networking lives in hand-edited HCL directories, DNS zones live in web consoles, and monitoring dashboards are clicked together manually. Combining **Terranix**, **OpenTofu**, and **NixOS** turns every tenant environment into a **single declarative Nix file** that simultaneously drives GCP infrastructure, a WireGuard mesh, DNSSEC-signed BIND zones, and a complete VictoriaMetrics + VictoriaLogs + Grafana observability plane strictly as code.

```text
sites/acme-eu.nix (single source of truth)
   │
   ├──▶ terranix ──▶ config.tf.json ──▶ OpenTofu (GCP VPC, firewall, VMs, GCS state)
   │
   └──▶ nixosConfigurations.acme-eu-{obs,edge-01}
           ├── WireGuard mesh (systemd-networkd, MTU 1380)
           ├── Authoritative BIND DNSSEC (internal site zone)
           └── VictoriaMetrics + VictoriaLogs + Vector + Grafana (all as code)
```

## Single-File Site Schema and Module Evaluation

Separate **site data** (one compact `.nix` file per tenant) from **site templates** (reusable Terranix and NixOS modules). Defining a typed module schema via `lib.evalModules` validates CIDR ranges, WireGuard keys, and host roles before OpenTofu ever talks to GCP.

```text
multi-tenant-deployer/
├── flake.nix
├── flake.lock
├── lib/
│   └── site-schema.nix        # Typed NixOS-style options for a tenant site
├── sites/
│   ├── acme-eu.nix            # Single-file definition for tenant "acme-eu"
│   └── globex-us.nix          # Single-file definition for tenant "globex-us"
├── infra/
│   └── gcp-site.nix           # Terranix module consuming config.site
└── nixos/
    ├── base-gcp.nix           # google-compute-image.nix + google-guest-agent
    ├── wireguard-dnssec.nix   # WireGuard mesh + authoritative BIND DNSSEC
    └── observability.nix      # VictoriaMetrics + VictoriaLogs + Vector + Grafana
```

### Defining a Tenant in One File

Each file under `sites/` declares only tenant-specific parameters—GCP region, VPC CIDR, mesh subnet, node inventory, and retention budgets—without repeating Terraform boilerplate or service wiring:

```nix
# sites/acme-eu.nix
{ ... }:
{
  site = {
    name = "acme-eu";
    domain = "acme-eu.mesh.internal";
    gcp = {
      projectEnvVar = "TF_VAR_acme_eu_project";
      region = "europe-west3";
      zone = "europe-west3-a";
      vpcCidr = "10.42.0.0/20";
      nixosImage = "projects/platform-images/global/images/nixos-25-11-x86-64";
    };
    observability = {
      metricsRetention = "30d";
      logsRetention = "14d";
    };
    nodes = {
      obs-01 = {
        role = "observability";
        machineType = "e2-standard-2";
        meshIp = "10.88.1.10";
        wgPubKey = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
        publicSshCidrs = [ "203.0.113.10/32" ];
      };
      edge-01 = {
        role = "workload";
        machineType = "e2-medium";
        meshIp = "10.88.1.11";
        wgPubKey = "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";
        publicSshCidrs = [ ];
      };
    };
  };
}
```

> [!IMPORTANT]
> Never store GCP service-account JSON keys, WireGuard private keys, or Grafana admin passwords inside `sites/*.nix`. Everything in `sites/` enters `/nix/store` via both `terranix` (`config.tf.json`) and NixOS evaluation; store private keys in `sops-nix` and pass cloud credentials via OIDC Workload Identity Federation or environment variables.

## Compiling GCP Infrastructure with Terranix and OpenTofu

A shared Terranix module (`infra/gcp-site.nix`) reads the evaluated `site` attribute set and emits `config.tf.json` with isolated state prefixes, VPC networking, WireGuard firewall rules, and Compute Engine VMs running the pinned NixOS base image described in [Cloud Provider Configuration](04-cloud-provider-config.md).

```nix
# infra/gcp-site.nix
{ site }:
{ lib, ... }:
let
  inherit (site) gcp nodes;
in
{
  terraform = {
    required_version = ">= 1.8.0";
    required_providers.google = {
      source = "hashicorp/google";
      version = "~> 6.0";
    };
    backend.gcs = {
      bucket = "fleet-opentofu-state";
      prefix = "sites/${site.name}";
    };
  };

  variable.gcp_project = {
    type = "string";
    description = "GCP project ID supplied via TF_VAR_gcp_project";
  };

  provider.google = {
    project = "\${var.gcp_project}";
    region = gcp.region;
    zone = gcp.zone;
  };

  resource.google_compute_network.site_vpc = {
    name = "${site.name}-vpc";
    auto_create_subnetworks = false;
  };

  resource.google_compute_subnetwork.site_subnet = {
    name = "${site.name}-subnet";
    ip_cidr_range = gcp.vpcCidr;
    region = gcp.region;
    network = "\${google_compute_network.site_vpc.id}";
  };

  # Allow WireGuard UDP 51820 between tenant nodes and ICMP/SSH from management IPs
  resource.google_compute_firewall.wireguard = {
    name = "${site.name}-allow-wg";
    network = "\${google_compute_network.site_vpc.name}";
    allow = [
      {
        protocol = "udp";
        ports = [ "51820" ];
      }
    ];
    source_ranges = [ "0.0.0.0/0" ];
    target_tags = [ "${site.name}-mesh" ];
  };

  resource.google_compute_instance = lib.mapAttrs (nodeName: node: {
    name = "${site.name}-${nodeName}";
    machine_type = node.machineType;
    zone = gcp.zone;
    tags = [ "${site.name}-mesh" ];
    allow_stopping_for_update = true;

    boot_disk.initialize_params = {
      image = gcp.nixosImage;
      size = if node.role == "observability" then 100 else 40;
      type = "pd-balanced";
    };

    network_interface = [
      {
        subnetwork = "\${google_compute_subnetwork.site_subnet.id}";
        access_config = [ { } ];
      }
    ];

    metadata = {
      enable-oslogin = "TRUE";
      site-name = site.name;
      node-role = node.role;
    };
  }) nodes;

  output.node_public_ips.value = lib.mapAttrs (
    nodeName: _: "\${google_compute_instance.${nodeName}.network_interface[0].access_config[0].nat_ip}"
  ) nodes;
}
```

Notice two critical details in `infra/gcp-site.nix`:

- **Escaped Terraform interpolations (`\${...}`)**: Nix evaluates `${site.name}` at evaluation time, whereas `\${google_compute_network.site_vpc.id}` passes through verbatim into `config.tf.json` for OpenTofu to resolve at apply time.
- **Per-site GCS state prefix**: `backend.gcs.prefix = "sites/${site.name}"` isolates each tenant's state file in GCS automatically without managing fragile `tofu workspace` commands manually.

## WireGuard Mesh and BIND DNSSEC Inside the Site

Every NixOS node generated for a site imports the same `wireguard-dnssec.nix` module, which constructs the full WireGuard peer table from `site.nodes` and elects the `observability` node (`obs-01`) as the site's authoritative DNSSEC nameserver.

### WireGuard Mesh with GCP-Safe MTU

Configure WireGuard through `systemd-networkd` as established in [Hardened Networking and WireGuard Mesh](../15-production-capstones/03-hardened-network-and-vpn-mesh.md), clamping `MTUBytes` to `"1380"` so GCP VPC outer encapsulation (`1460` byte default MTU in Compute Engine) never fragments WireGuard UDP frames.

```nix
# nixos/wireguard-dnssec.nix (WireGuard and DNSSEC excerpt)
{ config, lib, pkgs, site, nodeName, ... }:
let
  selfNode = site.nodes.${nodeName};
  isDnsMaster = selfNode.role == "observability";
  dnsMasterIp =
    (lib.findFirst (n: n.role == "observability") null (lib.attrValues site.nodes)).meshIp;

  otherPeers = lib.filterAttrs (name: _: name != nodeName) site.nodes;
in
{
  networking = {
    hostName = "${site.name}-${nodeName}";
    useNetworkd = true;
    useDHCP = false;
    usePredictableInterfaceNames = false;
  };

  systemd.network.enable = true;

  # Decrypt the node's WireGuard private key at boot via sops-nix
  sops.secrets."wireguard/private_key" = {
    owner = "systemd-network";
    group = "systemd-network";
    mode = "0440";
  };

  systemd.network.netdevs."20-wg0" = {
    netdevConfig = {
      Kind = "wireguard";
      Name = "wg0";
      MTUBytes = "1380";
    };
    wireguardConfig = {
      PrivateKeyFile = config.sops.secrets."wireguard/private_key".path;
      ListenPort = 51820;
    };
    wireguardPeers = lib.mapAttrsToList (peerName: peer: {
      PublicKey = peer.wgPubKey;
      AllowedIPs = [ "${peer.meshIp}/32" ];
      # Initial bootstrap uses GCP internal DNS or public IP injected via hosts/endpoints
      Endpoint = "${site.name}-${peerName}.${site.gcp.zone}.c.${site.name}.internal:51820";
      PersistentKeepalive = 25;
    }) otherPeers;
  };

  systemd.network.networks."20-wg0" = {
    matchConfig.Name = "wg0";
    address = [ "${selfNode.meshIp}/24" ];
    dns = [ dnsMasterIp ];
    domains = [ "~${site.domain}" ];
    linkConfig.RequiredForOnline = "no";
  };
```

### Authoritative BIND with Automated DNSSEC Signing

On the `obs-01` hub, `services.bind` serves the internal tenant zone (`${site.domain}`) strictly on `wg0` (`listenOn = [ selfNode.meshIp ];`) so public scanners cannot query internal topology and `127.0.0.53` remains free for `systemd-resolved`.

Because BIND writes `.signed` zone journals and DNSSEC keys (`K*` files) at runtime, stage the declarative unsigned zone file into `/var/db/bind` owned by `named:named` rather than pointing `file = pkgs.writeText ...` directly at read-only `/nix/store`.

```nix
  # Authoritative BIND DNSSEC on the site hub (obs-01)
  services.bind = lib.mkIf isDnsMaster {
    enable = true;
    listenOn = [ selfNode.meshIp ];
    listenOnIpv6 = [ "none" ];
    cacheNetworks = [ "10.88.0.0/16" "127.0.0.0/8" ];
    extraConfig = ''
      dnssec-policy "site-ecdsa" {
        keys {
          ksk lifetime unlimited algorithm ecdsap256sha256;
          zsk lifetime 90d algorithm ecdsap256sha256;
        };
      };
    '';

    zones.${site.domain} = {
      master = true;
      file = "/var/db/bind/${site.domain}.zone";
      extraConfig = ''
        dnssec-policy "site-ecdsa";
        inline-signing yes;
      '';
    };
  };

  # Materialize the declarative zone file into a writable directory for named
  systemd.tmpfiles.rules = lib.mkIf isDnsMaster [
    "d /var/db/bind 0750 named named -"
  ];

  system.activationScripts.bindZoneSync = lib.mkIf isDnsMaster {
    deps = [ "users" ];
    text =
      let
        zoneFile = pkgs.writeText "${site.domain}.zone" ''
          $ORIGIN ${site.domain}.
          $TTL 300
          @ IN SOA obs-01.${site.domain}. hostmaster.${site.domain}. (
                2026120701 ; serial
                1h         ; refresh
                15m        ; retry
                1w         ; expire
                5m )       ; minimum
          @ IN NS obs-01.${site.domain}.
          ${lib.concatStringsSep "\n" (
            lib.mapAttrsToList (n: v: "${n} IN A ${v.meshIp}") site.nodes
          )}
        '';
      in
      ''
        install -d -m 0750 -o named -g named /var/db/bind
        install -m 0640 -o named -g named ${zoneFile} /var/db/bind/${site.domain}.zone
      '';
  };

  # Validate DNSSEC on client nodes over wg0
  services.resolved = {
    enable = true;
    dnssec = "allow-downgrade";
  };

  # Ensure firewall opens only WireGuard externally and BIND/observability on wg0
  networking.firewall = {
    enable = true;
    allowedUDPPorts = [ 51820 ];
    interfaces.wg0 = {
      allowedTCPPorts = lib.optionals isDnsMaster [ 53 8428 9428 3000 ];
      allowedUDPPorts = lib.optionals isDnsMaster [ 53 ];
    };
  };
}
```

> [!TIP]
> After the first boot of `obs-01`, export the generated DNSKEY DS/trust-anchor record with `rndc dnssec -status ${site.domain}` and embed it into `environment.etc."dnssec-trust-anchors.d/${site.domain}.positive"` across all site nodes. Once installed, switch `services.resolved.dnssec = "true";` so spoofed internal records fail validation hard.

## Observability Strictly as Code: VictoriaMetrics, VictoriaLogs, and Grafana

Rather than assembling heavy Prometheus + Loki clusters per tenant site, deploy **VictoriaMetrics** (time-series metrics), **VictoriaLogs** (structured log storage), **Vector** (lightweight journald-to-VictoriaLogs shipper), and **Grafana** provisioned strictly through NixOS options.

### Central Observability Hub (`obs-01`)

On `obs-01`, bind VictoriaMetrics (`8428`) and VictoriaLogs (`9428`) to the `wg0` mesh address, configure VictoriaMetrics to scrape every node generated in `site.nodes`, and configure Grafana declaratively with zero manual UI setup:

```nix
# nixos/observability.nix
{ config, lib, pkgs, site, nodeName, ... }:
let
  selfNode = site.nodes.${nodeName};
  isHub = selfNode.role == "observability";
  hubIp =
    (lib.findFirst (n: n.role == "observability") null (lib.attrValues site.nodes)).meshIp;

  nodeTargets = lib.mapAttrsToList (n: v: "${n}.${site.domain}:9100") site.nodes;
  systemdTargets = lib.mapAttrsToList (n: v: "${n}.${site.domain}:9558") site.nodes;
in
{
  # Every site node runs node + systemd exporters bound strictly to its WireGuard IP
  services.prometheus.exporters = {
    node = {
      enable = true;
      listenAddress = selfNode.meshIp;
      port = 9100;
    };
    systemd = {
      enable = true;
      listenAddress = selfNode.meshIp;
      port = 9558;
    };
  };

  networking.firewall.interfaces.wg0.allowedTCPPorts = [ 9100 9558 ];

  # Ship systemd-journald logs from every node to VictoriaLogs over wg0
  services.vector = {
    enable = true;
    journaldAccess = true;
    settings = {
      sources.journald = {
        type = "journald";
        current_boot_only = true;
      };
      sinks.victorialogs = {
        type = "http";
        inputs = [ "journald" ];
        uri = "http://${hubIp}:9428/insert/jsonline";
        encoding = {
          codec = "json";
          framing.method = "newline_delimited";
        };
        compression = "gzip";
        request.headers = {
          "VL-Stream-Fields" = "host,_SYSTEMD_UNIT";
          "VL-Time-Field" = "timestamp";
          "VL-Msg-Field" = "message";
        };
      };
    };
  };

  # Hub services: VictoriaMetrics, VictoriaLogs, and provisioned Grafana
  services.victoriametrics = lib.mkIf isHub {
    enable = true;
    listenAddress = "${selfNode.meshIp}:8428";
    retentionPeriod = site.observability.metricsRetention;
    prometheusConfig = {
      global.scrape_interval = "15s";
      scrape_configs = [
        {
          job_name = "node";
          static_configs = [
            {
              targets = nodeTargets;
              labels.site = site.name;
            }
          ];
        }
        {
          job_name = "systemd";
          static_configs = [
            {
              targets = systemdTargets;
              labels.site = site.name;
            }
          ];
        }
      ];
    };
  };

  services.victorialogs = lib.mkIf isHub {
    enable = true;
    listenAddress = "${selfNode.meshIp}:9428";
    extraOptions = [
      "-retentionPeriod=${site.observability.logsRetention}"
    ];
  };

  services.grafana = lib.mkIf isHub {
    enable = true;
    declarativePlugins = with pkgs.grafanaPlugins; [
      victoriametrics-metrics-datasource
      victoriametrics-logs-datasource
    ];
    settings = {
      server = {
        http_addr = selfNode.meshIp;
        http_port = 3000;
        domain = "grafana.${site.domain}";
      };
      dashboards.default_home_dashboard_path = "/etc/grafana-dashboards/site-overview.json";
    };
    provision = {
      enable = true;
      datasources.settings = {
        apiVersion = 1;
        datasources = [
          {
            name = "VictoriaMetrics";
            type = "victoriametrics-metrics-datasource";
            access = "proxy";
            url = "http://${selfNode.meshIp}:8428";
            isDefault = true;
            editable = false;
          }
          {
            name = "VictoriaLogs";
            type = "victoriametrics-logs-datasource";
            access = "proxy";
            url = "http://${selfNode.meshIp}:9428";
            isDefault = false;
            editable = false;
          }
        ];
      };
      dashboards.settings = {
        apiVersion = 1;
        providers = [
          {
            name = "Site Dashboards";
            orgId = 1;
            folder = site.name;
            type = "file";
            disableDeletion = true;
            options.path = "/etc/grafana-dashboards";
          }
        ];
      };
    };
  };

  environment.etc."grafana-dashboards/site-overview.json" = lib.mkIf isHub {
    source = ./dashboards/site-overview.json;
    user = "grafana";
    group = "grafana";
    mode = "0644";
  };
}
```

## Wiring the Unified Flake and Single-Command Deployer

Combine site evaluation, `terranixConfiguration`, `nixosConfigurations`, and an executable `deploy-site` app inside `flake.nix`. Operators pass a site name (`acme-eu`) and the script renders `config.tf.json`, runs OpenTofu, pushes host closures, and verifies DNSSEC and telemetry health.

```nix
# flake.nix (excerpt)
{
  description = "Single-file multi-tenant GCP + NixOS deployer";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    terranix = {
      url = "github:terranix/terranix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, terranix }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      inherit (nixpkgs) lib;

      siteFiles = [
        ./sites/acme-eu.nix
        ./sites/globex-us.nix
      ];

      evalSite = path:
        (lib.evalModules {
          modules = [
            ./lib/site-schema.nix
            path
          ];
        }).config.site;

      sites = builtins.listToAttrs (map (p:
        let s = evalSite p;
        in { name = s.name; value = s; }
      ) siteFiles);

      tofu = pkgs.opentofu.withPlugins (p: [ p.google ]);
    in
    {
      # Generate one config.tf.json derivation per tenant site
      packages.${system} = lib.mapAttrs' (siteName: site:
        lib.nameValuePair "tf-${siteName}" (terranix.lib.terranixConfiguration {
          inherit system;
          modules = [ (import ./infra/gcp-site.nix { inherit site; }) ];
        })
      ) sites;

      # Generate nixosConfigurations."<site>-<node>" for every host across all sites
      nixosConfigurations = lib.foldl' (acc: site:
        acc // (lib.mapAttrs' (nodeName: _:
          lib.nameValuePair "${site.name}-${nodeName}" (lib.nixosSystem {
            inherit system;
            specialArgs = { inherit site nodeName; };
            modules = [
              ./nixos/base-gcp.nix
              ./nixos/wireguard-dnssec.nix
              ./nixos/observability.nix
            ];
          })
        ) site.nodes)
      ) { } (lib.attrValues sites);

      apps.${system}.deploy-site = {
        type = "app";
        program = toString (pkgs.writeShellApplication {
          name = "deploy-site";
          runtimeInputs = [ tofu pkgs.jq pkgs.nixos-rebuild ];
          text = ''
            site="''${1:?Usage: deploy-site <site-name>}"
            tf_json="$(nix build --no-link --print-out-paths ".#tf-''${site}")"

            workdir="$(mktemp -d)"
            trap 'rm -rf "$workdir"' EXIT
            cp "$tf_json" "$workdir/config.tf.json"

            pushd "$workdir" >/dev/null
            tofu init -input=false
            tofu apply -auto-approve
            tofu output -json node_public_ips > ips.json
            popd >/dev/null

            # Hand off OS convergence to nixos-rebuild / colmena for all hosts in this site
            for host in $(nix eval --json ".#nixosConfigurations" --apply "attrs: builtins.filter (k: builtins.substring 0 (builtins.stringLength \"''${site}-\") k == \"''${site}-\") (builtins.attrNames attrs)" | jq -r '.[]'); do
              node_short="''${host#"''${site}-"}"
              ip="$(jq -r --arg n "$node_short" '.[$n]' "$workdir/ips.json")"
              nixos-rebuild switch --flake ".#''${host}" --target-host "root@''${ip}"
            done
          '';
        });
      };
    };
}
```

### Post-Deploy Verification

Run a verification pass directly against the deployed `obs-01` hub over WireGuard to confirm DNSSEC signatures, VictoriaMetrics ingestion, and VictoriaLogs indexing:

```bash
# 1. Verify Terranix JSON evaluation and OpenTofu validation offline
nix build .#tf-acme-eu
nix run .#deploy-site -- acme-eu

# 2. Verify DNSSEC RRSIG records on the internal site zone
dig @10.88.1.10 +dnssec obs-01.acme-eu.mesh.internal A

# 3. Verify VictoriaMetrics scrape targets and VictoriaLogs log ingestion
curl -fsS http://10.88.1.10:8428/api/v1/targets | jq '.data.activeTargets[] | {job: .labels.job, health: .health}'
curl -fsS 'http://10.88.1.10:9428/select/logsql/query?query=_time:5m&limit=5'
```

## Failure Modes and Mitigations

| Failure Mode | Symptom | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| **BIND fails to sign zone** | `SERVFAIL` on internal queries; `journalctl -u bind` shows `permission denied` | Zone `file` pointed directly into read-only `/nix/store` | Stage zone files into `/var/db/bind` owned by `named:named` via activation script |
| **Terranix embeds plaintext secret** | API token or private key appears inside `/nix/store/*-config.tf.json` | Interpolated a secret string inside a `terranix` Nix expression | Supply secrets strictly via `TF_VAR_*` or runtime OIDC/GCP Workload Identity |
| **Cross-site state overwrite** | Applying `globex-us` proposes destroying `acme-eu` VMs | Hardcoded identical `backend.gcs.prefix` across sites | Parameterize `backend.gcs.prefix = "sites/${site.name}"` from `site.name` |
| **Stalled metrics or log shipping over GCP** | `ping` over `wg0` works, but HTTP POSTs to `:9428` hang | Default WireGuard `1420` MTU plus GCP VPC encapsulation fragments packets | Set `MTUBytes = "1380"` on `wg0` in `systemd.network.netdevs` |
| **Port 53 bind conflict on hub** | `bind.service` fails with `address already in use` | Both `services.resolved` stub and `bind` listened on wildcard/loopback | Scope `services.bind.listenOn = [ selfNode.meshIp ];` to the `wg0` IP |

## Related Chapters

- [Managing Terraform Providers with Nix](01-terraform-providers-with-nix.md) introduces `terranix` basics and filesystem provider mirrors.
- [OpenTofu Integration](02-opentofu-integration.md) covers OpenTofu state encryption and offline `tofu validate` checks.
- [Hardened Networking and WireGuard Mesh](../15-production-capstones/03-hardened-network-and-vpn-mesh.md) details `systemd-networkd` WireGuard netdevs and default-drop `nftables` rulesets.
