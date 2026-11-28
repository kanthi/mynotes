---
title: Intro
---

# Intro

Modern Linux distributions extend far beyond mutable `x86_64` package trees. Production edge gateways, cloud-native appliance fleets, multi-architecture silicon (`aarch64` and `riscv64`), regulated supply chains, and sandboxed Wayland desktops each solve a concrete operational failure mode of classic distributions. This part bridges the source-built capstone distribution from [Chapter 13](../13-capstone-project/01-defining-goals-and-components.md) and the functional NixOS model from [Chapter 14](../14-declarative-nixos-distribution/01-functional-store-and-generations.md) with today's industry-standard immutable, multi-architecture, verifiable, and Wayland-native architectures.

## Chapters in This Part

| Chapter | Focus | Core Technologies |
| :--- | :--- | :--- |
| [15.1 Immutable & Atomic Systems](01-immutable-atomic-ostree-bootc.md) | Atomic image upgrades, read-only rootfs, cryptographic block verification | `ostree`, `bootc`, OCI OS images, `systemd-sysupdate`, `dm-verity`, UKIs |
| [15.2 ARM64 & RISC-V Cross-Bootstrapping](02-arm64-and-riscv-cross-bootstrapping.md) | Multi-architecture toolchains, firmware interfaces, emulated validation | `aarch64`, `riscv64`, Device Tree (`.dtb`), U-Boot vs. UEFI/ACPI, QEMU |
| [15.3 Distro SBOMs & SLSA Provenance](03-distro-sboms-and-slsa-provenance.md) | Supply-chain transparency, build attestations, key rotation, determinism | SPDX, CycloneDX, SLSA v1.0, `cosign`/`gpg`, `SOURCE_DATE_EPOCH` |
| [15.4 Wayland, PipeWire & XDG Portals](04-wayland-pipewire-xdg-portals.md) | Modern minimal graphical stack without X11 or PulseAudio | `wlroots`/Sway, `seatd`/`logind`, PipeWire + WirePlumber, `xdg-desktop-portal` |

## Choosing the Right Architecture Track

| Distribution Goal | Start With | Key Trade-off |
| :--- | :--- | :--- |
| **Fleet Appliances & Edge Nodes** | [15.1 Immutable & Atomic Systems](01-immutable-atomic-ostree-bootc.md) | Sacrifices live `/usr` package edits for atomic A/B rollback and `dm-verity` integrity |
| **SBCs, Embedded Boards & Cloud ARM** | [15.2 ARM64 & RISC-V Cross-Bootstrapping](02-arm64-and-riscv-cross-bootstrapping.md) | Requires managing SoC Device Trees or SBBR/EBBR firmware alongside cross-compilers |
| **Enterprise / Regulated Releases** | [15.3 Distro SBOMs & SLSA Provenance](03-distro-sboms-and-slsa-provenance.md) | Adds build isolation and attestation metadata in exchange for verifiable provenance |
| **Lean Modern Desktop Workstation** | [15.4 Wayland, PipeWire & XDG Portals](04-wayland-pipewire-xdg-portals.md) | Drops Xorg legacy globals for isolated buffers, zero-copy screencasts, and portal permissions |

## Related Chapters

- [Filesystem Hierarchy Standard](../01-anatomy-of-a-linux-system/02-filesystem-hierarchy-standard.md) — usr-merge and read-only `/usr` foundations
- [Cross-Compilation of Packages](../07-package-build-pipeline/03-cross-compilation-of-packages.md) and [Reproducible Builds and Determinism](../07-package-build-pipeline/04-reproducible-builds-and-determinism.md) — per-package determinism primitives
- [Secure Boot and the Chain of Trust](../09-security-foundations/03-secure-boot-and-chain-of-trust.md) — Unified Kernel Images (`ukify`) and TPM 2.0 measured boot
- [Building a Minimal Desktop from Source Components](../08-desktop-environments/04-building-minimal-desktop-from-source.md) — compiling `wlroots` and Sway
