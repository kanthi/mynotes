---
title: 'Packaging Formats Compared: .deb, .rpm, .pkg.tar.zst, .apk'
---

# Packaging Formats Compared: .deb, .rpm, .pkg.tar.zst, .apk

A Linux binary package is a self-contained distribution artifact combining four elements: a compressed payload of filesystem objects, structured dependency and version metadata, cryptographic integrity checks, and lifecycle hooks or declarative triggers. Choosing or designing a package format determines how fast packages extract, how reliably upgrades handle modified configuration files, and whether third-party tooling can inspect or verify artifacts without executing untrusted code.

## Comparative Overview

| Feature | `.deb` (Debian / Ubuntu) | `.rpm` (Fedora / RHEL / openSUSE) | `.pkg.tar.zst` (Arch Linux) | `.apk` v2 / v3 (Alpine Linux) |
| :--- | :--- | :--- | :--- | :--- |
| **Container** | POSIX `ar` archive | Binary Lead + Headers + `cpio` | Single `zstd`-compressed `tar` | v2: concatenated `gzip` tar streams; v3: `ADB` binary format |
| **Default Compression** | `xz` (Debian) / `zstd` (Ubuntu, dpkg >= 1.21.18) | `zstd` (level 19 in Fedora) | `zstd` (`-T0 -19` typical) | v2: `gzip` (DEFLATE); v3: `zstd` |
| **Metadata Format** | RFC 822-style control files (`control`, `conffiles`, `md5sums`) | Immutable binary tag-value header | Key-value `.PKGINFO` + `.MTREE` + `.BUILDINFO` | v2: `.PKGINFO` key-value; v3: typed binary schema |
| **File Checksums** | MD5 (`md5sums`), optional SHA-256 in `.dsc`/repo | SHA-256 per file in binary header | SHA-256 in `.MTREE` | v2: SHA-1/SHA-256 in tar headers/xattrs; v3: Merkle/SHA-256 |
| **Package Signature** | External (`InRelease` repo-level) or optional `debsigs` | Embedded PGP/RSA/Ed25519 in Signature Header | Detached `.pkg.tar.zst.sig` (PGP) | Embedded `.SIGN.RSA.*` stream (v2) or ADB signature block (v3) |
| **Config Preservation** | Explicit `conffiles` list + 3-way prompt | `%config(noreplace)` creates `.rpmnew` / `.rpmsave` | `backup=()` creates `.pacnew` / `.pacsave` | Protected paths (`/etc`) create `.apk-new` |
| **Lifecycle Hooks** | `preinst`, `postinst`, `prerm`, `postrm` + `triggers` | `%pre`, `%post`, `%preun`, `%postun` + `%transfiletrigger` | `.INSTALL` (`pre_install`, `post_upgrade`, etc.) + libalpm hooks | `.pre-install`, `.post-install`, `.pre-deinstall` + triggers |

## `.deb` (Debian Archive)

A `.deb` file is a standard POSIX `ar` archive containing exactly three members in strict order:

1. `debian-binary`: Plain text string `2.0\n` identifying the format version.
2. `control.tar.{xz,zst,gz}`: Archive of package metadata and maintainer scripts (`control`, `md5sums`, `conffiles`, `shlibs`, `symbols`, `triggers`, `preinst`, `postinst`, `prerm`, `postrm`).
3. `data.tar.{xz,zst,gz}`: Archive of the actual filesystem tree to unpack under `/`.

Because `.deb` relies on standard Unix `ar` and `tar`, any system with `binutils` and `tar` can dissect a `.deb` without `dpkg` installed:

```bash
# List the three ar members
ar t curl_8.11.0-1_amd64.deb

# Extract and inspect control metadata without installing
ar p curl_8.11.0-1_amd64.deb control.tar.zst | tar --zstd -xOf - ./control

# Inspect using dpkg-deb when available
dpkg-deb --info curl_8.11.0-1_amd64.deb
dpkg-deb --contents curl_8.11.0-1_amd64.deb | head -n 20
```

> [!NOTE]
> Historically, `.deb` files did not carry embedded GPG signatures in standard Debian repositories; trust relies on the signed repository `InRelease` file hashing `Packages`, which in turn hashes each `.deb` via SHA-256. See [Repository Structure and Metadata](02-repository-structure-and-metadata.md) for the full trust chain.

## `.rpm` (RPM Package Manager)

Unlike `.deb` or `.pkg.tar.zst`, an `.rpm` file is a purpose-built binary format rather than a `tar` wrapper. It consists of four sequential sections:

1. **Lead** (96 bytes): Legacy magic number (`0xedabeedb`), architecture, and OS bytes kept for `file(1)` identification.
2. **Signature Header**: Binary tag-value store holding cryptographic digests (SHA-256 of header and payload) and PGP signatures (`RSA` or `Ed25519` over the header).
3. **Main Header**: Immutable binary tag-value index storing package name, epoch/version/release (`EVR`), dependencies (`Requires`, `Provides`, `Recommends`, `Supplements`), scriptlets, and the complete file list with per-file SHA-256 digests, modes, owners, and capabilities.
4. **Payload**: A compressed `cpio` archive (typically `zstd` in modern Fedora, RHEL, and openSUSE) containing the installed files.

Inspecting an `.rpm` requires `rpm` or `rpm2cpio`:

```bash
# Query header metadata and verify embedded signature
rpm -qp --info bash-5.2.32-1.fc41.x86_64.rpm
rpm -K bash-5.2.32-1.fc41.x86_64.rpm

# Dump per-file paths, sizes, SHA-256 digests, and permissions
rpm -qp --dump bash-5.2.32-1.fc41.x86_64.rpm | head -n 10

# Extract payload without installing
rpm2cpio bash-5.2.32-1.fc41.x86_64.rpm | cpio -idmv
```

