---
title: Projects index
---
# Projects: packaging and your own distro

Hands-on engineering labs progressing from single-binary derivations to custom NixOS distributions, bare-metal provisioning, and fleet-scale build infrastructure. Each project produces runnable Nix expressions verified with `nix build`, `nix flake check`, and VM or hardware tests.

## Project roadmap

| Project | Focus | Key Nix primitives |
| :--- | :--- | :--- |
| [Project 1 — Hello CLI](01-derivation-hello-cli.md) | Compiled C binary packaging | `stdenv.mkDerivation`, `callPackage`, `strictDeps`, `meta.mainProgram` |
| [Project 2 — Script tool](02-derivation-script-tool.md) | Runtime dependency isolation | `makeWrapper`, `lib.makeBinPath`, `writeShellApplication`, `shellcheck` |
| [Project 3 — Language package](03-derivation-language-package.md) | Ecosystem-specific builders | `buildGoModule`, `buildRustPackage`, `buildPythonApplication` |
| [Project 4 — Overlays and pins](04-overlay-pin-patch.md) | Modifying upstream packages | `final: prev:`, `overrideAttrs`, `fetchpatch`, flake input pinning |
| [Project 5 — Distro branding](05-distro-identity-branding.md) | Custom OS identity | `system.nixos.distroName`, `etc."os-release"`, `nix.registry` |
| [Project 6 — Custom ISO and themes](06-distro-iso-themes.md) | Bootable installer media | `nixos/modules/installer/cd-dvd/installation-cd-minimal.nix`, `squashfs` |
| [Project 7 — Complete distro product](07-distro-complete-product.md) | End-to-end appliance image | Custom profiles, first-boot setup, reproducible release artifacts |
| [Project 8 — Bare-metal provisioner](08-declarative-baremetal-fleet-provisioner.md) | Automated fleet rollouts | `disko`, `nixos-anywhere`, declarative network provisioning |
| [Project 9 — LinuxBoot and TPM](09-nixos-linuxboot-tpm-attestation-provisioner.md) | Measured boot and attestation | `systemd-boot` / UKI, `tpm2-tss`, Secure Boot signing |
| [Project 10 — Monorepo build farm](10-nixos-monorepo-build-farm-binary-cache.md) | Distributed builds and caching | Remote builders, `harmonia` / Attic, `nix-serve`, CI pipelines |
| [Project 11 — Edge fleet OTA updater](11-tamper-proof-edge-fleet-ota-updater.md) | Tamper-proof Rust OTA agent | Ed25519 manifest, `nix copy`, `switch-to-configuration` rollback |
| [Project 12 — HIL log replay pipeline](12-reproducible-hil-mission-log-replay-pipeline.md) | Deterministic telemetry replay | C++20 `hil-sim`, Protobuf, Parquet + DuckDB ETL, Rust replay CLI |

> [!TIP]
> For related multi-tenant cloud and CI infrastructure projects, see [Single-File Multi-Tenant NixOS with Terranix and OpenTofu](../12-iac-and-cloud/08-multi-tenant-terranix-opentofu-deployer.md) and [Automated Multi-Node NixOS VM Integration Test Harness](../10-cicd/09-multi-node-vm-integration-harness.md).

## Workspace conventions

Every project assumes a flake-enabled Nix installation (`experimental-features = nix-command flakes`) on Linux (`x86_64-linux` or `aarch64-linux`). Keep each project in its own directory with a self-contained `flake.nix`:

```bash
mkdir -p ~/nix-projects/project-01
cd ~/nix-projects/project-01
git init
```

> [!NOTE]
> Flakes only evaluate files tracked by Git (or explicit paths). When adding new source files such as `default.nix` or `src/main.c`, stage them with `git add` before running `nix build`, otherwise Nix will report `path ... does not exist`.

## Verification discipline

Treat every project as a reproducible build artifact rather than a one-off script:

- **Build purity**: Run `nix build .#default` and inspect `./result` to verify only intended binaries, libraries, and man pages are installed.
- **Runtime isolation**: Test executables under `env -i PATH=/bin ./result/bin/<tool>` to confirm no undeclared host dependencies leak into runtime execution.
- **Automated checks**: Wire `checks.${system}` in `flake.nix` so `nix flake check` validates builds, unit tests, and formatting in a single command.
