---
title: References
---

# References

Distribution engineering relies on primary specifications, upstream toolchain documentation, and verifiable source archives rather than secondary blog posts. Every external dependency introduced into a build graph—from kernel headers to container base images—must be traceable to an authoritative specification and cryptographically verified before entering a build chroot or CI runner.

## Primary Specifications and Standards

These standards define the binary, filesystem, boot, and supply-chain contracts that keep userland, kernel, and firmware interoperable.

| Domain | Specification | Scope |
| :--- | :--- | :--- |
| **ABI & Binary Format** | System V ABI (x86-64, AArch64, RISC-V psABI) | Calling conventions, ELF sections, dynamic linking, stack alignment |
| **POSIX & Shell** | POSIX.1-2024 (IEEE Std 1003.1-2024) | Standard C APIs, shell semantics, utility exit codes |
| **Filesystem Layout** | FHS 3.0 & UAPI `/usr`-Merge Specification | `/usr`, `/etc`, `/var`, `/run` separation and read-only `/usr` invariants |
| **Boot & Partitioning** | UAPI Boot Loader Specification (BLS), Discoverable Partitions (DPS), UKI Spec | Standardized drop-in boot entries, GPT type UUIDs, Unified Kernel Images |
| **Firmware & Security** | UEFI 2.10+ & TCG PC Client Platform TPM Profile (TPM 2.0) | Secure Boot key hierarchy (`PK`, `KEK`, `db`, `dbx`) and PCR allocations |
| **Reproducibility** | Reproducible Builds (`SOURCE_DATE_EPOCH` 1.1) | Deterministic timestamps, build-path normalization, `.buildinfo` |
| **Supply Chain** | SLSA v1.0+, SPDX 3.0, CycloneDX 1.6 | Provenance attestations, SBOM schemas, vulnerability tracking |

## Core Upstream Projects and Toolchains

### Kernel, C Libraries, and Compilers

- **Linux Kernel (`kernel.org`)**: Upstream kernel source, `Documentation/admin-guide/`, `Documentation/filesystems/`, and `make headers_install` UAPI exports.
- **GNU Toolchain (`gcc.gnu.org`, `sourceware.org/binutils`, `sourceware.org/glibc`)**: GCC, GNU Binutils (`ld`, `as`, `objcopy`, `readelf`), and the GNU C Library (`glibc`).
- **LLVM / Clang (`llvm.org`)**: `clang`, `lld`, `lldb`, and `compiler-rt` for multi-target cross-compilation and ThinLTO builds.
- **musl libc (`musl.libc.org`)**: Lightweight, static-linking-friendly C standard library for minimal and container-native distributions.

### Boot, Init, and Image Assembly

- **systemd (`systemd.io`)**: PID 1 service manager, `systemd-boot`, `ukify`, `systemd-repart`, `systemd-sysupdate`, `systemd-cryptenroll`, and `systemd-nspawn`.
- **bootc & OSTree (`containers/bootc`, `ostreedev/ostree`)**: Transactional, OCI-layered operating system deployment and atomic A/B root management.
- **GRUB 2 (`gnu.org/software/grub`)**: Multi-architecture bootloader for legacy BIOS and UEFI systems.
- **Filesystem & ISO Tooling**: `xorriso` (hybrid ISO 9660 / El Torito image creation), `squashfs-tools`, and `erofs-utils` (read-only compressed root images).

### Distribution Reference Implementations

- **Linux From Scratch (LFS / BLFS)**: Step-by-step source-bootstrap reference covering two-pass cross-toolchain construction.
- **Buildroot & Yocto Project / OpenEmbedded**: Deterministic embedded and appliance rootfs generators.
- **Debian Policy Manual & `dpkg`/`apt`**: Authoritative reference for `.deb` maintainer scripts, multiarch paths, and archive metadata.
- **Alpine Linux (`aports` / `apk-tools`)**: Production musl + BusyBox/OpenRC packaging conventions.
- **Nix & Nixpkgs**: Purely functional package and OS composition ([declarative NixOS builds](../14-declarative-nixos-distribution/01-functional-store-and-generations.md)).

## Verifying Upstream Tarballs, Signatures, and Mirrors

