---
title: Repository Structure and Metadata
---

# Repository Structure and Metadata

A package repository decouples immutable package artifacts from mutable, cryptographically signed index metadata. Rather than downloading hundreds of individual `.deb`, `.rpm`, or `.apk` headers to resolve dependencies, a package manager fetches a compact signed index, verifies its authenticity against pinned public keys, solves the dependency graph locally (see [Dependency Resolution Algorithms](03-dependency-resolution-algorithms.md)), and then fetches only the required package archives—verifying each archive's cryptographic hash against the signed index before extraction.

## Repository Architecture Across Ecosystems

Every major Linux package manager follows the same two-tier structure—a signed root manifest referencing compressed package indexes, which in turn list per-package checksums—but the exact directory layouts and signature models differ.

### APT (Debian and Ubuntu)

An APT repository splits metadata (`dists/`) from package archives (`pool/`), allowing multiple releases (`bookworm`, `trixie`, `noble`) to share identical `.deb` files without duplication:

```text
repo/
├── dists/
│   └── trixie/
│       ├── InRelease                 # Clearsigned PGP manifest (hashes of all index files)
│       ├── Release                   # Unsigned manifest (paired with Release.gpg)
│       ├── Release.gpg               # Detached PGP signature of Release
│       └── main/
│           └── binary-amd64/
│               ├── Packages.xz       # Package metadata stanzas + SHA256 of .deb files
│               ├── Release           # Component architecture metadata
│               └── by-hash/
│                   └── SHA256/
│                       └── <sha256>  # Immutable content-addressed copy of Packages.xz
└── pool/
    └── main/
        └── c/
            └── curl/
                └── curl_8.11.0-1_amd64.deb
```

Key properties of the APT layout:

- **Trust chain**: `apt` verifies `InRelease` (or `Release` + `Release.gpg`) against keys in `/etc/apt/trusted.gpg.d/` or `Signed-By:` keyrings in `/etc/apt/sources.list.d/*.sources` (DEP-822 format). `InRelease` contains SHA-256 digests of `main/binary-amd64/Packages.xz`, and `Packages.xz` contains the `SHA256:` field of every `.deb` in `pool/`.
- **Anti-rollback**: `InRelease` includes `Date:` and `Valid-Until:` timestamps; `apt` rejects expired manifests to prevent freeze attacks where a malicious mirror serves stale, vulnerable packages.
- **`Acquire-By-Hash`**: When `Acquire-By-Hash: yes` is set in `InRelease`, `apt` fetches `by-hash/SHA256/<digest>` instead of the mutable `Packages.xz` path, eliminating race conditions during mirror updates.

### RPM / DNF (`repomd`)

RPM repositories place metadata inside a `repodata/` directory alongside `Packages/` (or flat `.rpm` files):

```text
repo/
├── repodata/
│   ├── repomd.xml                    # XML root manifest listing metadata files and SHA-256 hashes
│   ├── repomd.xml.asc                # Detached PGP signature of repomd.xml
│   ├── <hash>-primary.xml.zst        # Package names, EVR, Provides/Requires, checksums, locations
│   ├── <hash>-filelists.xml.zst      # Every file path owned by every package (large)
│   ├── <hash>-other.xml.zst          # Changelogs
│   └── <hash>-updateinfo.xml.zst     # Security advisories (RHSA/CVE mappings)
└── Packages/
    └── c/
        └── curl-8.11.0-1.fc41.x86_64.rpm
```

Key properties of `repomd`:

- **Content-hashed filenames**: Every metadata file (`<sha256>-primary.xml.zst`) includes its own digest in its filename, making CDN caching trivial and preventing stale reads when `repomd.xml` updates.
- **Dual signature model**: DNF verifies `repomd.xml.asc` (`repo_gpgcheck=1`) for index authenticity *and* verifies the PGP signature embedded inside each `.rpm` header (`gpgcheck=1`).
- **`filelists` metadata bloat**: In large repositories like Fedora, `filelists.xml.zst` can exceed hundreds of megabytes. DNF5 (2024–2026 default in Fedora) defers downloading `filelists` unless a query explicitly requests a file-path dependency outside standard `/bin`, `/sbin`, `/usr/bin`, `/etc` prefixes.

### Pacman (Arch Linux)

Pacman keeps repository metadata in a single compressed tar archive named after the repository (such as `core.db` or `extra.db`):

```text
core/os/x86_64/
├── core.db -> core.db.tar.zst        # Symlink to database archive
├── core.db.tar.zst                   # Tar of <pkgname>-<pkgver>/desc metadata directories
├── core.db.tar.zst.sig               # Detached PGP signature
├── core.files -> core.files.tar.zst  # Optional file-list database for `pacman -F`
├── curl-8.11.0-1-x86_64.pkg.tar.zst
└── curl-8.11.0-1-x86_64.pkg.tar.zst.sig
```

