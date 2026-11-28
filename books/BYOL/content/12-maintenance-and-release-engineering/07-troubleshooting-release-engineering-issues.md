---
title: 'Troubleshooting: Release Engineering Issues'
---

# Troubleshooting: Release Engineering Issues

Release engineering connects version control, binary builders, cryptographic signing infrastructure, and global mirror networks to thousands of live machines. A single mistake in version numbering, ABI tracking, key rotation, or metadata publication can wedge upgrades across an entire fleet. This chapter provides concrete diagnostic commands and recovery drills for the five highest-impact failure modes.

## 1. Accidental Epoch Reversals and Version Skew

### Symptom
Upstream changes its versioning scheme—for example, from date-based `20250115` to semantic `2.0.0`, or from `1.10.0` to `2.0.0-rc1` followed by `2.0.0`. Users run `apt upgrade`, `dnf upgrade`, or `pacman -Syu`, and the package manager either skips the new release or warns that the installed package is "newer" than the repository version.

### Diagnosis Drill
Always verify version ordering using the exact comparator of your target package manager before pushing metadata to a public mirror:

```bash
# Debian / dpkg: returns 0 if true
dpkg --compare-versions "2.0.0" gt "20250115" && echo "newer" || echo "OLDER (downgrade!)"
dpkg --compare-versions "2.0.0~rc1" lt "2.0.0" && echo "tilde pre-release sorts earlier"

# RPM / Fedora: rpmdev-vercmp exits 11 if first > second, 12 if first < second
rpmdev-vercmp "2.0.0-1" "20250115-1" || true

# Arch Linux / libalpm: vercmp prints 1, 0, or -1
vercmp "2.0.0-1" "20250115-1"
```

### Remedy
1. **Pre-releases:** Use `~` in Debian/RPM (`2.0.0~rc1 < 2.0.0`) or `rc` conventions tested with `vercmp` so the final release sorts strictly higher without an epoch.
2. **Irreversible scheme jumps:** Introduce an **`Epoch`** prefix (`1:2.0.0`). Because epochs take precedence over upstream version strings (`1:2.0.0 > 0:20250115`), upgrades resume cleanly.
3. **Permanent commitment:** Never remove an `Epoch` once shipped—every future release of that package must retain `1:` (or increment to `2:`).

## 2. Broken Shared Object Sonames (`libabigail`)

### Symptom
After a library package updates, unrelated applications crash on startup with `symbol lookup error: /usr/lib/libfoo.so.2: undefined symbol: foo_parse_v2` or corrupt memory silently because a `struct` size changed.

### Root Cause
Upstream removed a public symbol, changed a function signature, or modified an exported `struct` layout without incrementing the shared object `SONAME` (`libfoo.so.2` -> `libfoo.so.3`). The package manager sees no soname change and skips rebuilding reverse dependencies.

### Diagnosis & CI Gate Drill
Inspect the ELF `SONAME` and exported dynamic symbol table, then diff the ABI against the previous released binary package using `libabigail`:

```bash
# 1. Verify SONAME and NEEDED links on the newly built library
readelf -d new/usr/lib/libfoo.so.2.4.0 | grep -E 'SONAME|NEEDED'
nm -D --defined-only old/usr/lib/libfoo.so.2.3.0 > /tmp/old.syms
nm -D --defined-only new/usr/lib/libfoo.so.2.4.0 > /tmp/new.syms
diff -u /tmp/old.syms /tmp/new.syms || true

# 2. Run libabigail ABI comparison (exits non-zero on ABI breaks)
abidiff --hd1 old/usr/include --hd2 new/usr/include \
    old/usr/lib/libfoo.so.2.3.0 \
    new/usr/lib/libfoo.so.2.4.0

# 3. Compare entire binary packages directly (.deb or .rpm)
abipkgdiff --d1 old/libfoo-dbg.deb --d2 new/libfoo-dbg.deb \
    old/libfoo.deb new/libfoo.deb
```

### Remedy
- If `abidiff` reports **removed symbols** or **struct layout changes** (`exit code & 8` or `12`), reject the build from entering the stable channel.
- Either revert/patch the ABI break upstream, or stage a **soname transition**: ship `libfoo3` (`libfoo.so.3`) alongside `libfoo2` in a staging repository, rebuild every reverse dependency against `libfoo3`, and promote the batch atomically.

## 3. Compromised or Expiring Repository Signing Keys

### Symptom
Clients reject repository metadata with `EXPKEYSIG`, `NO_PUBKEY`, or `BADSIG`, or an incident response team reports that an offline/CI signing key has been leaked or reached its expiration date.

