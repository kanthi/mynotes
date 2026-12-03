---
title: Fedora’s Six-Month Cycle
---

# Fedora’s Six-Month Cycle

Fedora operates a time-boxed, six-month release cadence (typically April and October) engineered to balance rapid upstream adoption with deterministic stabilization. Every release is supported for roughly 13 months—remaining active alongside `N-1` until approximately one month after `N+2` ships—providing a predictable upgrade window without multi-year backporting debt.

## Rawhide, Branching, and Stabilization Phases

```text
  Rawhide (continuous trunk, daily composes)
         │
         ├──[Branch Point: ~10 weeks before release]──▶ Branched (e.g., f43)
         │                                                  │
         │                                            [Beta Freeze + QA]
         │                                                  │
         │                                            [Final Freeze + Blocker Triage]
         │                                                  │
         ▼                                                  ▼
  Rawhide moves to f44                               Fedora 43 GA (f43 + updates)
```

- **Rawhide**: The rolling development branch where new compilers, kernels, and desktop stacks land daily. Rawhide uses Koji's `rawhide` tag and produces daily `pungi` composes.
- **Change Proposals**: Features are classified as **System-Wide Changes** (affecting multiple packages or core architecture, reviewed by FESCo—the Fedora Engineering Steering Committee) or **Self-Contained Changes** (isolated to one package/SIG).
- **Mass Rebuild**: Before branching, Fedora triggers a full rebuild of every RPM in Rawhide whenever GCC, `glibc`, or RPM build flags change. This surfaces FTBFS (Fails To Build From Source) regressions across ~24,000 source packages early.
- **Branching**: Roughly 10 weeks before GA, Release Engineering branches `f<N>` in Pagure/dist-git and Koji, decoupling Rawhide (`f<N+1>`) from the stabilizing release.
- **Beta and Final Freezes**: During freeze windows, automated `bodhi` pushes stop. Only updates resolving **Release-Blocking Bugs** (criteria-verified failures like unbootable ISOs or broken DNF upgrades) or approved **Freeze Exceptions** enter the compose.

## Bodhi, CI Gating, and `updates-testing`

Once a release ships, updates never land directly in the production `updates` repository. Instead, maintainers build in [Fedora's Koji build system](../11-automation-cicd-build-infrastructure/04-fedora-koji-build-system.md) and submit an advisory through **Bodhi**:

1. **Automated CI Gating**: Rawhide and Branched builds run through Fedora CI (Tier-0/Tier-1 RPM tests) and **openQA** (automated VM boot, installer, and desktop tests). Failed gating tests block Bodhi submission unless waived.
2. **`updates-testing` Soak**: Passed builds enter `updates-testing`. An update promotes to stable `updates` only after meeting either a minimum **karma** threshold (typically `+3` positive test reports from users/QA) or a minimum **soak time** (typically 7 days with zero negative karma `-1`).
3. **Critical Path Packages**: Core packages (`kernel`, `systemd`, `glibc`, `dnf5`, `NetworkManager`) have stricter karma and soak requirements and cannot bypass testing via time alone.

Query active `updates-testing` advisories or inspect a package's gating state using the Bodhi CLI or REST API:

```bash
# Inspect pending updates in updates-testing for Fedora 43
curl -s "https://bodhi.fedoraproject.org/updates/?releases=F43&status=testing&rows_per_page=5" \
  | jq -r '.updates[] | "\(.alias)\t\(.karma)\t\(.title)"'
```

## Side-Tags and `rpmautospec` Automation

Multi-package rebuilds (such as a Python or Rust toolchain bump) cannot be submitted one-by-one into Rawhide without breaking dependent builds in the shared buildroot. Maintainers request an isolated **Koji side-tag** via `fedpkg`:

```bash
# Create an isolated Koji side-tag, build interdependent packages, then merge via Bodhi
fedpkg request-side-tag
# Returns e.g. f44-build-side-98123
fedpkg build --target=f44-build-side-98123
koji wait-repo f44-build-side-98123 --build=libfoo-2.0-1.fc44
# Build reverse dependency in the same side-tag
fedpkg build --target=f44-build-side-98123
```

Modern Fedora spec files also eliminate merge conflicts in `Release:` and `%changelog` fields using **`rpmautospec`** (`%autorelease` and `%autochangelog`), computing release numbers and changelogs directly from dist-git commit history:

```spec
Name:           example-tool
Version:        2.4.0
Release:        %autorelease
Summary:        Example CLI utility

License:        MIT
Source0:        %{url}/archive/v%{version}/%{name}-%{version}.tar.gz

%description
Example CLI utility packaged with rpmautospec.

%changelog
%autochangelog
```

## Dual Delivery: DNF5 and Atomic `bootc` / OSTree

From the exact same RPM compose (`pungi`), Fedora publishes two consumption models:

- **Traditional Mutable Systems (`dnf5`)**: Fedora 41+ replaced Python-based `dnf` with C++-based `dnf5`, cutting metadata parsing and transaction memory overhead significantly while supporting `dnf5 system-upgrade` between `N` and `N+1` (or `N+2`).
- **Atomic / Immutable Images (`rpm-ostree` & `bootc`)**: Fedora Silverblue, Kinoite, CoreOS, and IoT assemble the same Koji RPMs into content-addressed OSTree commits and OCI `bootc` container images (`quay.io/fedora/fedora-bootc`). Users switch between `N` and `N+1` atomically via `bootc switch` or `rpm-ostree rebase`, with single-reboot rollback if hardware regressions appear.

## Common Six-Month Cycle Failure Modes

- **Side-tag omission in Rawhide**: Pushing a library with a bumped SONAME directly to `rawhide` without a side-tag leaves reverse dependencies uninstallable in `rawhide` composes until rebuilt, blocking openQA daily compose generation.
- **Mass Rebuild FTBFS cascades**: Compiler upgrades (for example, GCC 15/16 defaulting to stricter C23/C++23 diagnostics) trigger hundreds of simultaneous FTBFS bugs; unmaintained packages that remain FTBFS for two releases are automatically retired prior to branching.
- **Karma starvation in `updates-testing`**: Niche server or hardware-specific packages receive zero human karma, sitting in `updates-testing` for the full soak period unless automated Fedora CI tests supply gating confidence.
- **N-2 EOL upgrade cliff**: Skipping two consecutive releases (`N` -> `N+3`) is untested; `dnf5 system-upgrade` supports at most `N` -> `N+2` jumps, after which systems risk RPM scriptlet and `systemd` preset mismatches.
