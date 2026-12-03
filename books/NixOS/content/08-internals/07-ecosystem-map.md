---
title: Ecosystem map
---

# Ecosystem map

The Nix ecosystem in 2025–2026 is modular by design: Nixpkgs provides packages and NixOS modules, while community tools fill gaps in flake composition, secrets management, declarative partitioning, fleet deployment, and binary caching. Choosing minimal, well-maintained primitives—and knowing when plain `nixpkgs.lib.nixosSystem` suffices—prevents framework lock-in and unnecessary evaluation overhead.

## Core implementations and evaluators

| Tool | Role | When to choose |
| :--- | :--- | :--- |
| **CppNix** | Upstream Nix CLI, evaluator, and daemon | Default in `nixpkgs`; widest compatibility with upstream PRs and RFCs |
| **Lix** | Community CppNix fork focused on reliability, diagnostics, and bugfixes | Drop-in replacement when you want cleaner CLI errors and conservative feature governance |
| **Determinate Nix** | Downstream CppNix distribution with opinionated installer and FlakeHub integration | Enterprise workstations/CI needing managed installation, parallel eval features, or FlakeHub cache |
| **Tvix / Snix** | Clean-room Rust evaluator and store implementations | Embedded/experimental tooling or studying alternative store protocols (see [Alternative evaluators](14-alternative-evaluators-lix-tvix-snix.md)) |

For protocol and CLI conformance nuances across these implementations, see [Nix implementations conformance](01b-nix-implementations-conformance.md).

## Flake composition and host structure

| Tool | Approach | Trade-offs |
| :--- | :--- | :--- |
| **Plain `flake.nix` + `lib.nixosSystem`** | Direct Nix attribute sets and `imports` | Zero external dependencies, easiest to debug; verbose only when managing many `systems` |
| **`flake-parts`** | Module-system-based flake composition (`perSystem`, `flake.nixosConfigurations`) | Production standard for multi-system repos; integrates cleanly with `treefmt-nix`, `devshell`, and `hercules-ci` |
| **`blueprint` / `snowfall-lib`** | Directory-convention auto-discovery of hosts, modules, and packages | Fast onboarding for standard layouts; hides wiring, making custom edge cases harder to trace |
| **`flake-utils`** | Thin `eachDefaultSystem` helper | Legacy convenience wrapper; largely superseded by `flake-parts` or `lib.genAttrs` |

> [!TIP]
> For a repository with 1–10 hosts on a single architecture (`x86_64-linux`), plain `flake.nix` with `nixpkgs.lib.genAttrs` and `nixpkgs.lib.nixosSystem` requires no extra flake inputs and avoids extra module-system evaluation layers.

## User environments, disks, and provisioning

- **User configuration**: **Home Manager** remains the standard for declarative user packages, dotfiles, and systemd user units (standalone or as a NixOS module). **Hjem** offers a lighter alternative focused on symlinking config files via `systemd-tmpfiles` without Home Manager's module evaluation cost.
- **Declarative disks**: **disko** defines GPT partitions, LUKS, LVM, Btrfs subvolumes, and ZFS pools in Nix, generating both the NixOS `fileSystems` config and an idempotent partitioning script.
- **Remote installation**: **nixos-anywhere** boots a target machine via `kexec` from any existing Linux rescue or SSH environment, runs `disko`, and installs NixOS in one command without custom ISOs.
- **Stateless root**: **impermanence** binds persistent directories (`/var/lib`, `/etc/ssh`) onto a wiped tmpfs or rolled-back Btrfs/ZFS root at boot.
- **Secure Boot**: **lanzaboote** replaces `systemd-boot` generation scripts with signed Unified Kernel Images (UKIs) for TPM2/Secure Boot enforcement.
- **Server baseline**: **srvos** packages opinionated NixOS server/hardware/cloud defaults (headless, SSH hardening, common cloud-init/QEMU profiles).

## Secrets management

