---
title: Operations and fleet
---

# Operations and fleet

Operating NixOS in production shifts system administration from imperative host mutation to declarative lifecycle engineering: partitioning disks from a flake, erasing unpersisted state on every boot, pushing atomic closures across a fleet, and verifying upgrades in isolated virtual machines before a single packet hits production.

## Chapters in this part

| Chapter | Scope | Primary Tooling |
| :--- | :--- | :--- |
| [Disko](01-disko.md) | Declarative partitioning, LUKS2, Btrfs, ZFS | `disko`, `nixos-anywhere` |
| [Impermanence (idea and patterns)](02-impermanence.md) | Ephemeral root, explicit state persistence | `impermanence`, `tmpfs`, Btrfs/ZFS |
| [deploy-rs](03-deploy-rs.md) | Stateless SSH push with `magicRollback` | `deploy-rs` |
| [deploy-rs 1.0 in 2026: Tagged Pins, Groups, and Multi-Profile App Deploys](03b-deploy-rs-2026-and-app-profiles.md) | App profiles, health probes, four-layer rollback | `deploy-rs` 1.0+ |
| [Colmena](04-colmena.md) | Parallel hive evaluation, tags, fleet orchestration | `colmena` |
| [nixos-anywhere, comin, and the Deploy Landscape](04b-nixos-anywhere-comin-and-deploy-landscape.md) | Bare-metal bootstrap and GitOps pull agents | `nixos-anywhere`, `comin` |
| [Shared modules](05-shared-modules.md) | Fleet-wide roles, profiles, option contracts | NixOS module system |
| [Images and generators](06-images-generators.md) | ISOs, cloud images, SD cards, tarballs | `nixos-generators` |
| [Terraform boundary](07-terraform-boundary.md) | Separating cloud infra from OS configuration | OpenTofu / Terraform |
| [NixOS tests](08-nixos-tests.md) | Multi-node QEMU integration testing | `testers.runNixOSTest` |
| [More tests](09-more-tests.md) | Service matrices, failure injection, assertions | `nixosTest` |
| [CI pipeline](10-ci-pipeline.md) | Caching, flake checks, automated promotion | GitHub Actions, Attic, Harmonia |
| [GC hygiene](11-gc-hygiene.md) | Store pruning, generation retention, disk budgets | `nix-collect-garbage`, `nh` |
| [Secure Boot and TPM](12-secure-boot-tpm.md) | Measured boot, Lanzaboote, TPM2 auto-unlock | `lanzaboote`, `systemd-cryptenroll` |
| [Measured Boot with UKIs and `systemd-pcrlock`](12b-measured-boot-systemd-pcrlock.md) | Dynamic PCR 4 UKI allowlists, systemd 262 PIN-protected LUKS2 unlock, generation retirement | `systemd-pcrlock`, `nixos-measured-boot` |
| [Backups](13-backups.md) | Encrypted snapshots, offsite retention, restore drills | `restic`, `borgbackup` |
| [Auto-upgrade](14-auto-upgrade.md) | Unattended pulls and scheduled reboots | `system.autoUpgrade` |
| [Deployment Lifeline: tmux, et, and btop](15b-deployment-lifeline-tmux-et-btop.md) | Resilient remote sessions during network flaps | `tmux`, `et`, `btop` |
| [nix diff between revisions](15c-nix-diff-between-revisions.md) | Closure diffing before activation | `nvd`, `nix store diff-closures` |
| [Read an update before switching](15-read-an-update-before-switching.md) | Pre-flight inspection of kernel and unit changes | `nixos-rebuild dry-activate` |
| [Is my flake.lock stale](16-is-my-flake-lock-stale.md) | Input age auditing and security patch tracking | `flake.lock`, `nix flake metadata` |
| [Clan and nix-darwin Hybrid Fleets](17-clan-and-nix-darwin-hybrid-fleets.md) | Cross-platform NixOS and macOS fleet management | `clan`, `nix-darwin` |
| [`nh`: Unified CLI and Layered Cleanup](18-nh-nix-helper.md) | Rust `nixos-rebuild` replacement, `dix`/`rom` diffs, and `programs.nh.clean` | `nh`, `rom`, `dix` |
| [Nixson: JSON Inventory and Web UI](19-nixson-json-inventory-and-web-ui.md) | Ansible-style JSON inventory, web console, `nixos-anywhere` bootstrap, WireGuard & vault | `nixson`, `nixos-anywhere` |

## Choosing a deployment topology

No single tool fits every fleet size or network topology. Select the mechanism that matches your trust boundary and connectivity model:

- **Single host or small lab (`1-5` nodes):** `nixos-rebuild switch --target-host` or [deploy-rs](03-deploy-rs.md) with `magicRollback` for safe remote firewall and network changes.
- **Zero-to-NixOS bare-metal or VPS bootstrap:** [Disko](01-disko.md) paired with [nixos-anywhere](04b-nixos-anywhere-comin-and-deploy-landscape.md) over `kexec` from any rescue Linux environment.
- **Multi-profile application servers:** [deploy-rs 1.0](03b-deploy-rs-2026-and-app-profiles.md) separating OS updates from unprivileged service profiles with HTTP health checks.
- **Medium-to-large homogeneous fleets (`10-200+` nodes):** [Colmena](04-colmena.md) for parallel evaluation, tag-based canarying (`@canary`, `@prod`), and `colmena exec` ad-hoc commands.
- **Web-UI-driven inventory and fleet console:** [Nixson](19-nixson-json-inventory-and-web-ui.md) for teams that prefer Ansible-style JSON templates, schema-driven web forms, encrypted vault credentials, and built-in `nixos-anywhere` / WireGuard management over raw Nix editing.
- **NAT-bound edge devices or air-gapped pull fleets:** `comin` or [Auto-upgrade](14-auto-upgrade.md) polling a signed Git repository or binary cache without inbound SSH.
