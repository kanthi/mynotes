---
title: 'Troubleshooting: Release Engineering Issues'
---

# Troubleshooting: Release Engineering Issues

Release engineering failures rarely happen inside a single compiler invocation; they emerge at the boundaries between builders, signing infrastructure, repository metadata generators, global CDN mirrors, and client package managers. Resolving these incidents quickly without corrupting downstream systems requires isolating which stage of the publishing pipeline broke and applying atomic, verifiable remediations.

## Failure Taxonomy and Diagnostic Entry Points

| Symptom on Client / CI | Likely Root Cause | First Diagnostic Command |
| :--- | :--- | :--- |
| `404 Not Found` or `Hash Sum mismatch` during `apt`/`dnf` update | Non-atomic mirror sync or stale CDN cache | `curl -sI https://mirror.example.org/repo/dists/stable/Release` |
| `EXPKEYSIG` / `GPG check FAILED` / `signature expired` | Rotated or expired release signing key | `gpg --show-keys /etc/apt/keyrings/distro.gpg` |
| `Release file expired (invalid since ...)` | Signing cron stopped or `Valid-Until` too short | `curl -s https://.../Release \| grep -E '^(Date\|Valid-Until):'` |
| Mass rebuild stalls on circular dependency | Bootstrap cycle in new compiler/library version | `tsort` / solver dry-run on build-requires graph |
| Upgraded system fails to boot or segfaults in dynamic linker | Unannounced ABI break without `soname` bump | `abidiff` or `ldd -r /usr/bin/<binary>` |

## Diagnosing Signing Key and Metadata Expiration Failures

### Expired or Rotated Release Keys

When a release key expires or is rotated without a transition window, every client update fails with signature verification errors. Inspect key expiration timestamps and subkey capabilities directly:

```bash
# Inspect key expiration and signing subkeys (GPG)
gpg --with-colons --show-keys /usr/share/keyrings/byol-archive-keyring.gpg | \
  awk -F: '$1 == "pub" || $1 == "sub" { print $1, $2, $5, $6, $7 }'
```

Field 2 (`e` = expired, `-` = valid), field 6 (creation epoch), and field 7 (expiration epoch) reveal whether the primary key or a signing subkey expired.

**Remediation**:
1. Never revoke an old key abruptly on the same day a new key is introduced. Sign the repository metadata with **both** the old and new keys (or ship the new key in a `keyring` package update) at least one release cycle before retiring the old key.
2. If an expired key already broke clients in the field, extend the subkey expiration date on the offline master key, re-export the public key, and publish an updated `keyring` package signed by the valid key if possible, alongside clear out-of-band instructions with the exact fingerprint.

### Stale `Valid-Until` Timestamps

Repository metadata carries `Date` and `Valid-Until` headers (see [Repository Structure and Metadata](../06-package-management/02-repository-structure-and-metadata.md)) to prevent freeze/replay attacks. If the signing pipeline halts over a weekend, clients reject valid mirrors.

```bash
# Verify Date vs Valid-Until on an APT Release file
curl -fsSL https://repo.example.org/dists/stable/InRelease | grep -E '^(Date|Valid-Until):'
```

**Remediation**: Ensure the metadata re-signing job runs independently of package uploads on a monitored schedule (e.g., every 6 hours with alerting if a run fails twice), and set `Valid-Until` to at least `7d`–`14d` for stable releases so transient builder outages do not lock out fleets.

## Fixing Mirror Desynchronization and Race Conditions

### Why `rsync` Causes `Hash Sum mismatch`

If a repository server updates files in place while a CDN or downstream mirror is mid-sync, a client can fetch the **new** `Packages.gz` / `primary.xml.gz` index while still hitting the **old** `.deb`/`.rpm` package file (or vice versa). The result is a transient `Hash Sum mismatch` or `404` during `apt update && apt upgrade`.

```text
Broken Non-Atomic Sync:
  1. Mirror fetches new Release (points to new Packages hash X)
  2. Client fetches new Release, requests Packages -> gets OLD Packages (hash Y)
  3. Client aborts: Hash Sum mismatch (expected X, got Y)

Atomic Content-Addressed Sync (Acquire-By-Hash + Two-Phase):
  1. Upload new .deb/.rpm blobs and by-hash/<sha256> metadata indices first
  2. Atomically flip Release / InRelease / repomd.xml last (or swap symlink)
  3. Prune unreferenced old blobs only after a grace window (e.g., 24 hours)
```

**Remediation**:
1. Enable `by-hash` metadata layout (`Acquire-By-Hash: yes` in `Release` for APT, or `createrepo_c --unique-md-filenames` for RPM/DNF). Every index version gets a unique filename derived from its hash, eliminating in-place overwrites.
2. Order sync scripts in two phases: push new pool packages and `by-hash` indices first, push `Release` / `InRelease` / `repomd.xml` second, and delete superseded files only after CDN TTLs expire.

> [!CAUTION]
> Never purge old package versions from mirrors immediately upon publishing a new point release. Long-running container builds and CI runners may have cached an index from 10 minutes earlier; keep superseded packages in `pool/` for at least 24–72 hours.

## Resolving Mass-Rebuild Dependency Cycles and Broken Upgrades

### Breaking Circular Build Dependencies

During a major toolchain or language runtime upgrade (e.g., Python 3.13, Perl, or `icu`), package `A` build-depends on `B`, while `B` build-depends on `A` (often via documentation or test suites). Automated topological sorting aborts with `cycle detected`.

```bash
# Detect cycles in a dependency edge list (pkg_a requires pkg_b)
tsort <<'EOF'
python-setuptools python-wheel
python-wheel python-flit-core
python-flit-core python-installer
python-installer python-flit-core
EOF
```

`tsort` exits non-zero and prints the exact cycle (`python-flit-core` <-> `python-installer`).

**Remediation**:
1. Introduce **build profiles / stage1 bootstrap flags** (e.g., Debian `<!nocheck> <!nodoc>`, Arch `--nocheck`, RPM `--without tests`) to build `A` without optional test/doc dependencies first.
2. Build `B` against `stage1-A`.
3. Rebuild `A` cleanly with full tests and documentation enabled, then discard `stage1-A`.

### Emergency Rollback of a Broken Release

When a broken package slips past QA into `stable` (for example, an unannounced `soname` bump or a broken `systemd` unit), **never** delete the package and force clients to downgrade manually—most package managers refuse automatic downgrades unless `Epoch` is incremented or a higher version is published.

Compare the two safe recovery paths:

1. **Forward fix (preferred)**: Revert the offending commit in dist-git, increment the package release revision (`1.4.2-3` -> `1.4.2-4`), rebuild, and push. Clients upgrade cleanly without epoch pollution.
2. **Epoch bump (last resort)**: If an upstream version jump (`2.0.0`) must be reverted to `1.9.4`, bump `Epoch: 1` (`1:1.9.4-1` > `0:2.0.0-1`). Document the epoch permanently, because `Epoch` can never be removed once published (see [Versioning Strategies](01-versioning-strategies.md)).

> [!IMPORTANT]
> Before publishing any emergency fix, run `abidiff` against the last known-good build (see [Backporting Security Patches](06-backporting-security-patches.md)) and verify clean installation plus upgrade paths inside an ephemeral container (`systemd-nspawn` or `podman`) against a snapshot of the `stable` repo.
