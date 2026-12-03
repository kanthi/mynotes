---
title: Debian’s buildd Network
---

# Debian’s buildd Network

Debian ships tens of thousands of source packages across officially supported architectures (`amd64`, `arm64`, `armhf`, `i386`, `ppc64el`, `riscv64`, `s390x`, plus `loong64` and ports). Maintainers rarely own hardware for every target architecture; instead, they upload a source package once, and Debian's distributed autobuilder infrastructure—the **`buildd` network**—compiles binary packages for every applicable architecture in isolated sandboxes.

Understanding how `dak`, `wanna-build`, `buildd`, and `sbuild` interact reveals how a large multi-architecture distribution coordinates dependency resolution, handles circular bootstraps, and guarantees that published `.deb` archives match clean-room builds.

## End-to-End Architecture

A Debian upload moves through four decoupled components:

1. **`dak` (Debian Archive Kit)**: Validates the maintainer's PGP signature on the `.changes` and `.dsc` files, verifies source tarball checksums, and ingests the source package into the archive database (typically `unstable` / `sid`, or `experimental`).
2. **`wanna-build`**: A central PostgreSQL-backed state machine and scheduler. After `dak` publishes updated `Sources` and `Packages` indices, `wanna-build` evaluates which source packages need compilation on each architecture and tracks their exact lifecycle state.
3. **`buildd` daemons**: Distributed worker hosts (bare-metal servers or VMs per architecture) that poll `wanna-build` over SSH/TLS, claim a build job, invoke `sbuild`, and mail or upload the resulting `.changes`, `.deb`, and `.buildinfo` files back to the `dak` incoming queue.
4. **`sbuild`**: The per-job sandbox runner that creates a clean minimal `buildd` root filesystem, installs declared `Build-Depends` via `apt-get`, runs `dpkg-buildpackage`, records the build log and `.buildinfo`, and tears down the sandbox.

> [!NOTE]
> Since Debian Stretch and enforced strictly in modern releases (Bookworm, Trixie, Forky), maintainer-built binary `.deb` uploads for `any` architectures are rejected for archive inclusion (`source-only uploads`). Even `amd64` binaries are compiled by `buildd` machines so every binary in the archive originates from a clean, logged autobuilder environment.

## The `wanna-build` State Machine

`wanna-build` tracks every `(source_package, version, architecture)` tuple through a deterministic set of states:

| State | Meaning | Next Transition |
| :--- | :--- | :--- |
| **`Needs-Build`** | Source is newer than existing binaries and all `Build-Depends` are installable. | Claimed by a `buildd` -> `Building` |
| **`BD-Uninstallable`** | `dose-builddebcheck` determined that one or more `Build-Depends` cannot currently be satisfied on this architecture. | Re-evaluated on repo update -> `Needs-Build` |
| **`Building`** | A `buildd` host has locked the package and started `sbuild`. | Build finishes -> `Built` or `Attempted` |
| **`Built`** | `sbuild` succeeded and the signed `.changes` was uploaded to `dak`. | `dak` accepts upload -> `Installed` |
| **`Uploaded`** | Build succeeded; `.changes` is awaiting `dak` processing. | `dak` accepts -> `Installed` |
| **`Attempted`** | `sbuild` failed (FTBFS: Fails To Build From Source) and logged the error. | Maintainer uploads fix or `wanna-build` retries |
| **`Dep-Wait`** | Manually or automatically held until a specific versioned dependency enters the archive. | Dependency satisfied -> `Needs-Build` |
| **`Not-For-Us`** | Package `Architecture:` field excludes this host architecture (e.g., `Architecture: amd64` on `riscv64`). | Terminal for that version |

Before marking a package `Needs-Build`, `wanna-build` runs **`dose-builddebcheck`**, a SAT-based co-installability solver, against the architecture's current `Packages` index. This prevents `buildd` workers from wasting CPU cycles spinning up chroots for packages whose build dependencies are temporarily broken mid-transition.

## How `sbuild` Isolates and Executes a Build

On each `buildd` worker, `sbuild` executes a strict, repeatable sequence:

