---
title: Backporting Security Patches
---

# Backporting Security Patches

Stable Linux distributions guarantee **ABI and behavioral stability** across the lifetime of a release. Upgrading `openssl` from `3.0.x` to `3.4.0` or `postgresql` from `15` to `17` mid-release would break third-party binaries, alter configuration schemas, and invalidate user workflows. Instead of shipping major upstream releases, distribution security teams **backport**: they extract the minimal upstream fix for a vulnerability and adapt it to the older version frozen in the stable branch.

## Triage: Evaluating CVEs in Distribution Context

A CVE score published by NVD or upstream does not automatically dictate urgency inside a specific distribution. Triage must evaluate **reachability** under the distribution's exact build configuration:

1. **Compile-time exposure**: Was the vulnerable feature disabled at `./configure` time (e.g., `--without-ldap`, `--disable-x11`)? If the code is not compiled into the binary, mark the CVE `not-affected` with justification.
2. **Toolchain and runtime mitigations**: Do `-fstack-protector-strong`, `_FORTIFY_SOURCE=3`, `RELRO`, CFI, or default `seccomp` profiles convert a remote code execution bug into a controlled abort or make it unreachable?
3. **Exploitability signals**: Combine CVSS v4.0 base metrics with **EPSS** (Exploit Prediction Scoring System) and **CISA KEV** (Known Exploited Vulnerabilities) to prioritize patches that are actively exploited in the wild.

> [!NOTE]
> Track triage decisions in machine-readable formats such as **OSV** (Open Source Vulnerabilities) or **OpenVEX** so downstream container scanners (`trivy`, `grype`) do not raise false-positive alarms on backported or non-applicable CVEs. See [Distro SBOMs and SLSA Provenance](../15-modern-immutable-and-multiarch/03-distro-sboms-and-slsa-provenance.md).

## Embargoed Disclosures and Coordinated Release

High-impact vulnerabilities affecting core components (kernel, `glibc`, `sudo`, `openssh`, `systemd`) are frequently shared under embargo via private security lists (such as `distros@vs.openwall.org` or vendor PSIRTs) 7 to 21 days before public disclosure.

Handling embargoed patches requires strict operational hygiene:
- **Air-gapped or private staging**: Build and test embargoed packages only on private, access-controlled builders. Never push patches, commit messages, or CVE identifiers to public Git branches or public CI logs before the embargo lifts.
- **Minimal metadata**: Avoid descriptive filenames like `fix-heap-overflow-in-auth.patch` in public build queues until coordination time.
- **Synchronized publication**: At the agreed UTC timestamp, push signed packages to security repositories, publish the distribution security advisory (DSA/RHSA/USN), and update VEX/OSV feeds simultaneously.

## Technical Mechanics of Backporting

Backporting begins with locating the exact upstream fixing commit—not an entire release tarball—and isolating any prerequisite commits it depends on (such as a helper function introduced two months earlier).

### Isolating and Adapting the Upstream Fix

Suppose the stable distribution ships `foo-2.4.1`, while upstream fixed `CVE-2025-XXXX` on `main` (`2.7.0-dev`):

```bash
# Clone upstream and inspect the fixing commit
git clone --filter=blob:none https://example.org/foo.git
cd foo
git show --stat 9a4f1c2d

# Create a local branch at the distro's frozen base tag
git checkout -b backport-2.4.1 v2.4.1

# Attempt a clean cherry-pick (-x records the upstream commit SHA)
git cherry-pick -x 9a4f1c2d
```

When `git cherry-pick` hits conflicts because surrounding code refactored between `2.4.1` and `2.7.0`:
1. Inspect `git log -p v2.4.1..9a4f1c2d -- path/to/file.c` to see whether internal helper functions were renamed or error-handling macros changed.
2. Adapt the fix using `2.4.1`'s existing idioms rather than pulling in unrelated refactoring commits.
3. Export a clean, self-contained patch file with origin headers (matching DEP-3 / dist-git conventions, see [Specifying Sources and Patches](../07-package-build-pipeline/01-specifying-sources-and-patches.md)):

```bash
git format-patch -1 HEAD --stdout > CVE-2025-XXXX.patch
```

Include structured patch headers at the top of `CVE-2025-XXXX.patch`:

```text
From: Security Team <security@example.org>
Subject: [PATCH] parser: validate chunk length before allocation (CVE-2025-XXXX)
Origin: upstream, https://example.org/foo/commit/9a4f1c2d
Bug-CVE: CVE-2025-XXXX
Applied-Upstream: 2.7.0

Backported to 2.4.1 by replacing `parse_err()` with `log_error_and_exit()`.
```

### Managing Patch Series with Quilt

For packages maintained with a stacked patch queue (such as Debian `3.0 (quilt)` or Alpine `aports`), use `quilt` to apply, refresh, and order patches cleanly:

```bash
export QUILT_PATCHES=debian/patches
quilt import ../CVE-2025-XXXX.patch
quilt push
# Resolve any fuzz or offsets, then refresh the patch cleanly
quilt refresh -p ab --no-timestamps --no-index
```

## Verifying ABI Compatibility After Patching

A security patch must never silently alter public symbol signatures, struct layouts, or enum values in shared libraries. Run `libabigail`'s `abidiff` between the previous stable binary package and the newly patched build before releasing:

```bash
# Extract baseline and patched shared libraries
abidw --out-file baseline.abi /tmp/old-pkg/usr/lib/libfoo.so.2
abidw --out-file patched.abi  /tmp/new-pkg/usr/lib/libfoo.so.2

# Fail if any public symbol or type layout changed
abidiff baseline.abi patched.abi
echo "abidiff exit code: $?"
```

An exit code of `0` confirms zero ABI changes. Any non-zero bitmask indicates added, removed, or layout-altered symbols that would break dynamically linked applications in the field.

> [!WARNING]
> Never add fields to a public `struct` exposed in `/usr/include` during a security backport. Even if the new field is appended at the end, callers allocating the struct on the stack or embedding it inside their own structs will suffer silent memory corruption.

## Failure-Mode Analysis

### Incomplete Backports Missing Sibling Code Paths

- **Mechanism**: Upstream fixes a bounds check in a refactored unified parser (`parse_frame()`), whereas the older distro version still has two separate code paths (`parse_v1_frame()` and `parse_v2_frame()`). Cherry-picking the patch onto `parse_v1_frame()` leaves `parse_v2_frame()` vulnerable.
- **Mitigation**: Always grep the older codebase for every caller and sibling implementation of the affected logic, and write a unit/regression test exercising the exact reproducer against the patched binary.

### Unpatched Vendored and Static Dependencies

- **Mechanism**: A Go, Rust, or C/C++ application embeds a vulnerable library via `vendor/`, `Cargo.lock`, or bundled `third_party/` directories. Patching the system `zlib` or `libexpat` package leaves the application vulnerable because it never dynamically links to `/usr/lib`.
- **Mitigation**: Enforce unbundling policies during packaging where feasible; maintain a SBOM inventory mapping every binary to its vendored dependencies so security teams know which applications require rebuilds or lockfile patches.

### Subtle Behavior Regressions from Missing Prerequisites

- **Mechanism**: The fixing commit assumes a lock is held or a pointer was already normalized by an earlier commit that is absent in the stable branch, causing deadlocks or null-pointer dereferences in production.
- **Mitigation**: Run the full upstream test suite plus distribution integration tests in a clean environment, and stage the update in a `-security-proposed` or `-testing` channel for smoke testing whenever the patch touches concurrency or state machines.
