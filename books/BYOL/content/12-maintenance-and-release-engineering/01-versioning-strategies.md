---
title: 'Versioning Strategies: Rolling, Point Releases, LTS'
---

# Versioning Strategies: Rolling, Point Releases, LTS

A distribution's versioning strategy is an engineering contract governing four competing constraints: ABI stability, repository mutability, security backporting cost, and hardware enablement cadence. Every choice in release engineering—from how `glibc` upgrades are scheduled to how `/etc/os-release` is formatted—derives from which of those four properties the distribution refuses to break.

## The Four Release Models

```text
Mutable Trunk (Rolling)  ───────▶  Curated Rolling  ───────▶  Point Release  ───────▶  LTS / Enterprise
  Arch Linux                       Debian Testing             Fedora (6 mo)            Debian Stable / LTS
  openSUSE Tumbleweed              Alpine edge                Ubuntu Interim           Ubuntu LTS / RHEL
  Zero backports                   Automated QA gate          Frozen ABI               5–10 yr backports
```

### Pure Rolling Releases

In a pure rolling model (Arch Linux, openSUSE Tumbleweed), there is a single active package tree. Upstream releases enter staging, undergo integration rebuilds for shared library SONAMEs, and land directly in the production repository.

- **Advantages**: Zero backporting overhead; immediate kernel and Mesa/LLVM hardware enablement; no major version upgrade cliffs.
- **Costs**: No ABI stability guarantee across weeks; partial upgrades are unsupported; automated QA (such as openQA or staging rebuilds) must catch regressions before users pull updates.

### Curated and Snapshot Rolling

Distributions like Debian `testing` and Alpine `edge` decouple ingestion from publication. Packages land in an unstable intake pool first and migrate to the curated stream only after passing ageing windows, installability checks, and automated integration tests. openSUSE Tumbleweed combines rolling intake with openQA-gated atomic snapshots, publishing a new `VERSION_ID` (`YYYYMMDD`) only when the full distribution image passes boot and desktop tests.

### Fixed Point Releases

Point releases (Fedora's 6-month cycle, Debian Stable's ~2-year cycle) freeze feature versions at a cut-off date. Once released, only bug fixes, security patches, and selected hardware enablement updates enter the stream.

Major version boundaries (`12` -> `13`, `42` -> `43`) are the only points where breaking ABI transitions—such as `glibc` major bumps, `usr`-merge migrations, or `time64_t` transitions—are permitted. Point releases (`12.1`, `12.2`) roll accumulated updates into refreshed installation ISOs without altering the base ABI.

### Long-Term Support (LTS) and Enterprise

LTS distributions extend a frozen point release for 5 to 10+ years (Ubuntu LTS: 5 years standard + 5–7 years ESM; RHEL: 10 years; Debian LTS: 5 years community-supported). Because upstream maintainers rarely support 8-year-old software, the distribution team assumes full responsibility for [backporting security patches](06-backporting-security-patches.md) without breaking third-party binary ABIs.

To support modern hardware on an aged userspace, LTS distributions pair a frozen userland with Hardware Enablement (HWE) kernel tracks or deliver immutable OCI/OSTree images (`bootc`) where the entire OS tree is versioned as a single digest.

| Property | Pure Rolling | Fixed Point Release | LTS / Enterprise |
| :--- | :--- | :--- | :--- |
| **Upstream Currency** | Days to weeks | 6–24 months behind at EOL | 2–10 years behind |
| **ABI Guarantee** | None | Strong within major version | Strict (kABI / symbol versioning) |
| **Security Delivery** | Upgrade to latest upstream | Mixed (upstream point + backport) | Pure CVE backporting |
| **Upgrade Risk** | Low per-update, high if neglected | High at major release boundary | Minimal until 5–10 yr migration |
| **Maintainer Effort** | Concentrated in rebuild automation | Concentrated in freeze & QA | Concentrated in CVE backporting |

## Distribution Identification: `/etc/os-release`

Modern Linux tooling (`systemd`, `dnf`, `apt`, container runtimes, vulnerability scanners) reads `/etc/os-release` (specified by freedesktop.org) to identify the distribution stream and support status. In 2025–2026 environments, `SUPPORT_END` (ISO `YYYY-MM-DD`) and `IMAGE_VERSION` are standard fields used by fleet compliance agents.

