---
title: 'Troubleshooting: Repository and Package Manager Issues'
---

# Troubleshooting: Repository and Package Manager Issues

Package manager failures fall into four distinct layers: network/TLS transport, repository metadata and signature verification, dependency resolution, and local package database or filesystem extraction. Identifying which layer failed before running repair commands prevents turning a minor metadata mismatch into a broken `dpkg` or `rpmdb` state.

## Layer 1: Repository Metadata and Signature Failures

Every package manager verifies repository manifests before resolving dependencies. Failures here are caused by expired metadata, missing or rotated keys, weak cryptographic algorithms, or non-atomic mirror syncs.

### Expired `Release` Files and Clock Skew

APT rejects repositories whose `Valid-Until` header is in the past:

```text
E: Release file for https://deb.debian.org/debian/dists/trixie-updates/InRelease is expired (invalid since 3d 4h 12min 5s). Updates for this repository will not be applied.
```

Verify system time first (`timedatectl status`), because an unsynchronized RTC or VM clock in the future triggers false expiration errors. For archived or intentionally frozen offline mirrors where re-signing is impossible, disable expiration checks per-source in DEB822 rather than globally:

```ini
Types: deb
URIs: http://archive.internal/debian
Suites: bookworm
Components: main
Check-Valid-Until: no
```

### Rejected Keys (`NO_PUBKEY`, `EXPKEYSIG`, Crypto Policy)

Modern distributions reject legacy OpenPGP algorithms:

- **Debian 13+ (`sqv`) and RHEL 9+ (`rpm-sequoia`)**: Reject SHA-1 signatures and RSA keys under 2048 bits. Error messages include `Policy rejected non-revocation signature (PositiveCertification) requiring second pre-image resistance` or `Subkey ... is not binding`. Replace the upstream key with an Ed25519 or RSA-4096 key signed with SHA-256+.
- **`NO_PUBKEY` / `GPG check FAILED`**: Verify that the key referenced by `Signed-By` (APT) or `gpgkey=` (DNF) exists, is readable by `_apt` (`0644`), and matches the key ID signing `InRelease` or `repomd.xml.asc`. Inspect a key's fingerprints and expiration dates without importing it:

```bash
# Inspect an OpenPGP keyring file using gpg
gpg --show-keys --with-fingerprint /etc/apt/keyrings/custom-archive.asc
```

### `Hash Sum Mismatch` on APT Updates

If `apt-get update` fails with `Hash Sum Mismatch` behind a proxy or CDN:

```bash
# Clear cached partial lists and force a clean fetch
sudo rm -rf /var/lib/apt/lists/partial/*
sudo apt-get clean
sudo apt-get update -o Acquire::CompressionTypes::Order::=gz
```

If the error persists across clients, the upstream mirror is syncing non-atomically without `Acquire-By-Hash: yes`.

## Layer 2: Dependency Solver Deadlocks

When metadata loads cleanly but `install` or `upgrade` aborts, isolate whether the cause is a held package, a repository pin, a phased update, or a genuine packaging conflict.

### Diagnosing Held and Kept-Back Packages

```bash
# List manually held packages (APT)
apt-mark showhold

# Inspect candidate versions, pins, and phased update percentages
apt-cache policy <package>

# Simulate an upgrade with solver debugging
apt-get -s -o Debug::pkgProblemResolver=1 upgrade
```

On Ubuntu and Debian derivatives, `Phased-Update-Percentage` intentionally withholds a new version from a percentage of machines (keyed by `/etc/machine-id` + package name + version). If a package is kept back due to phasing rather than a conflict, `apt-cache policy <package>` prints `(phased 20%)`.

On RPM systems (`dnf5` / `dnf`), use `--best --allowerasing` in dry-run mode (`--assumeno`) to see why `libsolv` cannot upgrade a package:

```bash
dnf upgrade --best --allowerasing --assumeno
```

## Layer 3: Interrupted Transactions and Database Locks

Power loss, OOM kills, or SSH disconnects mid-upgrade leave the local package database dirty.

### Recovering `dpkg` and `apt`