Inside `core.db.tar.zst`, each package has a directory `<pkgname>-<pkgver>/desc` containing `%FILENAME%`, `%NAME%`, `%VERSION%`, `%SHA256SUM%`, `%PGPSIG%`, and `%DEPENDS%`.

### APK (Alpine Linux)

Alpine stores per-architecture indexes in `<branch>/<repo>/<arch>/APKINDEX.tar.gz` (APKv2) or `APKINDEX.adb` (APKv3):

```text
v3.21/main/x86_64/
├── APKINDEX.tar.gz                   # Signed tarball containing DESCRIPTION + APKINDEX
├── busybox-1.37.0-r0.apk
└── musl-1.2.5-r8.apk
```

The `APKINDEX` file inside `APKINDEX.tar.gz` uses ultra-compact single-letter keys separated by blank lines—designed to parse in milliseconds on constrained hardware:

```text
C:Q1b2c3d4e5f6g7h8i9j0k1l2m3n4o=
P:curl
V:8.11.0-r0
A:x86_64
S:148290
I:327680
T:URL retrieval utility and library
U:https://curl.se/
L:curl
D:ca-certificates libcurl=8.11.0-r0
p:cmd:curl=8.11.0-r0
```

Here `C:` is the base64-encoded checksum of the `.apk` control stream, `P:` is package name, `V:` is version, `S:`/`I:` are archive and installed sizes, `D:` is runtime dependencies, and `p:` is virtual provisions.

## Inspecting and Verifying Repository Metadata

You can fetch and verify an APT or APK index manually using standard CLI tools to debug mirror or signature issues without modifying `/etc/apt` or `/etc/apk`:

```bash
# Inspect an APT InRelease manifest and check its Valid-Until and SHA256 entries
curl -fsSL https://deb.debian.org/debian/dists/bookworm/InRelease | head -n 40

# Download and inspect Alpine's compact APKINDEX entries for a package
curl -fsSL https://dl-cdn.alpinelinux.org/alpine/v3.21/main/x86_64/APKINDEX.tar.gz \
  | tar -zxO APKINDEX \
  | awk -v RS='' '/^P:busybox\n/ || /\nP:busybox\n/'
```

To build and sign your own repository for a custom distribution, see [Creating a Custom Repository](04-creating-a-custom-repository.md).

## Mirror Synchronization and Atomicity

Naive `rsync` mirroring of a repository root breaks live clients because `InRelease` (or `repomd.xml`) and `Packages.xz` reference specific file hashes. If a mirror updates `InRelease` before uploading the new `Packages.xz` and `.deb` files, clients experience `404 Not Found` or `Hash Sum mismatch`.

Production mirrors prevent this with a **two-stage sync**:

1. **Stage 1 (Add new artifacts)**: Sync `pool/`, `by-hash/`, and new `<hash>-*.xml.zst` files first without deleting old files or overwriting `InRelease` / `repomd.xml`.
2. **Stage 2 (Atomic index flip)**: Sync `InRelease`, `Release`, `repomd.xml`, and `core.db` second, then run `--delete-after` to prune superseded files once caches expire.

> [!IMPORTANT]
> Content-addressed filenames (`by-hash/SHA256/<digest>` in APT and `<hash>-primary.xml.zst` in `repomd`) are essential when serving repositories behind CDNs. Without them, a CDN edge node serving a cached `InRelease` alongside a freshly fetched `Packages.xz` causes persistent checksum failures until TTL expiration.

## Common Repository Failure Modes

| Symptom | Root Cause | Remediation |
| :--- | :--- | :--- |
| **`Hash Sum mismatch` (APT)** | Mirror synced out of order, transparent HTTP proxy corrupted compressed stream, or CDN cached mismatched `InRelease` and `Packages`. | Enable `Acquire-By-Hash` on the repo, purge CDN cache, or run `apt-get update -o Acquire::CompressionTypes::Order::=gz`. |
| **`Release file is not valid yet` / `expired`** | System clock drift (especially on RTC-less embedded boards like Raspberry Pi) or unmaintained mirror past `Valid-Until`. | Sync clock via NTP/chrony before `apt-get update`, or switch to an active mirror. |
| **PGP key / algorithm rejection (`NO_PUBKEY` or SHA-1 deprecated)** | Modern `apt` (2.9+ / Sequoia-PGP) and `rpm` 4.19+ reject SHA-1 self-signatures and RSA keys < 2048 bits by default in 2025–2026. | Re-sign repository metadata with Ed25519 or RSA-4096 using SHA-256/SHA-512 (`gpg` or `sq`). |
| **`404` on `pool/` during `apt-get install`** | Local client cache (`apt-get update`) is stale and references an older package version already garbage-collected from the rolling mirror. | Run `apt-get update` immediately before `install`, or increase mirror retention window for superseded versions. |

See [Troubleshooting: Repository and Package Managers](06-troubleshooting-repository-package-managers.md) for step-by-step recovery commands when a live system's package database or mirror state is broken.
