---
title: Documentation, Branding, and Publishing
---

# Documentation, Branding, and Publishing

Shipping a custom Linux distribution requires more than a bootable ISO. Every downstream tool—package managers, installers, telemetry agents, configuration management systems, and firmware updaters—identifies the operating system through standardized metadata files, while users rely on cryptographic verification chains to confirm that the image they downloaded matches the bits your build pipeline produced.

## System Identity and `/etc/os-release`

Modern Linux distributions identify themselves through `/usr/lib/os-release`, with `/etc/os-release` maintained as a relative symlink (`ln -sf ../usr/lib/os-release /etc/os-release`). Defining identity in `/usr/lib/os-release` ensures that stateless systems, image-based updates, and container rootfs exports retain OS metadata even when `/etc` is reset or overlaid.

The file uses shell-compatible `KEY=VALUE` pairs without arbitrary code execution. Values containing spaces or special characters must be double-quoted.

```ini
# /usr/lib/os-release
NAME="Kestrel Linux"
PRETTY_NAME="Kestrel Linux 2026.04 (Merlin)"
ID=kestrel
ID_LIKE="debian"
VERSION="2026.04 (Merlin)"
VERSION_ID="2026.04"
VERSION_CODENAME=merlin
BUILD_ID="20260415.1"
IMAGE_ID="kestrel-minimal-x86_64"
IMAGE_VERSION="2026.04.1"
ANSI_COLOR="0;36"
HOME_URL="https://kestrellinux.example.org/"
DOCUMENTATION_URL="https://docs.kestrellinux.example.org/"
SUPPORT_URL="https://kestrellinux.example.org/support"
BUG_REPORT_URL="https://bugs.kestrellinux.example.org/"
PRIVACY_POLICY_URL="https://kestrellinux.example.org/privacy"
LOGO=kestrel-logo
CPE_NAME="cpe:/o:kestrellinux:kestrel:2026.04"
DEFAULT_HOSTNAME="kestrel"
```

Key fields govern specific ecosystem behaviors:

| Field | Consumer | Purpose |
| :--- | :--- | :--- |
| `ID` | `systemd`, `calamares`, `ansible` | Lowercase alphanumeric identifier with no spaces; used in `/boot/efi/EFI/<ID>/` and conditional unit directives (`ConditionOS=`). |
| `ID_LIKE` | Package helpers, third-party installers | Space-separated list of closely related upstream distributions (`debian`, `fedora`, `arch`) for fallback compatibility checks. |
| `BUILD_ID` | Crash reporters, fleet telemetry | Unique identifier of the exact CI build or snapshot that generated the rootfs. |
| `IMAGE_ID` / `IMAGE_VERSION` | `systemd-sysupdate`, A/B updaters | Identifies the specific image artifact variant (`minimal`, `workstation`, `server`) independently of the base OS release. |
| `CPE_NAME` | Vulnerability scanners (`trivy`, `grype`) | Common Platform Enumeration URI used to match installed packages against CVE databases. |

> [!IMPORTANT]
> Never leave `ID=lfs` or the upstream base distro's `ID` unmodified if you distribute your own kernel or package repositories. Tools like `grub-install`, `os-prober`, and `fwupd` use `ID` to namespace EFI System Partition directories and firmware capsule paths.

### Console, Bootloader, and Plymouth Branding

Consistent branding spans from firmware handoff to the login prompt:

1. **Login banners**: `/etc/issue` (local TTYs) and `/etc/issue.net` (network logins) support escape sequences such as `\n` (nodename), `\r` (kernel release), and `\l` (TTY line). Keep `/etc/motd` concise or generate dynamic status lines via `/etc/update-motd.d/` scripts.
2. **Bootloader entries**: In [Bootloader Configuration](06-bootloader-configuration.md), set `GRUB_DISTRIBUTOR="Kestrel Linux"` in `/etc/default/grub` or configure `title Kestrel Linux 2026.04` in systemd-boot loader entries (`/boot/loader/entries/*.conf`).
3. **Graphical boot splash (Plymouth)**: Place custom vector/PNG assets and a `.plymouth` / `.script` theme under `/usr/share/plymouth/themes/kestrel/`, set it as default with `plymouth-set-default-theme -R kestrel`, and rebuild the initramfs so the splash assets are embedded before the root filesystem mounts.