Because every file's SHA-256 digest and permissions live in the signed Main Header, `rpm -V <pkg>` can audit the live filesystem against the package database at any time to detect tampered binaries or drifted permissions.

## `.pkg.tar.zst` (Arch Linux / Pacman)

Arch Linux prioritizes simplicity and streaming speed. A `.pkg.tar.zst` package is a single `zstd`-compressed `tar` archive. Metadata lives as dot-prefixed files at the root of the archive alongside the target directories (`usr/`, `etc/`):

- `.PKGINFO`: Key-value pairs (`pkgname`, `pkgver`, `arch`, `depend`, `optdepend`, `provides`, `conflict`, `backup`).
- `.MTREE`: A gzipped `mtree` manifest recording every file's path, type, mode, UID/GID, size, and SHA-256 digest.
- `.BUILDINFO`: Build-time environment metadata (compiler flags, installed build dependencies, `SOURCE_DATE_EPOCH`) enabling reproducible verification, as detailed in [Reproducible Builds and Determinism](../07-package-build-pipeline/04-reproducible-builds-and-determinism.md).
- `.INSTALL` (optional): Shell functions (`pre_install`, `post_install`, `pre_upgrade`, `post_upgrade`, `pre_remove`, `post_remove`).

```bash
# Inspect .PKGINFO directly from the compressed tar stream
tar --zstd -xOf ripgrep-14.1.1-1-x86_64.pkg.tar.zst .PKGINFO

# List payload files while excluding dot-prefixed metadata
tar --zstd -tf ripgrep-14.1.1-1-x86_64.pkg.tar.zst | grep -v '^\.'
```

Pacman favors **libalpm global hooks** (`/usr/share/libalpm/hooks/*.hook`) over per-package `.INSTALL` scripts for repetitive tasks (such as updating `ldconfig`, icon caches, or initramfs images) so triggers run once per transaction rather than once per package.

## `.apk` (Alpine Package Keeper: v2 vs. v3)

Alpine's `apk-tools` uses two generations of the `.apk` format:

### APKv2 (Concatenated Gzip Tar Streams)

An APKv2 `.apk` file consists of three concatenated `gzip`-compressed `tar` streams (note that standard `tar -z` often stops after the first EOF marker unless `--ignore-zeros` or stream splitting is used):

1. **Signature stream**: Contains `.SIGN.RSA.<keyname>.pub` signing the SHA-1/SHA-256 digest of the control stream.
2. **Control stream**: Contains `.PKGINFO` and optional `.pre-install`, `.post-install`, `.pre-upgrade`, `.post-upgrade`, `.pre-deinstall`, and `.trigger` scripts.
3. **Data stream**: Contains the filesystem payload.

```bash
# Inspect all concatenated tar streams in an APKv2 package
tar -z --ignore-zeros -tf busybox-1.37.0-r0.apk | head -n 20
```

### APKv3 (`ADB` Binary Format)

Introduced in `apk-tools` v3 (rolling out across Alpine 3.21+ and Edge in 2025–2026), APKv3 replaces concatenated gzip tarballs with **ADB (Alpine Data Binary)**—a memory-mappable, zstd-compressed, schema-typed binary container. APKv3 eliminates tar parsing overhead, embeds native SHA-256/SHA-512 content hashes and cryptographic signatures directly in structured blocks, and supports zero-copy metadata inspection.

```bash
# Inspect an APKv3 package or index using apk-tools v3
apk adbdump busybox-1.37.0-r0.apk | head -n 30
```

## Extraction Semantics and Failure Modes

Package format differences manifest most sharply during failed upgrades and partial transactions:

- **Non-atomic extraction vs. rename-over**: `dpkg` unpacks files to temporary names (`*.dpkg-new`) and `rename(2)`s them into place, then runs `postinst` scripts in a separate configure phase. If a `postinst` script fails mid-transaction, the system enters a `half-configured` state requiring `dpkg --configure -a`. `apk` similarly extracts to temporary paths and atomically renames, keeping the previous binary intact if disk space runs out mid-extraction.
- **Scriptlet blast radius**: RPM `%post` and `.deb` `postinst` scripts execute arbitrary `root` shell code. A failing `%postun` script during an upgrade can leave duplicate package entries in the RPM database (`rpm -q <pkg>` showing two versions) until manually cleaned.
- **`/usr`-merge collisions**: Distributions that symlink `/bin -> usr/bin` and `/lib -> usr/lib` fail at package extraction if an older package ships files under `/bin/` while another ships `/usr/bin/` in the same archive—package managers check path conflicts against the logical or physical path depending on format version.
- **Compression forward-incompatibility**: Building `.deb` or `.rpm` packages with `zstd` or newer `zstd` dictionary options breaks older target installers (for example, Debian 11 `dpkg` rejecting `zstd`-compressed Ubuntu `.deb` archives with `unknown compression for member 'data.tar.zst'`). Always pin compression algorithms to the lowest common denominator supported by your target rootfs tooling.

> [!TIP]
> When building a custom Linux distribution from scratch, `.apk` (or `.pkg.tar.zst`) offers the lowest tooling complexity to generate and parse from shell or Go/Rust scripts, while `.deb` and `.rpm` provide the richest ecosystem metadata (binary ABI `symbols` tracking, `shlibs`, and CVE `updateinfo`) when maintaining thousands of third-party packages.
