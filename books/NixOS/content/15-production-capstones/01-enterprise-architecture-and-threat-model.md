---
title: Production Architecture and Threat Model
---

# Production Architecture and Threat Model

Operating a multi-tier NixOS fleet in production requires treating infrastructure definition, build provenance, secret distribution, and runtime isolation as a single coupled system. A declarative configuration flake is only as trustworthy as the build farm that evaluates it, the binary cache that serves it, and the network boundary that isolates its control plane.

## Fleet Topology and Trust Zones

![Production Capstone Fleet Architecture: control plane, build farm, edge nodes, and observability plane](../../images/diagram-production-cluster.svg)

A production NixOS cluster separates duties across four distinct trust zones so that a compromise in a public-facing ingress node cannot pivot into the build farm or key-signing infrastructure:

1. **Ingress and Edge Tier (`edge-01`, `edge-02`)**: Public-facing reverse proxies (Nginx/Caddy) and WireGuard gateways terminating TLS and forwarding authenticated traffic over the private mesh. These nodes hold zero database credentials and only short-lived ACME or mTLS leaf certificates.
2. **Application and Data Tier (`app-01..03`, `db-01`)**: Internal compute nodes running systemd-hardened services and PostgreSQL with continuous WAL archiving. Reachable exclusively over the WireGuard mesh (`10.100.0.0/16`).
3. **Build and Artifact Plane (`builder-01`, `cache-01`)**: Dedicated Nix remote builders and a Harmonia or Attic binary cache signing NARs with an isolated ed25519 cache-signing key. Production hosts never run `nix build` or hold build-time secrets; they only pull signed store paths.
4. **Control and Observability Plane (`obs-01`, `bastion-01`)**: Central Prometheus, Alertmanager, Loki, Grafana, and deployment orchestrators (`colmena` or `deploy-rs`) authenticating via hardware-backed SSH certificates or FIDO2 keys.

> [!IMPORTANT]
> Never grant production application nodes push access to the binary cache or read access to `flake.lock` signing keys. If an application node is compromised, an attacker must not be able to poison cache artifacts consumed by the rest of the fleet.

## Flake Architecture and Modular Separation

Structure the repository so host-specific hardware/network facts are isolated from reusable security profiles and service modules. Every host imports a shared hardened baseline before layering role-specific modules:

```text
.
├── flake.nix
├── flake.lock
├── hosts/
│   ├── edge-01/
│   │   ├── default.nix
│   │   ├── disko.nix
│   │   └── hardware-configuration.nix
│   ├── db-01/
│   └── obs-01/
├── modules/
│   ├── base/
│   │   ├── ephemeral.nix
│   │   ├── hardened-kernel.nix
│   │   └── ssh-ca.nix
│   ├── network/
│   │   ├── wireguard-mesh.nix
│   │   └── nftables-strict.nix
│   └── services/
└── secrets/
    └── .sops.yaml
```

Pin `nixpkgs` to a tracked release branch (`nixos-25.05` or `nixos-unstable` pinned via CI) and commit `flake.lock` updates through automated pull requests that pass `nix flake check` and closure diffing (`nvd` / `nix store diff-closures`) before deployment.

```nix
# flake.nix
{
  description = "Production NixOS Fleet";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    impermanence.url = "github:nix-community/impermanence";
    sops-nix = {
      url = "github:Mic92/sops-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    lanzaboote = {
      url = "github:nix-community/lanzaboote";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, disko, impermanence, sops-nix, lanzaboote, ... }:
    let
      mkHost = system: hostPath: nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = { inherit self; };
        modules = [
          disko.nixosModules.disko
          impermanence.nixosModules.impermanence
          sops-nix.nixosModules.sops
          lanzaboote.nixosModules.lanzaboote
          ./modules/base/hardened-kernel.nix
          hostPath
        ];
      };
    in {
      nixosConfigurations = {
        edge-01 = mkHost "x86_64-linux" ./hosts/edge-01;
        db-01   = mkHost "x86_64-linux" ./hosts/db-01;
        obs-01  = mkHost "x86_64-linux" ./hosts/obs-01;
      };
    };
}
```

## STRIDE Threat Model for a NixOS Fleet

Applying STRIDE systematically exposes NixOS-specific attack surfaces that generic Linux hardening guides miss:

| Threat Category | NixOS Attack Surface | Concrete Mitigation |
| :--- | :--- | :--- |
| **Spoofing** | Rogue binary cache or MITM on `substituters`; forged SSH host keys | Enforce `require-sigs = true`; pin `trusted-public-keys`; sign host SSH keys with an internal SSH CA |
| **Tampering** | Mutated `/etc` or `/var` state surviving reboots; evil-maid attack on unencrypted `/boot` | Ephemeral root (`tmpfs` or ZFS rollback on boot) via [Disko Storage and Ephemeral Base System](02-disko-storage-and-ephemeral-base.md); Lanzaboote Secure Boot + TPM2 |
| **Repudiation** | Local root clearing `/var/log/journal` after intrusion | Forward journald logs in real time via Grafana Alloy over WireGuard to append-only Loki storage on `obs-01` |
| **Information Disclosure** | Secrets accidentally interpolated into `/nix/store` (world-readable `0444`) | Never pass secrets in `writeText` or Nix strings; decrypt at activation into `ramfs` (`/run/secrets`) via `sops-nix` |
| **Denial of Service** | `/nix/store` or `/boot` ESP exhaustion blocking security rollbacks | Automated `nix.gc` with `min-free` / `max-free` bounds; cap `systemd-boot.configurationLimit` |
| **Elevation of Privilege** | Unprivileged user adding themselves to `nix.settings.trusted-users` or exploiting SUID binaries | Keep `trusted-users = [ "root" "@wheel" ]` minimal; set `security.allowSimultaneousMultithreading` / kernel lockdown and strip unnecessary SUID wrappers |

### Preventing `/nix/store` Secret Leakage

Every Nix derivation output in `/nix/store` is world-readable by design so unprivileged users and builders can share closures. Any secret passed as a Nix string literal—even inside `systemd.services.<name>.environment` or `environment.etc."foo".text`—is written to `/nix/store` and readable by every local user and backup snapshot.

Audit your evaluated configuration in CI by scanning for accidental secret patterns or verifying that all credential paths resolve to `/run/secrets/`:

```bash
# Inspect evaluated systemd Environment= lines for hardcoded tokens
nix eval .#nixosConfigurations.db-01.config.systemd.services.postgresql.serviceConfig.EnvironmentFile
```

> [!CAUTION]
> Setting `nix.settings.trusted-users` to include a CI or application service account grants that account full root-equivalent privilege on the host, because trusted users can import unsigned store paths or load arbitrary `nix` build hooks.

## Kernel and Runtime Hardening Baseline

Enforce a shared kernel sysctl and systemd sandboxing profile across all production nodes in `modules/base/hardened-kernel.nix`:

```nix
# modules/base/hardened-kernel.nix
{ lib, ... }:
{
  security.lockKernelModules = false; # Set true on fixed-hardware nodes without hotplug
  security.protectKernelImage = true;
  security.sudo.execWheelOnly = true;

  boot.kernelParams = [
    "slab_nomerge"
    "init_on_alloc=1"
    "init_on_free=1"
    "page_alloc.shuffle=1"
    "pti=on"
    "randomize_kstack_offset=on"
  ];

  boot.kernel.sysctl = {
    "kernel.kptr_restrict" = 2;
    "kernel.dmesg_restrict" = 1;
    "kernel.unprivileged_bpf_disabled" = 1;
    "net.core.bpf_jit_harden" = 2;
    "kernel.yama.ptrace_scope" = 2;
    "fs.protected_fifos" = 2;
    "fs.protected_regular" = 2;
  };
}
```

> [!WARNING]
> Setting `kernel.unprivileged_bpf_disabled = 1` and `kernel.yama.ptrace_scope = 2` blocks unprivileged eBPF profilers and non-root `strace`/`gdb` attachment. Whitelist specific capabilities (`CAP_BPF`, `CAP_SYS_PTRACE`) on dedicated observability agents rather than weakening host-wide defaults.

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| Build farm outage halts security deploys | `deploy-rs` fails with `error: unable to download ...` from `cache-01` | Control plane depends on single `builder-01` without local fallback | Configure redundant `substituters` and allow emergency `--build-host localhost` only from signed bastion |
| `kernel.unprivileged_bpf_disabled` breaks exporter | eBPF-based monitoring agent fails startup with `EPERM` | Agent lacks `CAP_BPF` and `CAP_PERFMON` in its systemd unit | Grant minimal `AmbientCapabilities = [ "CAP_BPF" "CAP_PERFMON" ]` in `systemd.services.<agent>.serviceConfig` |
| Lockout during `sudo.execWheelOnly` rollout | Ops user cannot run `sudo` after activation | Operator account was removed from `wheel` or lacks SSH CA principal | Verify `users.groups.wheel.members` and test `sudo -l` before closing active SSH session (`deploy-rs` magic rollback catches this automatically) |