```bash
# Verify os-release syntax and branding assets inside the target rootfs
systemd-analyze --root=/mnt/target verify /usr/lib/os-release 2>/dev/null || true
grep -E '^(NAME|ID|VERSION_ID|BUILD_ID)=' /mnt/target/etc/os-release
test -L /mnt/target/etc/os-release && echo "Symlink OK"
```

## Release Documentation and Change Logs

Users and downstream integrators need deterministic documentation alongside every release artifact. Ship a minimal, machine-readable and human-readable documentation set at the root of your release repository and inside `/usr/share/doc/<distro-id>/`:

- **`RELEASE_NOTES.md`**: Highlights new kernel versions, toolchain upgrades (GCC/LLVM, glibc/musl), breaking configuration changes, known hardware errata, and upgrade paths from the previous release.
- **`CHANGELOG.md`**: Structured chronological record following Keep a Changelog conventions (`Added`, `Changed`, `Deprecated`, `Removed`, `Fixed`, `Security`), referencing exact package versions and CVE identifiers.
- **`MANIFEST.txt` and SBOM**: Exact list of installed packages, versions, and source commits, plus a Software Bill of Materials (SPDX or CycloneDX JSON) as detailed in [Distro SBOMs and SLSA Provenance](../15-modern-immutable-and-multiarch/03-distro-sboms-and-slsa-provenance.md).
- **`CHECKSUMS` and signatures**: Cryptographic digests and detached signatures covering every downloadable file.

## Cryptographic Release Signing and Trust Chain

Hosting `SHA256SUMS` on the same web server or mirror as the ISO image does not protect against a compromised mirror or CDN: an attacker who can replace `kestrel-2026.04-x86_64.iso` can also replace `SHA256SUMS`. Integrity requires a detached cryptographic signature created by a release signing key whose fingerprint the user obtains through an independent, out-of-band channel.

![The release trust chain showing an out-of-band fingerprint authenticating a release signing key, which verifies the signature on SHA256SUMS, which in turn verifies the ISO image checksum.](../../images/diagram-concept-release-trust-chain.svg)

### OpenPGP Release Signing Workflow

Production distributions keep the primary certification key offline (for example, on a hardware security token or air-gapped machine) and use a time-bounded signing subkey in the release environment. Using Sequoia-PGP (`sq`) or GnuPG (`gpg`), generate a checksum manifest and sign it:

```bash
#!/usr/bin/env bash
set -euo pipefail

RELEASE_DIR="dist/2026.04"
KEY_ID="${RELEASE_GPG_KEY_ID:?Set RELEASE_GPG_KEY_ID}"

cd "${RELEASE_DIR}"

# Generate SHA-256 digests for all release artifacts
sha256sum kestrel-*.iso kestrel-*.tar.zst kestrel-*.spdx.json > SHA256SUMS

# Create an armored detached signature (compatible with gpg --verify and sq verify)
gpg --batch --yes --armor --detach-sign \
    --local-user "${KEY_ID}" \
    --output SHA256SUMS.asc \
    SHA256SUMS

# Export the public key in minimal binary/armored form for distribution
gpg --armor --export "${KEY_ID}" > KEYS.asc
```

> [!WARNING]
> Never store an unencrypted signing key in CI environment variables without hardware-backed protection or short-lived OIDC credentials. If a CI runner is compromised, an attacker with the long-lived private key can mint valid signatures for malicious ISOs until the key is revoked.

### Modern Sigstore and Minisign Verification

Alongside OpenPGP—which remains standard for `apt`, `dnf`, and `pacman`—2025–2026 release pipelines commonly attach Sigstore (`cosign`) bundles or `minisign` signatures. `cosign` eliminates long-lived signing keys in CI by binding ephemeral keys to OIDC workload identities (GitHub Actions, GitLab CI) and recording the signature in the Rekor transparency log:

