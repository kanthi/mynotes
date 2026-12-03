---
title: 'Distribution SBOMs, SLSA Provenance, and Signing Key Lifecycle'
---

# Distribution SBOMs, SLSA Provenance, and Signing Key Lifecycle

A distribution binary is only as trustworthy as the verifiable chain connecting upstream source tarballs to the bits executed on target hardware. Modern supply-chain security replaces implicit trust in build servers with three interlocking mechanisms: **bit-for-bit reproducible builds**, **machine-readable Software Bills of Materials (SBOMs)**, and **cryptographically signed SLSA v1.0 provenance** backed by rotatable signing keys.

![Distribution supply-chain pipeline combining SOURCE_DATE_EPOCH deterministic builds, SPDX and CycloneDX SBOM generation, SLSA v1.0 provenance attestations, and overlapping key rotation verification](../../images/diagram-sbom-slsa-provenance.svg)

## Deterministic Builds as the Verification Foundation

If two builds of the exact same source commit produce different SHA-256 digests, neither an SBOM nor a provenance attestation can prove that a binary is free of injected backdoors. Determinism requires eliminating four common sources of non-reproducibility:

1. **Timestamps**: Set `SOURCE_DATE_EPOCH` to the Git commit timestamp. Compilers (`gcc`, `clang`), archivers (`ar`, `tar`), and compression tools (`gzip -n`, `zstd`) honor this environment variable instead of reading wall-clock time.
2. **Build Directory Paths**: Remap temporary build paths embedded in DWARF debug symbols and `__FILE__` macros using `-ffile-prefix-map=${PWD}=/build/src`.
3. **Filesystem Ordering**: `readdir()` order varies across filesystems and runs. Always pass `--sort=name` and `--numeric-owner` when creating tarballs or package archives.
4. **Embedded Archive Metadata**: Normalize `.a` static archives, `.jar`/`.zip` timestamps, and `py_compile` headers with `strip-nondeterminism`.

```bash
export SOURCE_DATE_EPOCH=$(git log -1 --pretty=%ct)
export CFLAGS="-O2 -ffile-prefix-map=${PWD}=/usr/src/pkg"
export CXXFLAGS="${CFLAGS}"

# Build and pack a deterministic tarball
make -j"$(nproc)"
make DESTDIR="${PWD}/pkgroot" install

tar --sort=name \
    --mtime="@${SOURCE_DATE_EPOCH}" \
    --owner=0 --group=0 --numeric-owner \
    -cf - -C pkgroot . | zstd -19 -T0 > pkg-1.2.0.tar.zst
```

Verify determinism by building in a second directory path (`/tmp/build-b`) and comparing outputs with `diffoscope`:

```bash
diffoscope /tmp/build-a/pkg-1.2.0.tar.zst /tmp/build-b/pkg-1.2.0.tar.zst
```

## Distribution-Level SBOMs: SPDX and CycloneDX

An SBOM inventories every software component, version, license, and dependency relationship shipped inside a package or root filesystem image. Distributions standardize on two formats:

| Feature | SPDX (ISO/IEC 5962, v2.3 / v3.0) | CycloneDX (OWASP, v1.5 / v1.6) |
| :--- | :--- | :--- |
| **Primary Strength** | License compliance, legal & distro-level auditing | Vulnerability management, VEX, cryptographic/ML BOMs |
| **Package Identifier** | Package URL (`purl`) + CPE | Package URL (`purl`) + CPE + `bom-ref` |
| **Distro Adoption** | Linux kernel, Yocto/OpenEmbedded, Debian/Ubuntu | Container registries, OCI `bootc` images, Chainguard/Wolfi |

Every component entry should carry a canonical **Package URL (`purl`)** such as `pkg:deb/debian/openssl@3.0.13-1~deb12u1?arch=amd64` or `pkg:oci/edge-os@sha256:9f86d081...?repository_url=ghcr.io/org/edge-os`.

Generate an SPDX JSON SBOM directly from a rootfs directory or OCI image using `syft`:

```bash
# Generate an SPDX 2.3 JSON SBOM for a built OCI bootable image
syft ghcr.io/org/edge-os:2026.04 -o spdx-json=edge-os-2026.04.spdx.json

# Generate a CycloneDX 1.5 JSON SBOM from an unpacked target rootfs
syft dir:/opt/rootfs/arm64 -o cyclonedx-json=rootfs-arm64.cdx.json
```

> [!WARNING]
> Generating an SBOM *only* from the final stripped rootfs misses statically linked dependencies (Go modules, Rust crates, vendored C libraries) if debug/build metadata was stripped or `go.mod`/`Cargo.lock` was excluded. Generate per-package SBOMs during the build stage while lockfiles and symbol tables are intact, then aggregate them into the final image SBOM.

## SLSA v1.0 Provenance Attestations

While an SBOM describes *what* is inside an artifact, **SLSA (Supply-chain Levels for Software Artifacts) v1.0 Provenance** describes *how, where, and from what inputs* it was built. SLSA v1.0 wraps provenance inside an `in-toto` Statement:

```json
{
  "_type": "https://in-toto.io/Statement/v1",
  "subject": [
    {
      "name": "ghcr.io/org/edge-os",
      "digest": { "sha256": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08" }
    }
  ],
  "predicateType": "https://slsa.dev/provenance/v1",
  "predicate": {
    "buildDefinition": {
      "buildType": "https://slsa.dev/container-based-build/v1",
      "externalParameters": {
        "source": "https://github.com/org/edge-os.git",
        "ref": "refs/tags/v2026.04"
      },
      "resolvedDependencies": [
        {
          "uri": "git+https://github.com/org/edge-os.git@refs/tags/v2026.04",
          "digest": { "gitCommit": "a1b2c3d4e5f6789012345678901234567890abcd" }
        }
      ]
    },
    "runDetails": {
      "builder": {
        "id": "https://github.com/org/builders/actions/runs/987654321"
      }
    }
  }
}
```

### Signing and Verifying Attestations with `cosign`

Attach the SBOM and SLSA provenance to an OCI artifact using Sigstore `cosign` (either keyless OIDC with Fulcio/Rekor transparency logs, or a KMS-backed key for air-gapped environments):

```bash
IMAGE="ghcr.io/org/edge-os@sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"

# Attach and sign the SLSA provenance predicate
cosign attest --predicate provenance.json --type slsaprovenance1 "$IMAGE"

# Attach and sign the SPDX SBOM
cosign attest --predicate edge-os-2026.04.spdx.json --type spdxjson "$IMAGE"

# Verify provenance on a deployment runner before promoting to production
cosign verify-attestation \
  --type slsaprovenance1 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp '^https://github\.com/org/edge-os/\.github/workflows/release\.yml@refs/tags/v' \
  "$IMAGE"
```

## Signing Key Lifecycle and Overlapping Rotation

Static, long-lived signing keys turn any CI compromise into a catastrophic fleet-wide trust failure. Production distributions separate keys by blast radius and enforce overlapping rotation:

1. **Offline Root Key**: Stored in an HSM or air-gapped smartcard. Used *only* to sign intermediate/release subkeys or TUF root metadata (`root.json`). Never mounted in CI.
2. **Online Release Subkeys (Time-Bounded)**: Valid for 6–12 months, stored in cloud KMS or isolated signing enclaves, used to sign package repositories (`Release.gpg`, `repomd.xml.asc`) and OCI images.
3. **Overlapping Key Rotation**: Never perform a "flag-day" swap where key `N` is revoked on the same day key `N+1` starts signing. Instead:
   - **Phase 1 (Pre-distribution)**: Ship public key `N+1` in a keyring package update signed by key `N` weeks or months ahead of rotation.
   - **Phase 2 (Dual-signing / Grace Window)**: Sign new releases with key `N+1` while keeping key `N` trusted on clients so delayed or offline nodes can still upgrade through the transition.
   - **Phase 3 (Decommission)**: Remove key `N` from the keyring only after telemetry confirms the fleet has converged past the transition release.

> [!IMPORTANT]
> For edge devices that may remain offline for months, **never** expire a keyring trust anchor before a node has a verified path to fetch key `N+1`. If a key expires while a device is offline, package managers (`apt`, `dnf`, `apk`) will refuse to verify the keyring update itself, requiring manual out-of-band intervention.

## Failure-Mode Analysis

- **Hidden Non-Determinism from Kernel/CPU Probing**: Build scripts that run `uname -m`, probe `nproc` into generated headers, or embed `$(date)` in `os-release` break bit-for-bit reproducibility even when `SOURCE_DATE_EPOCH` is set. Run two-path builds in isolated containers with different hostnames and kernel versions to catch leaks early.
- **Unpinned Base Images in `Containerfile`**: Writing `FROM quay.io/fedora/fedora-bootc:41` without an immutable `@sha256:...` digest means rebuilding the exact same Git commit tomorrow produces a different OS image and invalidates SLSA `resolvedDependencies` guarantees. Always pin base images by digest.
- **Keyless OIDC / Rekor Outages Blocking Air-Gapped Releases**: Public Sigstore instances (`fulcio.sigstore.dev`, `rekor.sigstore.dev`) require outbound internet access and leak workflow metadata into public transparency logs. Enterprise and air-gapped distributions should deploy private Sigstore instances or use hardware-backed KMS keys (`cosign sign --key awskms:///...`).
- **Missing Revocation Strategy**: Shipping a compromised subkey without a CRL, OCSP, or TUF root-version bump leaves clients trusting malicious signatures until expiration. Test key revocation and emergency rotation in staging before an incident occurs.

## Related Chapters

- [Package Build Pipeline: Specifying Sources and Patches](../07-package-build-pipeline/01-specifying-sources-and-patches.md)
- [Immutable & Atomic Distributions: OSTree, bootc, and systemd-sysupdate](01-immutable-atomic-ostree-bootc.md)
- [Troubleshooting Repository Package Managers](../06-package-management/06-troubleshooting-repository-package-managers.md)
