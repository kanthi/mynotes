---
title: Misc
---

# Misc

This part collects ecosystem snapshots, release mechanics, conference engineering notes from NixCon 2024–2026, and focused operational field reports that sit outside the linear core curriculum. Use these chapters as reference material when auditing how `nixpkgs` channels are built, evaluating Nix implementation differences, or troubleshooting real-world VPS, backup, and deployment workflows.

## Chapter Directory

| Chapter | Focus Area | Primary Use Case |
|---|---|---|
| [Current Nix and NixOS](01-current-nix-and-nixos.md) | 2025–2026 release trains, CppNix vs Lix vs Determinate Nix, system defaults | Aligning fleet baselines and inspecting live host versions |
| [How a Release Is Built](02-how-a-release-is-built.md) | Hydra jobsets, channel advancement, ZHF stabilization, binary cache signing | Understanding why a package update has not hit `nixos-unstable` or stable yet |
| [Minimal ISO to Desktop](03-minimal-iso-to-desktop.md) | Bootstrapping a full desktop from the minimal installer ISO | Clean workstation builds without graphical installer assumptions |
| [Sleeping Builder](04-sleeping-builder.md) | On-demand remote builders with wake-on-LAN or cloud auto-stop | Cutting idle build-farm costs while keeping fast x86_64/aarch64 builds |
| [NixCon 2025 Field Guide](05-nixcon-2025-field-guide.md) | Overview and thematic map of NixCon 2025 engineering talks | Quick orientation across 2025 community developments |
| [NixCon 2025: Infrastructure and Builds](06-nixcon-2025-infrastructure-and-builds.md) | Remote builders, binary caches, CI scaling, and store transport | Scaling organizational build infrastructure |
| [NixCon 2025: Production Operations](07-nixcon-2025-production-operations.md) | Fleet management, rollouts, monitoring, and incident lessons | Applying production patterns from real NixOS operators |
| [NixCon 2025: Config, Secrets, and Sandboxing](08-nixcon-2025-config-secrets-and-sandboxing.md) | Module design, secret provisioning, and sandbox isolation | Hardening host configurations and build boundaries |
| [NixCon 2025: Deep Dives](09-nixcon-2025-deep-dives.md) | Evaluator internals, derivations, and low-level system mechanics | Debugging subtle evaluation and build-graph behavior |
| [NixCon 2026: Core, Builds, and Stores](10-nixcon-2026-core-builds-and-stores.md) | Store protocols, evaluator performance, and core toolchain advances | Tracking 2026 Nix core engineering |
| [NixCon 2026: Operations, Security, and Platforms](11-nixcon-2026-operations-security-and-platforms.md) | Security hardening, attestation, and multi-platform deployments | Adopting 2026 operational security practices |
| [NixCon 2024 Highlights](12-nixcon-2024-highlights.md) | Key talks and architectural shifts from NixCon 2024 | Historical context for modern tooling conventions |
| [Nix 2.36 Release and Installer](13-nix-2-36-release-and-installer.md) | Nix 2.36 features, installer behavior, and CLI refinements | Upgrading local and CI Nix toolchains |
| [Installing NixOS on a Small VPS](14-installing-nixos-on-a-small-vps.md) | Low-RAM installation, `nixos-infect` alternatives, swap/zram tuning | Provisioning constrained 1–2 GB cloud instances cleanly |
| [Restic Backups Field Report](15-restic-backups-field-report.md) | Practical Restic scheduling, pruning, repository locking, and restore traps | Hardening off-site backup jobs on NixOS servers |
| [deploy-rs Field Notes](16-deploy-rs-field-notes.md) | Profile activation, magic rollback, SSH timeouts, and multi-profile hosts | Troubleshooting `deploy-rs` in flaky or restricted networks |
| [Incremental Kernel Builds with Dynamic Derivations](17-incremental-kernel-builds-dynamic-derivations.md) | Nix 2.36 daemon RPC, `nix-ninja`, IFD avoidance, and Hugging Face `kernel-builder` benchmarks | Caching compilation units for large CUDA/C++ builds without IFD |

## Choosing the Right Reference

- **Auditing a release or package delay**: Start with [Current Nix and NixOS](01-current-nix-and-nixos.md) and [How a Release Is Built](02-how-a-release-is-built.md) to trace Hydra evaluation and channel promotion gates.
- **Deploying on constrained or remote hardware**: Pair [Installing NixOS on a Small VPS](14-installing-nixos-on-a-small-vps.md) with [Sleeping Builder](04-sleeping-builder.md) so small targets never OOM during evaluation or compilation.
- **Hardening day-2 operations**: Review [Restic Backups Field Report](15-restic-backups-field-report.md) and [deploy-rs Field Notes](16-deploy-rs-field-notes.md) alongside the capstone rollout patterns in [Automated Fleet Rollout and Disaster Recovery](../15-production-capstones/05-automated-fleet-rollout-and-disaster-recovery.md).
- **Speeding up large GPU/C++ rebuilds**: Read [Incremental Kernel Builds with Dynamic Derivations](17-incremental-kernel-builds-dynamic-derivations.md) together with [NixCon 2026: Core, Builds, and Stores](10-nixcon-2026-core-builds-and-stores.md) and [Nix 2.36 Release and Installer](13-nix-2-36-release-and-installer.md).

## Quick Local Environment Inspection

Before debugging version-specific behavior referenced in these notes, capture the exact Nix binary, NixOS release, and flake input revision on the target machine:

```bash
nix --version
nixos-version --json
nix flake metadata nixpkgs --json | jq '{locked: .locked.rev, lastModified: .locked.lastModified}'
```