```ini
NAME="Example Linux"
VERSION="26.04 LTS (Cobalt)"
ID=example
ID_LIKE=debian
VERSION_ID="26.04"
VERSION_CODENAME=cobalt
BUILD_ID="20260418.1"
SUPPORT_END="2031-04-30"
HOME_URL="https://examplelinux.org/"
```

Rolling distributions omit `VERSION_ID` (or set `BUILD_ID` to a CalVer snapshot date like `20261203`), signaling to automation tools that there is no fixed release branch.

The following Python script parses `/etc/os-release` and evaluates whether a host is rolling, within support, or approaching EOL:

```python
#!/usr/bin/env python3
from datetime import date
from pathlib import Path
import shlex

def load_os_release(path: str = "/etc/os-release") -> dict[str, str]:
    data: dict[str, str] = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k] = "".join(shlex.split(v))
    return data

info = load_os_release()
print(f"Distro: {info.get('NAME')} ({info.get('ID')})")

if "VERSION_ID" not in info:
    print(f"Model: Rolling (build={info.get('BUILD_ID', 'continuous')})")
elif "SUPPORT_END" in info:
    eol = date.fromisoformat(info["SUPPORT_END"])
    days_left = (eol - date.today()).days
    state = "EOL" if days_left < 0 else f"{days_left} days remaining"
    print(f"Model: Fixed/LTS {info['VERSION_ID']} -> {state} (EOL {eol})")
else:
    print(f"Model: Fixed {info['VERSION_ID']} (no SUPPORT_END declared)")
```

## Package-Level Versioning Schemes

Distribution versioning operates at two layers: the **OS release** (CalVer such as `26.04` or sequential integers such as `13` / `43`) and individual **package versions**.

Package managers encode three distinct components in a package version string:

```text
[epoch:]upstream_version[-distro_revision]
  │          │                 │
  │          │                 └─ Patch/rebuild counter + disttag (e.g., 4+deb13u1, 2.fc43)
  │          └─────────────────── Upstream tag (e.g., 2.4.1, 1.0~rc1)
  └────────────────────────────── Emergency override integer (e.g., 1:)
```

### Tilde (`~`) for Pre-Releases

Both `dpkg` and `rpm` treat `~` as sorting *before* the empty string. Thus `1.0~rc1` sorts lower than `1.0`, allowing a distribution to ship release candidates during a freeze and cleanly upgrade to `1.0` without inventing fake `0.99` versions or bumping an epoch.

### Why Epochs Are Permanent Traps

An epoch (`1:2.0-1`) overrides all upstream version comparisons forever. Distributions use epochs only when an upstream project changes its versioning scheme downward (for example, moving from CalVer `20240101` to SemVer `1.0.0`) or when a broken update must be rolled back in-place. Once added to a package, the epoch can never be removed without breaking upgrades for every installed system.

Verify version ordering across package managers before publishing an update or security backport:

```bash
# Debian / Ubuntu (dpkg)
dpkg --compare-versions "1.0~rc2-1" lt "1.0-1" && echo "dpkg: pre-release sorts lower"
dpkg --compare-versions "1.0-1+deb13u1" gt "1.0-1" && echo "dpkg: security upload sorts higher"

# Fedora / RHEL (rpmdev-vercmp from rpmdevtools)
if command -v rpmdev-vercmp >/dev/null 2>&1; then
  rpmdev-vercmp "1.0~rc2-1.fc43" "1.0-1.fc43" || true
fi
```

## Common Versioning Failure Modes

- **Epoch pollution**: Adding `1:` to fix a packaging mistake forces every downstream derivative and third-party repository to carry `1:` permanently; otherwise, `Depends: foo (>= 2.0)` is satisfied by `1:1.0` unless the epoch is specified everywhere.
- **Security backport version collisions**: Uploading `1.2.3-1+deb13u1` to `stable-security` while `testing` still carries `1.2.3-1` causes upgrades from `stable` to `testing` to downgrade or stall. Security revisions must always sort strictly lower than the next release's version.
- **Unannounced EOL cliffs**: Point releases without `SUPPORT_END` metadata or automated upgrade prompts leave production fleets on unpatched repositories once mirrors archive the release.
- **CalVer ambiguity**: Using `YY.MM` for OS releases while forgetting timezone/freeze slips (e.g., shipping `26.04` in May) creates confusion unless the tag explicitly represents the planned release target rather than the build date.