Never fetch upstream tarballs by version tag alone without cryptographic verification. GitHub/GitLab auto-generated source archives can change compression headers or timestamps silently, breaking checksums and [reproducible builds](../07-package-build-pipeline/04-reproducible-builds-and-determinism.md). Prefer signed release tarballs accompanied by detached OpenPGP signatures (`.asc` or `.sig`) or Sigstore bundles, verified against a pinned repository keyring.

```yaml
# sources.yml: pinned upstream source manifest for a custom distro build
sources:
  - name: linux
    version: "6.12.1"
    url: "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.12.1.tar.xz"
    sig_url: "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.12.1.tar.sign"
    sha256: "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    keyring: "keyrings/kernel-org.kbx"
```

The following verification script validates both the SHA-256 digest and the detached OpenPGP signature against a dedicated, pinned keyring (`gpgv`) rather than trusting a mutable user keyring or live keyserver:

```bash
#!/usr/bin/env bash
set -euo pipefail

TARBALL="${1:?Usage: $0 <tarball.tar.xz> <tarball.tar.sign> <expected_sha256> <keyring.kbx>}"
SIGNATURE="${2:?Missing signature path}"
EXPECTED_SHA256="${3:?Missing expected SHA-256}"
KEYRING="${4:?Missing pinned keyring path}"

# 1. Verify cryptographic digest of the compressed archive
ACTUAL_SHA256=$(sha256sum "$TARBALL" | awk '{print $1}')
if [ "$ACTUAL_SHA256" != "$EXPECTED_SHA256" ]; then
    echo "ERROR: SHA-256 mismatch for ${TARBALL}" >&2
    echo "  Expected: ${EXPECTED_SHA256}" >&2
    echo "  Actual:   ${ACTUAL_SHA256}" >&2
    exit 1
fi

# 2. Verify detached signature (kernel.org signs the uncompressed .tar stream)
if [[ "$TARBALL" == *.tar.xz && "$SIGNATURE" == *.tar.sign ]]; then
    xz -dc "$TARBALL" | gpgv --keyring "$KEYRING" "$SIGNATURE" -
else
    gpgv --keyring "$KEYRING" "$SIGNATURE" "$TARBALL"
fi

echo "Verified ${TARBALL} (SHA-256 + OpenPGP signature OK)."
```

> [!WARNING]
> Always use `gpgv` with a committed keyring file inside your distribution repository instead of `gpg --verify` against `~/.gnupg`. A build runner's default keyring may contain untrusted or expired keys, and `gpg --verify` exits `0` even if the signing key is not explicitly trusted for that package.

## Failure Modes in Upstream Source Management

1. **Floating Git Tags and Re-Generated Archives**: Upstreams occasionally force-push tags or alter archive generation tooling. Pin exact Git commit SHAs alongside release-artifact SHA-256 hashes, and mirror verified tarballs into an internal content-addressed lookaside cache.
2. **Unchecked Key Rotation**: Maintainer PGP keys expire or rotate across major releases. Track key transitions explicitly in Git commits with out-of-band fingerprint verification rather than enabling `--auto-key-retrieve` in CI.
3. **Host Tooling Leaks During Extraction**: Extracting untrusted tarballs as `root` with `tar --same-owner` or without `--no-same-permissions` can plant setuid binaries or overwrite host symlinks via path traversal. Always unpack sources as an unprivileged build user inside an isolated [container or `systemd-nspawn` environment](../11-automation-cicd-build-infrastructure/01-containers-and-nspawn-build-environments.md).

## Technical Reading and Community Channels

- **LWN.net (`lwn.net`)**: Deep-dive coverage of Linux kernel subsystems, `systemd`, packaging ecosystems, and security mitigations.
- **Arch Wiki (`wiki.archlinux.org`)**: Comprehensive practical documentation on UEFI, `dm-crypt`, `mkinitcpio`, Wayland, and packaging guidelines.
- **UAPI Group (`uapi-group.org`)**: Specifications for modern Linux boot, partitioning, and system extension (`sysext`) standards.
- **OpenSSF & CII Best Practices (`bestpractices.dev`)**: Guidelines for reproducible builds, SBOM generation, and vulnerability disclosure in open-source distributions.

> [!NOTE]
> When citing upstream specifications in distribution bug trackers or release notes, record the exact specification version and commit date (for example, *UAPI UKI Spec, 2025*) so downstream maintainers can reproduce your compliance assumptions years later.