```bash
# Sign SHA256SUMS using Sigstore keyless OIDC in CI
cosign sign-blob \
  --yes \
  --bundle SHA256SUMS.sigstore.json \
  SHA256SUMS

# End-user verification against the exact CI workflow identity
cosign verify-blob \
  --bundle SHA256SUMS.sigstore.json \
  --certificate-identity "https://github.com/kestrellinux/build/.github/workflows/release.yml@refs/tags/v2026.04" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  SHA256SUMS

# Verify the ISO matches the signed manifest
sha256sum --check --ignore-missing SHA256SUMS
```

### End-User Verification Instructions

Publish the verification commands directly on your download page alongside the primary key fingerprint (and publish that same fingerprint in DNS TXT records, social profiles, or release announcements):

```bash
# 1. Import the release key and verify its fingerprint matches out-of-band records
gpg --import KEYS.asc
gpg --fingerprint "security@kestrellinux.example.org"

# 2. Verify the detached signature on SHA256SUMS
gpg --verify SHA256SUMS.asc SHA256SUMS

# 3. Verify the downloaded ISO against SHA256SUMS
sha256sum -c SHA256SUMS --ignore-missing
```

## Publishing Artifacts and Mirror Layout

Structure your release storage with immutable, versioned paths so automated downloaders, `zsync` delta updaters, and container/VM image pullers never encounter half-uploaded files:

```text
releases/
└── 2026.04/
    ├── x86_64/
    │   ├── kestrel-2026.04-minimal-x86_64.iso
    │   ├── kestrel-2026.04-minimal-x86_64.iso.zsync
    │   ├── kestrel-2026.04-rootfs-x86_64.tar.zst
    │   └── kestrel-2026.04-x86_64.spdx.json
    ├── aarch64/
    │   └── kestrel-2026.04-minimal-aarch64.iso
    ├── KEYS.asc
    ├── RELEASE_NOTES.md
    ├── SHA256SUMS
    ├── SHA256SUMS.asc
    └── SHA256SUMS.sigstore.json
```

### Publishing to OCI Registries and GitHub Releases

In addition to HTTP mirrors and BitTorrent/Metalink, publishing rootfs tarballs and bootable disk images as OCI artifacts with `oras` allows Kubernetes, Podman, and `bootc` workflows to pull OS images through existing container mirrors:

```bash
# Push rootfs and ISO artifacts to an OCI registry with explicit media types
oras push ghcr.io/kestrellinux/kestrel:2026.04-x86_64 \
  --artifact-type application/vnd.kestrellinux.release.v1 \
  kestrel-2026.04-minimal-x86_64.iso:application/x-iso9660-image \
  kestrel-2026.04-rootfs-x86_64.tar.zst:application/zstd \
  SHA256SUMS:text/plain \
  SHA256SUMS.sigstore.json:application/vnd.dev.sigstore.bundle.v0.3+json
```

### Automated Post-Publish Smoke Check

Run a verification script from a clean network namespace after every release upload to confirm that mirrors serve valid headers, signatures verify, and `os-release` inside the published ISO matches the release tag:

```bash
#!/usr/bin/env bash
set -euo pipefail

BASE_URL="https://mirrors.kestrellinux.example.org/releases/2026.04"
TMPDIR="$(mktemp -d)"
trap 'rm -rf "$TMPDIR"' EXIT

curl -fsSL "${BASE_URL}/KEYS.asc" -o "${TMPDIR}/KEYS.asc"
curl -fsSL "${BASE_URL}/SHA256SUMS" -o "${TMPDIR}/SHA256SUMS"
curl -fsSL "${BASE_URL}/SHA256SUMS.asc" -o "${TMPDIR}/SHA256SUMS.asc"

GNUPGHOME="${TMPDIR}/gnupg"
mkdir -p "${GNUPGHOME}" && chmod 700 "${GNUPGHOME}"
export GNUPGHOME

gpg --batch --import "${TMPDIR}/KEYS.asc"
gpg --batch --verify "${TMPDIR}/SHA256SUMS.asc" "${TMPDIR}/SHA256SUMS"
echo "Published manifest signature verified."
```
