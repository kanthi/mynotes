---
title: Debian’s Release Process
---

# Debian’s Release Process

Debian separates continuous package ingestion from release stabilization through a multi-suite promotion pipeline. Instead of cutting a release directly from a mutable trunk, Debian routes every upload through `unstable` (`sid`), gates migration into `testing` via the Britney2 solver, and freezes `testing` in four progressively stricter phases until zero Release-Critical (RC) bugs remain.

## Suite Topology and Package Flow

```text
  Maintainer Upload
         │
         ├──▶ experimental (opt-in staging, never auto-migrates)
         │
         ▼
     unstable (sid) ──[Britney2: age + RC bugs + dose3 + debci]──▶ testing (e.g., forky)
                                                                       │
                                                                 [Freeze + Release]
                                                                       ▼
     stable-security ──[point-release merge]──▶ proposed-updates ──▶ stable (e.g., trixie)
```

- **`experimental`**: Staging area for disruptive toolchain upgrades (new GCC, LLVM, or GNOME major releases) that would break `unstable` if uploaded directly.
- **`unstable` (`sid`)**: Permanent rolling intake suite. Binary packages are compiled across all release architectures by the [Debian buildd network](../11-automation-cicd-build-infrastructure/03-debian-buildd-network.md).
- **`testing`**: The next release candidate, continuously assembled from `unstable` by Britney2. Every package in `testing` must remain co-installable across all release architectures.
- **`stable`**: Frozen production release (e.g., Debian 13 `trixie`). Receives updates only via `stable-security` or `proposed-updates` (merged at point releases like `13.1`, `13.2`).

## Britney2 Migration Gating

Twice daily, the Release Team's **Britney2** engine evaluates whether source packages in `unstable` are eligible to migrate to `testing`. A package migrates only if all five gates pass:

1. **Ageing window**: Upload urgency determines minimum soak time in `unstable`: `low` (10 days), `medium` (5 days), `high` (2 days), `emergency` (0 days).
2. **Binary completeness**: All release architectures (`amd64`, `arm64`, `armhf`, `ppc64el`, `riscv64`, `s390x`) must have finished building the new binaries, and `arch:all` binaries must be present.
3. **Release-Critical (RC) bug count**: The candidate version in `unstable` must introduce zero *new* `critical`, `grave`, or `serious` bugs relative to the version currently in `testing`.
4. **Installability (`dose3`)**: Migrating the package must not render any package in `testing` uninstallable across any release architecture.
5. **Autopkgtest (`debci`) regression gate**: Running the package's own `debian/tests/control` suite—and the test suites of all reverse dependencies—must not regress compared to `testing`. A passing autopkgtest can also award an early migration bonus (reducing a 5-day wait to 2 days).

Inspect why a package is currently blocked from migrating to `testing` by querying Britney's published `excuses.yaml`:

```python
#!/usr/bin/env python3
import gzip
import urllib.request
import yaml  # pip install pyyaml

EXCUSES_URL = "https://release.debian.org/britney/excuses.yaml.gz"
TARGET_SOURCE = "openssl"

with urllib.request.urlopen(EXCUSES_URL, timeout=15) as resp:
    data = yaml.safe_load(gzip.decompress(resp.read()))

for item in data.get("sources", []):
    if item.get("item-name") == TARGET_SOURCE:
        print(f"Source: {TARGET_SOURCE} ({item.get('old-version')} -> {item.get('new-version')})")
        print(f"Candidate: {item.get('is-candidate')}")
        for reason in item.get("reason", []):
            print(f"  - Reason: {reason}")
        for excuse in item.get("excuses", []):
            print(f"  * {excuse}")
        break
```

> [!NOTE]
> Even if a package has `is-candidate: true`, Britney2 may hold it in `unstable` because migrating it together with a broken reverse dependency forms an unsolvable cluster. In that case, `excuses.yaml` lists the entangled packages under `dependencies`.

## Library Transitions and `binNMU` Waves