### Staged Key Rotation Procedure
Never replace a repository signing key in one sudden cutover—clients that have not downloaded the new public key will lock themselves out of future updates. Use an **overlapping dual-signature window**:

```bash
# 1. Generate a new Ed25519 signing keypair with an explicit expiration
gpg --quick-generate-key "BYOL Archive Signing Key (2027) <releng@byol.local>" ed25519 sign 2y

# 2. Export the updated ASCII-armored public keyring for the byol-keyring package
gpg --armor --export releng@byol.local > byol-archive-keyring.asc

# 3. During the transition window, sign Release with BOTH old and new keys
rm -f Release.gpg InRelease
gpg --batch --yes -u OLD_KEY_FPR -u NEW_KEY_FPR --armor --detach-sign -o Release.gpg Release
gpg --batch --yes -u OLD_KEY_FPR -u NEW_KEY_FPR --clearsign -o InRelease Release

# 4. Verify that both signatures validate independently
gpgv --keyring ./old-keyring.gpg Release.gpg Release
gpgv --keyring ./new-keyring.gpg Release.gpg Release
```

> [!CAUTION]
> If a key is **actively compromised** (not merely expiring), immediately revoke the compromised key, publish the revocation certificate alongside a `byol-keyring` emergency package signed by an offline **master root key** (held in an HSM or air-gapped vault), and re-sign all repository metadata after removing the compromised key.

## 4. Mirror Sync Desync and Metadata Hash Mismatches

### Symptom
Users running `apt update` or `dnf makecache` intermittently fail with:
`E: Failed to fetch .../Packages.xz  Hash Sum mismatch`

### Root Cause
An upstream mirror sync (`rsync` running non-atomically) updated `InRelease` before finishing copying the new `Packages.xz` and `.deb`/`.rpm` files—or overwrote `Packages.xz` in place while a client was halfway through downloading an older `InRelease`.

### Diagnosis Drill
Inspect the mirror directly with `curl` to compare the hash advertised inside `InRelease` against the actual file currently served:

```bash
# Fetch InRelease and extract the expected SHA256 for main/binary-amd64/Packages.xz
curl -fsSL https://mirror.byol.local/dists/stable/InRelease \
    | awk '/main\/binary-amd64\/Packages\.xz$/ {print $1, $3}'

# Download the live index and compare its real SHA256
curl -fsSL https://mirror.byol.local/dists/stable/main/binary-amd64/Packages.xz \
    | sha256sum
```

### Remedy
1. **Content-addressed `by-hash` indexes:** Enable `Acquire-By-Hash: yes` (in `apt-ftparchive` / `reprepro`) so index files are fetched from `by-hash/SHA256/<digest>` rather than mutable filenames.
2. **Two-phase atomic rsync (`--delay-updates`):** Always publish package pools *before* metadata indexes, and swap the top-level release directory via symlink or `rsync --delay-updates --delete-delay`:

```bash
# Phase 1: Sync immutable pool packages first (safe while old metadata is live)
rsync -rlptH --ignore-existing /srv/staging/pool/ /srv/mirror/pool/

# Phase 2: Sync new metadata atomically at the end, deleting obsolete files last
rsync -rlptH --delay-updates --delete-delay /srv/staging/dists/ /srv/mirror/dists/
```

## 5. Security Backport Regressions and Build-Environment Drift

### Symptom
A patched package fixes a CVE locally on a maintainer's laptop, but fails in CI or breaks existing functionality on user machines because the backport silently pulled in a host library or changed build-time feature detection.

### Verification Drill
Before promoting any backported security update (`pkgrel` bump or `+deb12u1`), run a three-part clean-room gate:

```bash
# 1. Verify the patch applies with zero fuzz (fuzz > 0 risks silent misapplication)
patch -Np1 --dry-run --fuzz=0 -i patches/CVE-2026-XXXX.patch

# 2. Rebuild inside a clean isolated root (e.g., systemd-nspawn / mock / sbuild)
#    and verify runtime shared library dependencies did not expand unexpectedly
readelf -d new_pkg/usr/bin/target-bin | grep NEEDED > /tmp/new_deps.txt
diff -u baseline_deps.txt /tmp/new_deps.txt

# 3. Execute the CVE proof-of-concept regression test against the built binary
./tests/repro-cve-2026-xxxx.sh new_pkg/usr/bin/target-bin
```

> [!IMPORTANT]
> Always enforce `--fuzz=0` when applying security patches in automated build recipes. A patch that succeeds only with `--fuzz=2` may be modifying the wrong conditional block after upstream refactored nearby functions.
