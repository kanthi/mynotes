---
title: Fedora’s Koji Build System
---

# Fedora’s Koji Build System

While Debian's `buildd` network coordinates builds around archive-driven `wanna-build` states, Fedora, CentOS Stream, and RHEL build infrastructure runs on **Koji**. Koji is an RPC-driven build orchestration platform designed around **tags**, **targets**, and **immutable buildroots**—modeling multiple distribution releases, update streams, and multi-package side transitions inside a single database without duplicating binary storage.

## Core Architecture and Daemons

A Koji deployment consists of four core services backed by PostgreSQL and a shared content store (typically `/mnt/koji` over NFS or clustered storage):

1. **`koji-hub`**: The central XML-RPC / HTTPS server running under `httpd`/`mod_wsgi`. It owns all database state—tasks, builds, tags, targets, host capacities, and buildroot manifests—and enforces Kerberos, TLS client-certificate, or OIDC authentication.
2. **`kojid`**: Build daemons running on worker hosts across architectures (`x86_64`, `aarch64`, `ppc64le`, `s390x`). Each `kojid` polls `koji-hub` for pending tasks matching its architecture and channels (`default`, `createrepo`, `image`, `appliance`), invokes **`mock`** to build RPMs in an isolated `systemd-nspawn` chroot, and uploads artifacts and logs back to the hub.
3. **`kojira`**: The repository daemon. Whenever a package is tagged into or untagged from a build tag, `kojira` schedules `newRepo` tasks that run `createrepo_c` and `mergerepos_c` to regenerate DNF repository metadata for buildroots.
4. **`koji-web` and `koji` CLI**: The web dashboard and command-line client used by packagers and release engineers (`fedpkg` wraps `koji` for Fedora dist-git workflows).

## Tags, Targets, Inheritance, and Side Tags

Koji's defining abstraction is that **builds are immutable, while tags are mutable labels**. A package NEVRA (`Name-Epoch:Version-Release.Arch`, e.g., `bash-5.2.37-1.fc42.x86_64`) is built once and stored under `/mnt/koji/packages/bash/5.2.37/1.fc42/`. Promoting a package from testing to stable never recompiles or copies files; it simply moves a tag pointer in PostgreSQL.

- **Tags and Inheritance**: Tags form directed acyclic graphs. For example, `f42-build` inherits from `f42` (which inherits from `f42-updates` or `rawhide` during development) and adds buildroot-only macros and base packages (`@buildsys-build`).
- **Build Targets**: A target pairs a **build tag** (which packages are available in the buildroot) with a **destination tag** (where successful builds get tagged). Submitting `koji build f42 ...` looks up the `f42` target, compiles against `f42-build`, and tags the resulting RPMs into `f42-updates-candidate` (where **Bodhi** picks them up for QA gating).
- **External Repos**: Koji tags can attach external DNF repositories (`koji add-external-repo`) with priority ordering, allowing downstream rebuilds or Copr/CentOS Stream layers to resolve dependencies from upstream mirrors without importing every RPM into Koji's database.
- **Side Tags**: When a maintainer updates a core library (`python3.13`, `qt6`, `boost`) that breaks 40 downstream packages, pushing directly to `rawhide` breaks the compose. Instead, the maintainer creates an isolated **side tag**:

```bash
# Request an isolated side tag inheriting from f42-build
fedpkg request-side-tag --base-tag f42-build
# Output: Side tag 'f42-build-side-98412' created.

# Build the library into the side tag
fedpkg build --target=f42-build-side-98412

# Wait for kojira to regenerate the side tag's buildroot repo
koji wait-repo f42-build-side-98412 --build=libfoo-2.0.0-1.fc42

# Rebuild dependent packages against the new library inside the side tag
fedpkg build --target=f42-build-side-98412
```

Once all 40 packages build cleanly in `f42-build-side-98412`, Bodhi merges the entire side tag atomically into the main release stream.

## Inside a `kojid` Task and `mock` Bootstrap Chroots

When a packager runs `koji build f42 <git-url>#<commit>`, `koji-hub` creates a tree of subtasks:

