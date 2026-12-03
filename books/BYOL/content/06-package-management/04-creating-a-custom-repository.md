---
title: Creating a Custom Repository
---

# Creating a Custom Repository

A distribution repository is an authenticated, content-addressed index over a pool of binary and source packages. Creating a custom repository requires generating deterministic metadata indices, signing the root manifest with an offline-protected cryptographic key, and publishing updates atomically so clients never observe mismatched index and package hashes.

## Trust Model and Cryptographic Key Management

Modern package managers (`apt` 2.4+, `dnf5`, `apk` 2.14+, `pacman`) enforce strict cryptographic verification before parsing untrusted metadata or executing maintainer scripts.

### Keyring Isolation and Modern Algorithms

Legacy practices such as `apt-key add` placed third-party keys into `/etc/apt/trusted.gpg`, allowing any repository key to sign packages for any other configured repository—including base OS security updates. Current best practices isolate each repository's trust anchor:

- **Debian/Ubuntu**: Store ASCII-armored or binary OpenPGP keys in `/etc/apt/keyrings/` (or `/usr/share/keyrings/` for packaged keyrings) and bind them per repository via `Signed-By: /etc/apt/keyrings/custom.asc` in a `.sources` DEB822 file.
- **RHEL/Fedora**: Reference per-repo keys via `gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-custom` inside `/etc/yum.repos.d/*.repo`.
- **Crypto policy compliance**: RHEL 9+, Fedora 39+, and Debian 13+ (using `sqv` / Sequoia-PGP) reject SHA-1 self-signatures, DSA keys, and RSA keys smaller than 2048 bits. Generate **Ed25519** (`ed25519`) or **RSA-4096** keys with SHA-256 or SHA-512 preferences.

### Generating a Dedicated Repository Signing Key

Generate a non-interactive OpenPGP signing key in an isolated temporary `GNUPGHOME` so automated CI runners do not pollute personal keyrings:

```bash
export GNUPGHOME="$(mktemp -d)"
chmod 700 "$GNUPGHOME"

cat > "${GNUPGHOME}/keygen.batch" <<'EOF'
%echo Generating repository signing key
Key-Type: eddsa
Key-Curve: ed25519
Key-Usage: sign
Name-Real: Custom Distro Archive Signing Key
Name-Email: releng@example.org
Expire-Date: 2y
%no-protection
%commit
EOF

gpg --batch --generate-key "${GNUPGHOME}/keygen.batch"
gpg --armor --export releng@example.org > custom-archive.asc
```

> [!CAUTION]
> Never store an unencrypted signing key inside a container image or public CI variable. In production, store the primary key offline, issue time-limited signing subkeys, or delegate signing to a dedicated HSM/KMS-backed signing service.

## Building an APT Repository with `by-hash`

An APT repository separates package binaries (`pool/`) from suite metadata (`dists/<suite>/`). Including `Acquire-By-Hash: yes` in the `Release` file instructs `apt` to fetch index files by their SHA-256 digest (`by-hash/SHA256/<hash>`) rather than by static filename, eliminating race conditions during repository updates.

The following script builds a complete, signed, `by-hash`-enabled APT repository from a directory of `.deb` packages using `dpkg-scanpackages` and `apt-ftparchive`:

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="/srv/apt-repo"
SUITE="trixie"
COMPONENT="main"
ARCH="amd64"
KEY_EMAIL="releng@example.org"

COMP_DIR="${REPO_ROOT}/dists/${SUITE}/${COMPONENT}/binary-${ARCH}"
BY_HASH_DIR="${COMP_DIR}/by-hash/SHA256"

mkdir -p "${REPO_ROOT}/pool/${COMPONENT}" "${BY_HASH_DIR}"

# 1. Place .deb packages into pool/main/ before running this script
# 2. Generate uncompressed Packages index
(
  cd "${REPO_ROOT}"
  dpkg-scanpackages --multiversion "pool/${COMPONENT}" > "${COMP_DIR}/Packages"
)

# 3. Compress with xz and zstd (modern APT prefers zst/xz)
zstd -q -f -k "${COMP_DIR}/Packages"
xz -q -f -k "${COMP_DIR}/Packages"

# 4. Populate by-hash/SHA256 for atomic client fetches
for idx in Packages Packages.xz Packages.zst; do
  hash=$(sha256sum "${COMP_DIR}/${idx}" | awk '{print $1}')
  cp "${COMP_DIR}/${idx}" "${BY_HASH_DIR}/${hash}"
done

# 5. Generate Release metadata with Valid-Until (7 days) to prevent replay attacks
VALID_UNTIL=$(date -Ru -d "+7 days")
cat > "${REPO_ROOT}/dists/${SUITE}/apt-ftparchive.conf" <<EOF
APT::FTPArchive::Release {
  Origin "CustomDistro";
  Label "CustomDistro";
  Suite "${SUITE}";
  Codename "${SUITE}";
  Architectures "${ARCH}";
  Components "${COMPONENT}";
  Acquire-By-Hash "yes";
  Valid-Until "${VALID_UNTIL}";
};
EOF

apt-ftparchive -c "${REPO_ROOT}/dists/${SUITE}/apt-ftparchive.conf" \
  release "${REPO_ROOT}/dists/${SUITE}" > "${REPO_ROOT}/dists/${SUITE}/Release"

# 6. Sign Release into InRelease (clearsigned) and Release.gpg (detached)
gpg --batch --yes --default-key "${KEY_EMAIL}" \
  --clearsign -o "${REPO_ROOT}/dists/${SUITE}/InRelease" \
  "${REPO_ROOT}/dists/${SUITE}/Release"