Secrets cannot live unencrypted in `/nix/store`, because `/nix/store` is world-readable (`0444`/`0555`) to every local user. Production setups encrypt secrets in Git and decrypt them at activation time into tmpfs (`/run/secrets`):

| Tool | Key material | Strengths |
| :--- | :--- | :--- |
| **`sops-nix`** | `age` or PGP keys (often derived from host SSH Ed25519 keys via `ssh-to-age`) | Structured YAML/JSON/dotenv files; partial key updates without re-encrypting every secret; KMS/YubiKey support |
| **`agenix`** | Standard SSH keys or `age` identities | Minimal shell/Nix footprint; one `.age` file per secret; zero external YAML parser dependencies |
| **`agenix-rekey`** | Master identity + per-host public keys | Solves fleet rekeying and generated secrets (passwords/certs) via local master-key decryption |

## Deployment and fleet orchestration

- **`nixos-rebuild --target-host` / `nixos-rebuild-ng`**: Built-in push deployment over SSH. Best for small fleets and interactive changes; lacks multi-host concurrency or automatic canary rollback.
- **`deploy-rs`**: Multi-profile push tool with **magic rollback**—if the deployment loses SSH/network connectivity after activation, a watchdog automatically reverts to the previous generation.
- **`colmena`**: Parallel push orchestrator with tag-based host selection (`colmena apply --on @edge`), built-in `deployment.keys` secret upload, and NixOS flake/Hive evaluation.
- **`comin`**: Pull-based GitOps daemon running on each NixOS host; polls a Git repository, builds or substitutes locally, and switches generations without inbound SSH access.

## Binary caches, CI, and developer environments

- **Binary caches**: **Cachix** (managed SaaS), **Attic** (self-hosted S3/local cache with deduplicating chunk store and `attic push`), **Harmonia** (lightweight Rust daemon serving a host's `/nix/store` directly over HTTP), and **ncps** (Nix cache proxy for air-gapped or bandwidth-constrained LANs).
- **CI builders**: **`nix-eval-jobs`** + **`nix-fast-build`** (parallel evaluation and build runner for GitHub Actions/Forgejo), **`buildbot-nix`** (self-hosted Nix CI with GitHub/Gitea/Forgejo integration), **`hercules-ci-agent`**, and **Garnix** (hosted Nix CI).
- **Developer environments**: **`direnv` + `nix-direnv`** (caches `nix develop` environments so shell entry is instant), **`numtide/devshell`** (TOML/Nix command menus), **`devenv`** (opinionated process-compose/service wrappers), and **`treefmt-nix`** (unified formatter check across Nix, Go, Rust, Python, and Markdown).

## Selection guide by team scale

```text
Solo / Homelab (1-5 hosts)
  flake.nix + disko + nixos-anywhere + sops-nix/agenix + nixos-rebuild / deploy-rs

Small Engineering Team (5-50 hosts)
  flake-parts + disko + sops-nix + colmena (or deploy-rs) + Attic/Harmonia + nix-fast-build

Fleet / Edge / Air-Gapped (50+ hosts)
  flake-parts + srvos + lanzaboote + comin (pull GitOps) + Attic (S3) + buildbot-nix
```

## Failure-mode analysis

| Anti-pattern | Consequence | Remedy |
| :--- | :--- | :--- |
| Adopting a heavy flake framework before understanding `nixosSystem` | Opaque stack traces and locked-in directory conventions | Start with plain `flake.nix`; adopt `flake-parts` only when multi-system boilerplate grows |
| Storing plaintext secrets in Nix expressions or `environment.etc` | Secrets copied world-readable into `/nix/store` and binary caches | Use `sops-nix` or `agenix` so only ciphertext enters the store |
| Pushing fleet updates sequentially with `nixos-rebuild` | Slow rollouts and no automatic rollback if SSH/firewall breaks | Use `deploy-rs` (magic rollback) for push or `comin` for pull-based GitOps |
| Mixing incompatible abstractions (e.g., two flake frameworks + custom wrappers) | Duplicate `nixpkgs` evaluations and fragile module overrides | Standardize on one composition pattern per repository |