1. **`build`**: Parent coordination task.
2. **`buildSRPMFromSCM`**: Clones the dist-git commit, fetches verified source tarballs from the lookaside cache (`sources` file), and constructs a `.src.rpm` inside a minimal chroot.
3. **`buildArch`** (one subtask per architecture): `kojid` generates a `mock` configuration matching the `f42-build` repo snapshot at task-creation time, invokes `mock`, and compiles binary `.rpm` and `-debuginfo` packages.
4. **`tagBuild`**: Tags the completed build into the target's destination tag (skipped for `--scratch` builds).

### How `mock` Guarantees Clean Buildroots

`mock` is Koji's local chroot/container builder. Modern Fedora (F41/F42+) `mock` defaults to **`--isolation=nspawn`** (`systemd-nspawn` with private network and PID namespaces) and **bootstrap chroots** (`--use-bootstrap-image` or `dnf5` inside a minimal bootstrap root).

Why does a bootstrap chroot matter? If a `kojid` host runs RHEL 9 (`rpm` 4.16, `dnf` 4) and builds a Fedora 42 package (`rpm` 4.20, `dnf5`, new Zstd payload compression or RPMDB SQLite format), running the host's `rpm` binary directly against the target chroot fails or corrupts the chroot's RPM database. `mock` solves this by first creating a tiny **bootstrap chroot** containing the target distro's own `dnf5` and `rpm`, and then using *that* `dnf5` to populate the actual buildroot.

### Reproducing a Koji Buildroot Locally

To debug a Koji failure locally with the exact same package set and macros:

```bash
# 1. Export the exact mock config for a Koji build tag or past buildroot ID
koji mock-config --tag=f42-build --arch=x86_64 -o f42-x86_64.cfg

# 2. Run a local mock rebuild of an SRPM offline after dependency install
mock -r ./f42-x86_64.cfg --isolation=nspawn --rebuild ./mypkg-1.4.2-1.fc42.src.rpm

# 3. Inspect a failed build inside the preserved chroot shell
mock -r ./f42-x86_64.cfg --shell
```

To test changes against Koji's real multi-architecture fleet without polluting tags, run a scratch build:

```bash
koji build --scratch f42 ./mypkg-1.4.2-1.fc42.src.rpm
```

> [!IMPORTANT]
> Always inspect `root.log` (dependency installation and `mock` setup) separately from `build.log` (`rpmbuild` compilation). Missing `BuildRequires` or macro expansion failures appear in `root.log` or `hw_info.log`, whereas compiler errors appear in `build.log`.

## Images, Containers, and `createrepo_c` Performance

Beyond RPMs, Koji orchestrates full OS artifacts:
- **`image-build` and Kiwi**: Fedora 41+ migrated cloud, live, and raw disk image builds to **Kiwi** (`koji kiwi-build`) running inside `kojid` `image` channels, replacing older Oz/ImageFactory pipelines for cleaner multi-arch and immutable (`bootc`/OSTree) support.
- **`buildContainer` (OSBS)**: Builds layered OCI images using RPMs sourced strictly from Koji's signed internal repositories rather than external registries.
- **`createrepo_c` and `mergerepos_c`**: Because `rawhide` contains over 70,000 RPMs, regenerating XML/SQLite metadata on every tag change would bottleneck the entire distribution. `kojira` runs `mergerepos_c` (C implementation) with delta/incremental metadata caching (`--koji` mode) to keep repo regeneration under tens of seconds.

## Failure Modes and Operational Pitfalls

- **Missing `wait-repo` race**: Submitting package B immediately after package A finishes `koji build` fails with `No matching package to install: 'libA-devel'` if `kojira` has not yet finished regenerating the `build` repo. Always chain dependent builds with `koji wait-repo <build-tag> --build=<nvr>`.
- **Architecture-specific `ExcludeArch` / `ExclusiveArch` mismatches**: If an SRPM declares `ExclusiveArch: x86_64` but the Koji package list or tag config restricts architectures differently, `buildArch` skips or fails with `No arches to build`.
- **Orphaned or blocked packages**: In Koji, a package must be explicitly added to a tag's package list (`koji add-pkg`) before it can be tagged there; tagging a blocked package (`koji block-pkg`) silently prevents inheritance from parent tags.
- **Disk exhaustion in `/var/lib/mock`**: Uncleaned failed `mock` chroots and `dnf5` caches rapidly fill worker NVMe volumes. Production `kojid` hosts run `mock --scrub=all` or `systemd-tmpfiles` timers alongside `kojid`'s `clean_delay` settings.
