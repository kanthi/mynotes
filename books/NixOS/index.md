---
unnumbered: true
---

# Notes on Nix & NixOS

![Isometric crystalline Nix dependency build graph illustration](images/hero-nixos-build-graph.jpg)

Nix replaces mutable, imperative system state with a pure functional build graph and an immutable, cryptographically addressed store at `/nix/store`. Every package, configuration file, systemd unit, kernel, and initrd is realized as a store path of the form `/nix/store/<32-char-base32-hash>-<name>`, where the hash is computed over the complete closure of build inputs, build scripts, and dependencies. NixOS extends this architecture to the entire Linux operating system: switching configurations atomically swaps symlinks under `/nix/var/nix/profiles/system` and updates bootloader entries without mutating `/usr` or `/etc` in place.

> [!IMPORTANT]
> **Immutability boundary:** Everything inside `/nix/store` is mounted read-only during normal operation and owned by `root` (or the `nixbld` daemon). Runtime state, databases, and decrypted secrets live outside the store in `/var/lib`, `/run/secrets`, or ephemeral `tmpfs` mounts, never baked into derivations.

## Core Architecture and 2025–2026 Baseline

Traditional package managers (`dnf`, `apt`, `pacman`) mutate a shared `/usr` namespace in place, making partial upgrades, dependency version conflicts, and configuration drift unavoidable. Nix eliminates shared global state through three mechanisms:

1. **Pure evaluation to a derivation graph (`.drv`)**: The Nix evaluator reads `.nix` expressions—lazily evaluated, pure functional descriptions—and emits `.drv` files describing exact build inputs, environment variables, and builder executables.
2. **Sandboxed realization**: The `nix-daemon` executes each builder inside an isolated Linux namespace (separate mount, PID, IPC, UTS, and network namespaces, except for fixed-output derivations that verify a cryptographic output hash).
3. **Atomic profile activation**: User environments, devShells, and NixOS system generations are symlink trees pointing into `/nix/store`. Activating a new generation is an atomic `rename()` of the `current-system` symlink followed by `switch-to-configuration` unit reconciliation.

In 2025–2026 production environments, three standards anchor Nix and NixOS workflows:

- **Flakes (`flake.nix` + `flake.lock`)**: Hermetic entry points that pin every input (`nixpkgs`, `home-manager`, `disko`, `sops-nix`, `deploy-rs`) to an exact Git revision and NAR hash, eliminating `NIX_PATH` channel drift.
- **Evaluator and daemon diversity**: Alongside upstream CppNix (`2.24`–`2.36+`) and Determinate Nix, production fleets increasingly evaluate with **Lix** (a community-maintained fork focused on correctness and performance) or experimental Rust evaluators such as **Tvix/Snix**, all targeting the same store and derivation semantics. See [Nix Implementations & Conformance](content/08-internals/01b-nix-implementations-conformance.md) and [Alternative Evaluators](content/08-internals/14-alternative-evaluators-lix-tvix-snix.md).
- **Declarative host lifecycle**: Provisioning combines `disko` for declarative partitioning/LUKS/ZFS, `nixos-anywhere` for remote bare-metal bootstrap over SSH, `sops-nix` or `agenix` for runtime secret decryption, `lanzaboote` for Secure Boot + TPM2 sealing, and `deploy-rs` or `colmena` for fleet rollouts with automatic rollback.

## Quick Verification: Inspecting a Store Closure and Hermetic Shell

Before building or deploying systems, verify that the local Nix daemon, flake evaluation, and binary cache substitution work without network or sandbox errors:

```bash
# 1. Verify nix-daemon connectivity, sandbox mode, and active experimental features
nix --extra-experimental-features "nix-command flakes" store ping --store daemon
nix --extra-experimental-features "nix-command flakes" config show | grep -E '^(sandbox|substituters|experimental-features)'

# 2. Evaluate and build a pinned package from nixpkgs without mutating any profile
nix --extra-experimental-features "nix-command flakes" build nixpkgs#jq --no-link --print-out-paths

# 3. Inspect the runtime closure size and exact store dependencies
nix --extra-experimental-features "nix-command flakes" path-info -Sh nixpkgs#jq

# 4. Enter an isolated, reproducible shell with pinned tools (no global install)
nix --extra-experimental-features "nix-command flakes" shell nixpkgs#jq nixpkgs#ripgrep --command jq --version
```

If `flake.nix` is used in a repository, commit `flake.lock` alongside it and verify evaluation purity with `nix flake check`:

```nix
{
  description = "Minimal pinned devShell and check baseline";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  };

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in
    {
      devShells.${system}.default = pkgs.mkShell {
        packages = [ pkgs.jq pkgs.ripgrep pkgs.nix-diff ];
      };

      checks.${system}.smoke = pkgs.runCommand "smoke-check" { } ''
        ${pkgs.jq}/bin/jq -n '{status: "ok"}' > $out
      '';
    };
}
```

> [!TIP]
> Pin `nix-command` and `flakes` permanently in `/etc/nix/nix.conf` (or `nix.settings.experimental-features = [ "nix-command" "flakes" ];` on NixOS) so `--extra-experimental-features` is unnecessary in daily workflows.