When a shared library bumps its SONAME (for example, `libssl3t64` -> `libssl4`), migrating the library alone would break every binary in `testing` linked against the old SONAME. Debian coordinates these via **transition trackers** (`ben`):

1. The maintainer uploads the new library to `experimental` and requests a transition slot from the Release Team (`reportbug release.debian.org`).
2. Once approved, the library enters `unstable`.
3. Rather than modifying source packages for hundreds of reverse dependencies, the Release Team schedules **binNMUs** (Binary-Only Non-Maintainer Uploads)—automated rebuilds that append `+b1`, `+b2` to the binary version (e.g., `1.2.3-1+b1`) against the new `-dev` headers.
4. Once every reverse dependency rebuilds and passes `debci`, Britney2 migrates the entire transition cluster into `testing` atomically.

## The Four-Stage Freeze Cycle

Every ~2 years (historically odd-numbered years: Debian 12 in 2023, Debian 13 `trixie` in 2025), the Release Team freezes `testing` in four stages:

| Stage | What Closes | What Remains Allowed |
| :--- | :--- | :--- |
| **1. Transition & Toolchain Freeze** | New library SONAME transitions, compiler/toolchain major bumps | Regular upstream uploads, leaf packages, bug fixes |
| **2. Soft Freeze** | New source packages entering `testing`, automatic removal exemptions | Existing packages with 10-day ageing; small targeted fixes |
| **3. Hard Freeze** | Automatic migration of **key packages** and packages without autopkgtests | Manual Release Team `unblock` requests for RC-bug fixes |
| **4. Full Freeze** | All automatic migrations into `testing` | Explicit Release Team `unblock` only (installer/RC blockers) |

During Hard and Full Freeze, maintainers fix RC bugs in `unstable` (or `testing-proposed-updates` if `unstable` already diverged) and file an `unblock` bug containing a minimal `debdiff`:

```bash
# Generate a clean source debdiff for a Release Team unblock request
debdiff foo_1.4.2-1.dsc foo_1.4.2-2.dsc > foo_1.4.2-2.debdiff
diffstat foo_1.4.2-2.debdiff
```

> [!TIP]
> Packages with passing, non-trivial `autopkgtest` suites retain automatic migration privileges longer during Soft Freeze. Investing in `debian/tests/control` directly reduces unblock bureaucracy.

## Point Releases and `proposed-updates`

After `testing` becomes `stable`, the distribution enters maintenance mode:

- **Security fixes** are prepared by the Debian Security Team, uploaded to `security-master`, and pushed immediately to `security.debian.org` (`<codename>-security`) with `+debNuX` version suffixes.
- **Non-security bug fixes** (installer fixes, hardware quirks, data updates like `tzdata`) are uploaded to `proposed-updates` and reviewed by the Stable Release Managers.
- Every 2–3 months, `proposed-updates` and accumulated `stable-security` packages are merged into `stable` as a **point release** (`13.1`, `13.2`), accompanied by rebuilt installation media (`debian-installer`) and updated cloud images.

## Common Release Process Failure Modes

- **Entangled transitions**: Uploading an uncoordinated SONAME bump to `unstable` locks unrelated packages behind a multi-week transition queue, stalling security or RC-bug fixes that share a build dependency.
- **Flaky autopkgtests**: Non-deterministic timing or network-dependent tests in `debci` cause Britney2 to block valid migrations of *upstream* libraries until maintainers file `debci` re-triggers or mark flaky tests `flaky` in `debian/tests/control`.
- **Version skew across `stable-security` and `proposed-updates`**: Uploading `1.0-1+deb13u1` to `proposed-updates` while `1.0-1+deb13u2` was already released on `stable-security` causes `dak` rejection or upgrade regressions if security patches are accidentally dropped.
- **Auto-removal cascades**: If a leaf or mid-stack package retains an RC bug for >30 days before Soft Freeze, Britney2 removes it (and all reverse dependencies) from `testing` to keep the release clean, catching downstream maintainers off guard.