1. **Snapshot or unpack a minimal `buildd` chroot**: Historically managed via `schroot` with LVM snapshots or `overlayfs`, modern 2025–2026 Debian `sbuild` deployments increasingly use **`--chroot-mode=unshare`** with `mmdebstrap`-generated tarballs, eliminating setuid `schroot` helpers and root-owned daemons.
2. **Satisfy build dependencies**: `sbuild` creates a dummy metapackage (`sbuild-build-depends-main-dummy`) listing the source package's `Build-Depends` and `Build-Depends-Arch` (or `Build-Depends-Indep` for arch-all builds) and resolves it with `apt-get`.
3. **Compile offline**: `dpkg-buildpackage -B` (binary-arch only) or `-A` (binary-indep only) runs as an unprivileged `sbuild` user inside the sandbox with network access disabled.
4. **Emit artifacts and `.buildinfo`**: On success, `sbuild` collects `.deb`, `.ddeb` (debug symbols), `.buildinfo`, and `.changes`, runs `lintian` if configured, and discards the ephemeral filesystem layer.

### Reproducing a `buildd` Environment Locally

Developers reproduce `buildd` failures locally without root privileges using `mmdebstrap` and `sbuild` in `unshare` mode (supported out of the box on Debian Trixie/Forky):

```bash
# 1. Create a minimal unprivileged buildd tarball once (~250 MB)
mkdir -p ~/.cache/sbuild
mmdebstrap --variant=buildd --skip=output/dev \
  trixie ~/.cache/sbuild/trixie-amd64.tar.zst \
  https://deb.debian.org/debian

# 2. Build a source package identically to an official buildd
sbuild \
  --chroot-mode=unshare \
  --chroot="$HOME/.cache/sbuild/trixie-amd64.tar.zst" \
  --dist=trixie \
  --arch-any \
  --no-arch-all \
  ./mypkg_1.4.2-1.dsc
```

> [!TIP]
> Passing `--no-arch-all --arch-any` mirrors how architecture-specific `buildd` daemons run `dpkg-buildpackage -B`. Many packaging bugs occur when `override_dh_auto_test` or `debian/*.install` assumes `Architecture: all` packages are built in the same invocation as `Architecture: any` binaries.

## Multi-Architecture Nuances, Build Profiles, and `binNMU`

Debian's `buildd` network handles three recurring distribution-scale problems without requiring maintainer source edits:

- **Arch-indep (`all`) vs. Arch-dep (`any`) split**: Architecture-independent packages (`-doc`, `-data`, pure Python) are built once on a designated `all` builder (`dpkg-buildpackage -A`), while every other architecture runs `-B`.
- **Build Profiles (`<!nocheck>`, `<!stage1>`, `<!cross>`)**: Circular build dependencies (such as `gcc` needing `glibc` headers, or `python3` depending on `sphinx` for docs) are broken during architecture bootstrapping by passing `--profiles=stage1,nocheck` to `sbuild`. Conditional dependencies annotated with `<!stage1>` in `debian/control` are skipped during the bootstrap pass.
- **Binary-only Non-Maintainer Uploads (`binNMU`)**: When a shared library bumps its `soname` (for example, `libssl3t64` or `libicu76`), hundreds of reverse dependencies must be recompiled without modifying source code. Release managers schedule a `binNMU` in `wanna-build` (`wb nmu ...`), which instructs `sbuild` to prepend a synthetic changelog entry with a `+b1` (or `+b2`) version suffix and rebuild the binary packages cleanly.

## Failure Modes and Operational Pitfalls

- **`BD-Uninstallable` transition deadlocks**: During large transitions (Python minor version bumps, Perl, or 64-bit `time_t` ABI transitions), two packages may mutually depend on each other's newly transitioned binary. Release teams break these cycles manually with `Dep-Wait` hints, temporary `stage1` build-profile builds, or staged uploads to `experimental`.
- **Network-dependent test suites**: Upstream `pytest` or `cargo test` suites that query DNS or external HTTP endpoints pass on developer laptops but fail on `buildd` workers where outbound networking is blocked. Fix by mocking endpoints or patching tests, never by requesting network access on builders.
- **Architecture-specific FTBFS**: Packages that pass on `amd64` frequently fail on `armhf` (32-bit `time_t` / pointer size assumptions), `ppc64el` (vector alignment or `char` signedness—`char` is unsigned by default on ARM and PowerPC, signed on x86), or `riscv64` (long compile times hitting `sbuild` inactivity timeouts). Adding `-fsigned-char` or increasing `--inactivity-timeout` diagnoses these quickly.
- **Chroot drift on long-lived workers**: If a `buildd` updates its base tarball infrequently, `apt-get upgrade` inside every job slows builds down. Production `buildd` hosts refresh base tarballs nightly via `mmdebstrap` or `sbuild-update`.
