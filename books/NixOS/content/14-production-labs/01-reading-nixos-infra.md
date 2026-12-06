---
title: Reading NixOS.org Infra as a Pattern Source
---

# Reading NixOS.org Infra as a Pattern Source

The official `NixOS/infra` repository manages the real-world infrastructure behind `nixos.org`: Hydra build coordinators, build farm agents, `cache.nixos.org` ingress and monitoring, GitHub self-hosted runners, channel promotion pipelines, and community services. Rather than treating it as a template to copy verbatim, reading `NixOS/infra` as a **pattern source** reveals how experienced NixOS maintainers structure multi-host fleets, separate provisioning from configuration, and keep operational complexity bounded as node counts grow.

## Anatomy of a Production Infra Repository

Large NixOS infrastructure repositories converge on a predictable top-level layout that separates **topology**, **roles**, **shared baselines**, and **cloud provisioning**:

```text
infra/
├── flake.nix                  # Pins nixpkgs, colmena/deploy-rs, disko, sops-nix/agenix
├── flake.lock
├── hosts/                     # Per-machine hardware, IPs, disk layouts, and role imports
│   ├── build01/
│   │   ├── default.nix
│   │   └── hardware-configuration.nix
│   └── hydra01/
│       └── default.nix
├── modules/                   # Reusable cross-cutting NixOS modules
│   ├── common.nix             # Baseline SSH, Nix settings, firewall, telemetry
│   ├── users.nix              # Operator keys and group definitions
│   └── monitoring.nix         # Prometheus exporters and alert rules
├── roles/                     # Composable host personas
│   ├── builder.nix
│   ├── cache-proxy.nix
│   └── ci-runner.nix
├── secrets/                   # Encrypted age/sops blobs (never plaintext)
└── terraform/                 # OpenTofu/Terraform for DNS, VMs, buckets, IAM
```

Three structural principles make this layout scale:

1. **Hosts declare *what* they are, not *how* services work**: A file under `hosts/<name>/default.nix` should rarely exceed 50–100 lines. It sets `networking.hostName`, imports hardware/disko configs, declares its static/mesh addressing, and imports one or two `roles/*.nix` modules.
2. **Roles compose modules, not other hosts**: A role (`roles/builder.nix`) enables specific services, tunes kernel `sysctl` parameters, and opens only the firewall ports required for that persona.
3. **Flake inputs are the single dependency graph**: Tooling (`colmena`, `sops-nix`, `agenix`, `disko`, `nixpkgs`) is pinned in `flake.lock` so every operator and CI job evaluates the exact same module definitions.

## Core Architectural Patterns to Extract

### 1. The Shared Baseline Module (`modules/common.nix`)

Every host in a fleet—from a tiny DNS forwarder to a 128-core builder—shares a baseline configuration. Extracting this into `modules/common.nix` guarantees uniform security posture and observability:

```nix
# modules/common.nix
{ lib, pkgs, ... }:

{
  nix = {
    settings = {
      experimental-features = [ "nix-command" "flakes" ];
      auto-optimise-store = true;
      trusted-users = [ "root" "@wheel" ];
      min-free = 10 * 1024 * 1024 * 1024; # 10 GiB
      max-free = 30 * 1024 * 1024 * 1024; # 30 GiB
    };
    gc = {
      automatic = true;
      dates = "daily";
      options = "--delete-older-than 14d";
    };
  };

  services.openssh = {
    enable = true;
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "prohibit-password";
    };
  };

  services.prometheus.exporters.node = {
    enable = true;
    enabledCollectors = [ "systemd" ];
  };

  networking.firewall.enable = true;
}
```

> [!TIP]
> Keep `modules/common.nix` strictly additive and conservative. Any setting placed here applies to every host in the fleet, so avoid opinionated storage or network-interface assumptions that break heterogeneous hardware.

### 2. Centralized Inventory and Cross-Host References

In ad-hoc setups, Prometheus scrape targets, WireGuard peers, and `/etc/hosts` entries are duplicated by hand across multiple files. Production NixOS repos replace duplication with a centralized inventory attribute set (or read `nodes.<name>.config` inside Colmena/NixOS evaluations):

```nix
# lib/inventory.nix
{
  hosts = {
    hydra01 = {
      ipv4 = "10.20.0.10";
      wgPubkey = "wg-pubkey-hydra01...";
      tags = [ "critical" "hydra" ];
      metricsPort = 9100;
    };
    build01 = {
      ipv4 = "10.20.0.21";
      wgPubkey = "wg-pubkey-build01...";
      tags = [ "non-critical" "builder" ];
      metricsPort = 9100;
    };
  };
}
```

Prometheus scrape configs, firewall allowlists, and `ssh_known_hosts` then iterate over `lib.attrValues inventory.hosts`, eliminating stale IPs when a node is replaced.

### 3. Clean Separation Between OpenTofu/Terraform and NixOS

Provisioning tools (OpenTofu/Terraform) manage external state: DNS records, cloud instances, VPCs, S3 buckets, and IAM roles. NixOS manages everything *inside* the OS.

Avoid tight, impure coupling where `nix build` shells out to `terraform output` at evaluation time. Instead:

- Have OpenTofu export non-secret topology (IPs, bucket names, instance IDs) to a committed `terraform/outputs.json` file or generate a static `.nix` data file during provisioning.
- Pass secrets via `sops-nix` or `agenix`, encrypted to the host's SSH/age public key, rather than embedding cloud outputs into `/nix/store`.

### 4. Tag-Based Deployment Partitioning

Using Colmena's `deployment.tags` (covered further in [Critical vs Non-Critical Hives](03-critical-vs-noncritical.md)), `NixOS/infra`-style repos separate stateful control-plane hosts from stateless workers so routine updates never risk core infrastructure.

## Adapting Patterns Without Over-Engineering

Not every team operates at `nixos.org` scale. Use the following filter when deciding what to adopt:

| Pattern in `NixOS/infra` | Adopt for 3–20 Node Fleet? | Why / Alternative |
| :--- | :--- | :--- |
| Shared `common.nix` + `roles/` | **Yes** | Prevents configuration drift immediately |
| Centralized operator key registry | **Yes** | Essential for clean onboarding/offboarding |
| `agenix` / `sops-nix` per-host secrets | **Yes** | Keeps secrets out of world-readable `/nix/store` |
| Dedicated restricted SSH builders | **Yes** | Prevents builder compromise from becoming root |
| Multi-CDN Fastly + S3 cache plumbing | **No** | Use a single Harmonia or Attic instance until egress demands a CDN |
| Custom bare-metal PXE/Equinix automation | **No** | Use `nixos-anywhere` + `disko` until fleet size justifies netboot infra |

## Failure Modes When Copying Infra Repos

### Importing Hardcoded Upstream Assumptions

Copying a host or monitoring module verbatim often brings in hardcoded domain names, upstream maintainer SSH keys, or specific NVMe device paths (`/dev/nvme0n1p2`). Always audit `users.users`, `services.openssh.authorizedKeys`, `networking.nameservers`, and `nix.settings.trusted-public-keys` before deploying.

### Evaluation Bloat from Unbounded Cross-Node Inspection

When Colmena or a flake evaluates all `nixosConfigurations` together, having every host's `prometheus` config inspect `nodes.<other>.config` across 50+ hosts forces Nix to evaluate the entire fleet even when deploying a single node. Keep cross-node references lightweight by reading a plain `inventory.nix` metadata file rather than evaluating full `config` trees of sibling machines.