gpg --batch --yes --default-key "${KEY_EMAIL}" \
  -abs -o "${REPO_ROOT}/dists/${SUITE}/Release.gpg" \
  "${REPO_ROOT}/dists/${SUITE}/Release"
```

Clients configure this repository using the DEB822 `.sources` format in `/etc/apt/sources.list.d/custom.sources`:

```ini
Types: deb
URIs: https://packages.example.org/apt
Suites: trixie
Components: main
Architectures: amd64
Signed-By: /etc/apt/keyrings/custom-archive.asc
```

> [!TIP]
> For multi-suite, multi-component repositories with retention policies and snapshot promotion (staging to production), use `aptly` or `reprepro` instead of custom shell scripts. Both tools manage reference counting across shared `pool/` directories automatically.

## Building an RPM Repository with `createrepo_c`

RPM repositories store metadata in `repodata/repomd.xml` and compressed SQLite/XML databases (`primary`, `filelists`, `other`). `createrepo_c` is the standard C implementation used in Fedora, RHEL, and CentOS Stream, supporting Zstandard and `zchunk` (`.zck`) metadata compression for delta-like metadata downloads.

```bash
#!/usr/bin/env bash
set -euo pipefail

RPM_REPO="/srv/rpm-repo/x86_64"
KEY_EMAIL="releng@example.org"

mkdir -p "${RPM_REPO}/Packages"

# 1. Sign individual RPM packages (optional if repo_gpgcheck=1, recommended for defense-in-depth)
rpmsign --define "_gpg_name ${KEY_EMAIL}" --addsign "${RPM_REPO}/Packages/"*.rpm

# 2. Generate repodata with zchunk support and fast update mode
createrepo_c --update --zck --workers 4 "${RPM_REPO}"

# 3. Sign repomd.xml so DNF verifies metadata integrity before parsing XML/SQLite
gpg --batch --yes --default-key "${KEY_EMAIL}" \
  --detach-sign --armor "${RPM_REPO}/repodata/repomd.xml"
```

Client configuration in `/etc/yum.repos.d/custom.repo` enables both package signature verification (`gpgcheck=1`) and repository metadata verification (`repo_gpgcheck=1`):

```ini
[custom-base]
name=Custom Distribution Base Packages
baseurl=https://packages.example.org/rpm/$basearch
enabled=1
gpgcheck=1
repo_gpgcheck=1
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-custom
```

## Building Alpine `apk` and Arch `pacman` Repositories

Minimalist and rolling distributions use single-archive indices rather than multi-file XML or DEB822 trees.

### Alpine `apk` Repository

`apk` expects architecture subdirectories (`x86_64/`, `aarch64/`) containing `.apk` packages and a signed `APKINDEX.tar.gz`:

```bash
mkdir -p /srv/apk-repo/x86_64
apk index -o /srv/apk-repo/x86_64/APKINDEX.tar.gz /srv/apk-repo/x86_64/*.apk
abuild-sign -k /etc/apk/keys/custom-signing.rsa /srv/apk-repo/x86_64/APKINDEX.tar.gz
```

Clients place the corresponding `.rsa.pub` public key in `/etc/apk/keys/` and add the repository URL to `/etc/apk/repositories`.

### Arch `pacman` Repository

`pacman` uses `repo-add` to maintain a `.db.tar.zst` database and optional `.files.tar.zst` file list:

```bash
repo-add --sign --key "${KEY_FINGERPRINT}" \
  /srv/arch-repo/x86_64/custom.db.tar.zst \
  /srv/arch-repo/x86_64/*.pkg.tar.zst
```

## Atomic Publishing and CDN Synchronization

Updating a live repository in place with a single `rsync --delete` pass breaks concurrent clients:

1. Client A downloads `InRelease` (old timestamp).
2. Server overwrites `Packages.zst` and `InRelease` (new timestamp).
3. Client A downloads `Packages.zst`, sees a hash that does not match the old `InRelease`, and aborts with `Hash Sum Mismatch`.

Prevent this race with a **two-phase publish** combined with `by-hash`:

1. **Phase 1 (Additive upload)**: Upload new `.deb`/`.rpm` files to `pool/` and new hashed index files to `by-hash/` (never overwriting existing files).
2. **Phase 2 (Root pointer swap)**: Upload the new `InRelease` / `Release` / `repomd.xml` and its signature, then purge CDN cache for the root manifest only.
3. **Phase 3 (Delayed garbage collection)**: Delete unreferenced `by-hash` entries and superseded packages only after the CDN TTL and `Valid-Until` window have elapsed (typically 24–72 hours).

## Common Failure Modes

- **`Hash Sum Mismatch` behind CDNs**: Occurs when a CDN caches `InRelease` and `Packages.xz` with independent TTLs, serving a new `InRelease` alongside a stale `Packages.xz`. Enabling `Acquire-By-Hash: yes` eliminates this because each `Packages` version lives at an immutable content-addressed URL.
- **Expired `Release` files on air-gapped mirrors**: Setting `Valid-Until` too short (such as 24 hours) without automated daily re-signing causes clients to reject the repository with `Release file ... is expired`. Match `Valid-Until` to your signing cadence plus a safety margin.
- **Missing `Architectures` or `Components` mismatch**: If `Release` advertises `Architectures: amd64 arm64` but `dists/<suite>/main/binary-arm64/Packages` does not exist, `apt-get update` fails with a 404 even when the client only runs `amd64` if `all` or multi-arch is enabled. Generate empty `Packages` indices for every declared architecture.

Related chapters: [Repository Structure and Metadata](02-repository-structure-and-metadata.md) and [Troubleshooting: Repository and Package Manager Issues](06-troubleshooting-repository-package-managers.md).