```bash
# 1. Verify no active apt/dpkg process holds the lock
sudo lsof /var/lib/dpkg/lock-frontend /var/lib/apt/lists/lock

# 2. Configure any unpacked-but-unconfigured packages
sudo dpkg --configure -a

# 3. Repair missing dependencies left by an interrupted unpack
sudo apt-get install -f

# 4. Audit for half-installed or broken packages
sudo dpkg --audit
```

> [!CAUTION]
> Never delete `/var/lib/dpkg/lock-frontend` while an `apt` or `unattended-upgrades` process is still running. Removing an active lock allows two `dpkg` processes to corrupt `/var/lib/dpkg/status` concurrently.

### Recovering `rpm` / `dnf` and `pacman` / `apk`

- **RPM / DNF**: If a transaction aborted leaving duplicate package versions installed, inspect `dnf history list`, remove older duplicates with `dnf remove --duplicates`, and rebuild a corrupted SQLite/BDB `rpmdb` with:

```bash
sudo rpm --rebuilddb
```

- **Arch `pacman`**: If a crashed process left `/var/lib/pacman/db.lck` with no `pacman` PID running, remove the stale lock file and verify installed files with `pacman -Qk`.
- **Alpine `apk`**: Reconcile database state against `/etc/apk/world` with `apk fix`.

## Layer 4: File Extraction Conflicts and Maintainer Script Failures

Even after dependency resolution succeeds, `dpkg` or `rpm` can fail while unpacking files or running `postinst`/`%post` scripts.

### File Overwrite Conflicts

```text
dpkg: error processing archive /var/cache/apt/archives/foo_2.0_amd64.deb (--unpack):
 trying to overwrite '/usr/bin/foo-helper', which is also in package bar 1.0-1
```

This indicates a packaging bug: `foo 2.0` moved a file from `bar` without declaring `Breaks: bar (<< 1.1)` and `Replaces: bar (<< 1.1)`. In production, fix the package metadata and rebuild. For emergency recovery on a single host, upgrade `bar` first, or use `dpkg-divert` if an intentional local override is required.

### Debugging Failing Maintainer Scripts

When `postinst` or `prerm` exits non-zero, `dpkg` halts and marks the package `half-configured`:

```bash
# Inspect the exact maintainer script that failed
cat /var/lib/dpkg/info/<package>.postinst

# Re-run configuration with shell tracing enabled
sudo DPKG_MAINTSCRIPT_DEBUG=1 dpkg --configure <package>
```

For RPM scriptlets (`%pre`, `%post`, `%preun`), inspect the scriptlet body directly from the database:

```bash
rpm -q --scripts <package>
```

If a broken `%preun` or `prerm` script blocks upgrading or removing a package, fix the underlying condition (such as a missing systemd unit or read-only mount) rather than bypassing scripts with `--noscripts`, which leaves orphaned services or stale alternatives behind.

## Quick Triage Playbook

Run these read-only checks to pinpoint the failing layer across major distributions:

| Symptom | Debian / Ubuntu (`apt`/`dpkg`) | RHEL / Fedora (`dnf`/`rpm`) | Alpine (`apk`) | Arch (`pacman`) |
| :--- | :--- | :--- | :--- | :--- |
| Check active configuration | `apt-config dump` | `dnf config-manager --dump` | `cat /etc/apk/repositories` | `pacman-conf` |
| Audit database consistency | `dpkg --audit` | `rpm -Va --nofiles` | `apk info -vv` | `pacman -Dk` |
| Verify installed file hashes | `dpkg -V <pkg>` | `rpm -V <pkg>` | `apk audit` | `pacman -Qkk <pkg>` |
| Trace solver decisions | `apt-get -s --solver 3.0 install <pkg>` | `dnf install --assumeno --debugsolver <pkg>` | `apk add -s <pkg>` | `pacman -Sp <pkg>` |

Related chapters: [Creating a Custom Repository](04-creating-a-custom-repository.md) and [Case Study: How Debian’s Solver Works](05-case-study-debian-solver.md).