## Common Failure Modes at Entry

| Failure Symptom | Root Cause | Immediate Remediation |
| :--- | :--- | :--- |
| `error: experimental Nix feature 'flakes' is disabled` | Daemon or client config lacks `flakes` in `experimental-features` | Add `experimental-features = nix-command flakes` to `~/.config/nix/nix.conf` or `/etc/nix/nix.conf` |
| `error: path '/nix/store/...' is not valid` during offline build | Untracked file in a Git-backed flake (`git` tree filtering) | Stage new `.nix` files with `git add` before running `nix build` or `nixos-rebuild` |
| `error: cannot connect to socket at '/nix/var/nix/daemon-socket/socket'` | `nix-daemon.service` stopped or user not in `trusted-users` | Start `nix-daemon`; add operator to `nix.settings.trusted-users` for remote builders/substituters |
| Build falls back to compiling GCC/LLVM from source | `substituters` or `trusted-public-keys` overridden without `cache.nixos.org` | Ensure `extra-substituters` is used instead of replacing `substituters` |
| `GC` removes a working `devShell` offline | `nix develop` paths lack persistent GC roots | Use `direnv` with `nix-direnv`, or create an explicit root via `nix build .#devShells.x86_64-linux.default -o .direnv/gc-root` |

> [!WARNING]
> **Git tree visibility trap:** When a flake resides inside a Git repository, Nix evaluates **only** tracked (or `git add`-staged) files. Creating a new module and running `nixos-rebuild switch` without `git add` fails with `path does not exist`, even though the file is visible on disk.

## Book Structure and Reading Paths

| Part | Focus Area | Entry Point |
| :--- | :--- | :--- |
| **Front Matter** | Curriculum, reproducibility failure modes, lab hardware topology | [Syllabus](content/00-front-matter/00-syllabus.md), [Reproducibility Crisis](content/00-front-matter/00b-reproducibility-crisis.md), [Lab Overview](content/00-front-matter/01a-lab-overview-and-roles.md) |
| **1. Core Concepts** | Store, closures, Nix language, derivations, flakes, modern & classic CLI | [Core Concepts](content/01-concepts/00-index.md) |
| **2. Nix on Linux** | Installing Nix on Fedora/Linux, profiles, GC, `chroot` stores, standalone Home Manager | [Nix on Linux](content/02-nix-on-linux/00-index.md) |
| **3. NixOS Host** | Installation, flake hosts, generations, systemd, networking, custom modules, LUKS/stage-1 | [NixOS Host](content/03-nixos-host/00-index.md) |
| **4. Home & Flake Layout** | Repository layout, `flake.lock` discipline, `direnv`, `flake-parts`, overlays, schemas | [Home & Flake Layout](content/04-home-and-flake-layout/00-index.md) |
| **5. Services & Security** | `sops-nix`, `agenix`, Vault, systemd hardening, BIRD BGP, TLS, containers, observability | [Services & Security](content/05-services-and-security/00-index.md) |
| **6. Packaging** | `stdenv`, fixed-output fetchers, language ecosystems, cross-compilation, binary caches | [Packaging](content/06-packaging/00-index.md) |
| **7. Ops & Fleet** | `disko`, `impermanence`, `deploy-rs`, `colmena`, `nixos-anywhere`, `nixos-tests`, TPM2 | [Ops & Fleet](content/07-ops-and-fleet/00-index.md) |
| **8. Internals** | Evaluator, module system, store daemon, CA derivations, performance, Lix/Tvix/Snix | [Internals](content/08-internals/00-index.md) |
| **9. Capstone** | End-to-end implementation, rebuild verification, disaster recovery, rollback tests | [Capstone](content/09-capstone/00-index.md) |
| **10–13. Platform & Cloud** | CI/CD, multi-node VM CI harness, Nix containers, Kubernetes/Talos, Terranix/OpenTofu/Proxmox/Ceph, IDPs | [CI/CD](content/10-cicd/01-binary-caches.md), [Containers & K8s](content/11-containers-and-kubernetes/01-container-images-with-nix.md), [IaC & Cloud](content/12-iac-and-cloud/01-terraform-providers-with-nix.md), [Platform Engineering](content/13-platform-engineering/01-internal-developer-platform.md) |
| **14–15. Production Labs** | Real-world infra patterns, Harmonia cache, canary/OTA, enterprise threat models | [Production Labs](content/14-production-labs/01-reading-nixos-infra.md), [Production Capstones](content/15-production-capstones/01-enterprise-architecture-and-threat-model.md) |
| **16. Field Notes & Releases** | Release mechanics, NixCon 2024–2026 field guides, Nix 2.36 installer, VPS & backup reports | [Field Notes & Releases](content/16-misc/00-index.md) |
| **99. Projects** | Derivations, overlays, custom ISO branding, bare-metal provisioner, build farm, Rust edge OTA, HIL replay | [Projects](content/99-projects/00-index.md) |
| **100. Appendices** | Terminology, command reference, version matrix | [Glossary](content/100-appendices/01-glossary.md), [Command Cheat Sheet](content/100-appendices/02-command-cheat-sheet.md), [Nix Version Reference](content/100-appendices/03-nix-version-reference.md) |
