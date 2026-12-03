---
title: Intro
---

# Intro

Modern Linux distributions increasingly treat the operating system as an immutable, cryptographically verifiable artifact rather than a mutable collection of files updated in place. Production fleets in 2025–2026 combine atomic image-based delivery (`OSTree`, `bootc`, `systemd-sysupdate`), multi-architecture cross-bootstrapping (`aarch64` and `riscv64`), automated supply-chain attestations (SBOMs and SLSA v1.0 provenance), and a privilege-isolated desktop stack built on Wayland, PipeWire, and XDG portals.

> [!NOTE]
> The technologies in this part complement both traditional package-based distributions and declarative NixOS builds. You can adopt `bootc` or `systemd-sysupdate` for atomic delivery, `SOURCE_DATE_EPOCH` with SPDX/SLSA for supply-chain integrity, and `seatd` + PipeWire for minimal graphical appliances independently.

## Chapters in This Part

| Chapter | Focus | Key Technologies |
| :--- | :--- | :--- |
| [Immutable & Atomic Distributions](01-immutable-atomic-ostree-bootc.md) | Atomic OS delivery, A/B slots, read-only `/usr`, and `/etc` state merging | `OSTree`, `composefs`, `bootc`, `systemd-sysupdate`, `dm-verity` |
| [ARM64 and RISC-V Cross-Bootstrapping](02-arm64-and-riscv-cross-bootstrapping.md) | Cross-toolchains, sysroots, firmware contracts, and QEMU validation | `aarch64`, `riscv64`, U-Boot, OpenSBI, Device Tree, UEFI/ACPI |
| [Distribution SBOMs, SLSA Provenance, and Signing Key Lifecycle](03-distro-sboms-and-slsa-provenance.md) | Bit-for-bit determinism, dependency inventories, and verifiable attestations | `SOURCE_DATE_EPOCH`, `diffoscope`, SPDX, CycloneDX, SLSA v1.0, Sigstore |
| [Wayland, PipeWire, and XDG Portals](04-wayland-pipewire-xdg-portals.md) | Rootless compositing, hardware privilege brokering, and sandboxed media | Wayland, DRM/KMS, `seatd`, `systemd-logind`, PipeWire, WirePlumber |

## Choosing an Atomic Update Architecture

Selecting an immutable update mechanism depends on whether your target systems favor OCI container workflows, content-addressed filesystem trees, or strict A/B partition verification:

| Criterion | `OSTree` + `composefs` | `bootc` (OCI Images) | `systemd-sysupdate` (A/B Partitions) |
| :--- | :--- | :--- | :--- |
| **Distribution Format** | OSTree commit repository | Standard OCI container registry | Raw GPT partition images + UKI |
| **Update Granularity** | File-level static deltas | OCI layer deltas | Block-level partition / compressed image |
| **Local Customization** | 3-way `/etc` merge + layering | Containerfile (`FROM ...`) derivations | Stateless `/etc` (`tmpfiles.d`, `sysusers.d`) + sysexts |
| **Root-of-Trust** | GPG/Ed25519 + `fs-verity` | `cosign`/Sigstore + `fs-verity` | `dm-verity` Merkle root + Secure Boot UKI + TPM2 |
| **Primary Use Case** | Edge appliances, IoT, Fedora Silverblue | Cloud-native servers, GitOps OS fleets | Embedded devices, confidential computing VMs |

## End-to-End Verification Checklist

Before shipping a modern multi-arch, immutable distribution image, validate all four pillars locally:

```bash
# 1. Verify cross-compiled ELF target architecture and dynamic linker
file /opt/sysroot/riscv64/bin/busybox

# 2. Confirm deterministic build outputs across two clean workspaces
diffoscope /tmp/build-a/rootfs.tar.zst /tmp/build-b/rootfs.tar.zst

# 3. Inspect OCI/bootc image signature and SBOM attestation (if published)
cosign verify --key cosign.pub ghcr.io/example/my-distro:latest

# 4. Boot-test the target disk image under QEMU (ARM64 UEFI example)
qemu-system-aarch64 \
    -machine virt -cpu cortex-a72 -m 2048 -nographic \
    -bios /usr/share/AAVMF/AAVMF_CODE.fd \
    -drive file=my-distro-arm64.raw,format=raw,if=virtio
```

### Integration Failure Modes

- **Mutable `/var` drift across atomic rollbacks**: Rolling back `/usr` to an earlier deployment does not downgrade database schemas or state files stored in `/var`. Version data migrations in systemd service units and keep `/var` forward-compatible.
- **Unverified firmware/kernel handoff on `aarch64`/`riscv64`**: A valid cross-compiled userland still fails to boot if the kernel lacks the board's Device Tree blob (`.dtb`) or `virtio`/`nvme` drivers built in (`=y`) rather than as unbundled modules.
- **Non-deterministic SBOM timestamps or unpinned build paths**: Generating an SPDX or CycloneDX document after the build without pinning `SOURCE_DATE_EPOCH` and stripping `-ffile-prefix-map` breaks reproducibility checks even when compiled binaries match.
