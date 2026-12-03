---
title: CI Pipelines for Distro Building
---

# CI Pipelines for Distro Building

Application CI pipelines compile a single repository into a container image or binary in a few minutes. Distribution CI pipelines orchestrate a directed acyclic graph (DAG) of hundreds or thousands of interdependent source packages across multiple CPU architectures (`x86_64`, `aarch64`, `riscv64`), assemble signed package repositories, build multi-gigabyte root filesystems and bootable ISOs, and verify them inside virtual machines—all while enforcing strict cryptographic separation between untrusted pull-request code and release signing keys.

## Why Distro CI Differs from Application CI

Three structural constraints shape every distribution pipeline:

1. **Inter-package dependency DAGs**: Updating `openssl` or `glibc` invalidates downstream shared-library consumers (`soname` bumps). A pipeline must compute affected packages, topologically sort build order, and feed newly built `.deb`/`.rpm`/`.pkg.tar.zst` outputs into subsequent stages via an ephemeral staging repository.
2. **Heterogeneous architectures**: Emulating `aarch64` or `riscv64` via `qemu-user-static` works for small userland packages, but compiling LLVM, GCC, or Chromium under QEMU user-mode emulation is 10x–30x slower and occasionally hits atomic/futex emulation bugs. Production pipelines route architecture-specific jobs to native bare-metal or cloud runners.
3. **Artifact scale and trust boundaries**: Source tarballs, debuginfo (`-dbgsym` / `-debuginfo`), and ISO images routinely exceed tens of gigabytes per run. Simultaneously, untrusted contributors submit merge requests that execute arbitrary `configure` and `Makefile` code, so signing keys must never exist on build runners.

## Five-Stage Production Pipeline Architecture

A resilient distribution CI pipeline separates validation, compilation, repository publishing, image assembly, and boot testing into distinct trust-bounded stages:

1. **Static Lint and Source Verification**: Validate packaging recipes (`lintian`, `rpmlint`, `namcap`, `shellcheck`), verify upstream source tarball digests against a content-addressed lookaside cache, and check SPDX license declarations.
2. **Affected-Package Resolution**: Diff the commit range, identify modified packages plus reverse build-dependencies when ABI-breaking headers or `soname`s change, and emit a dynamic build matrix.
3. **Hermetic Package Compilation**: Build each package in an isolated, offline sandbox (`--network=none`) pinned to `SOURCE_DATE_EPOCH`. Emit binary packages, debug symbols, `.buildinfo`, and SBOM/SLSA provenance metadata.
4. **Repository Assembly and Signing**: Upload verified artifacts to a staging repository, generate metadata (`Packages.gz`, `repomd.xml`, `.db.tar.zst`), and sign metadata on an isolated signing worker using an HSM or keyless OIDC/Sigstore identity.
5. **Image Construction and QEMU Smoke Tests**: Assemble the final rootfs or ISO with `mkosi`, `kiwi`, or `live-build`, boot it under QEMU/KVM with serial console capture, and assert systemd unit health (`systemctl is-system-running --wait`).

### Computing Topological Build Order

When multiple interdependent packages change in a single merge request, building them in parallel against stale repository packages fails. The dispatcher script below parses package metadata, builds a dependency graph with Python's `graphlib.TopologicalSorter` (standard library since Python 3.9), and outputs build waves that CI can execute concurrently within each wave:

```python
#!/usr/bin/env python3
"""Emit parallel build waves from a JSON package dependency manifest."""
import json
import sys
from graphlib import TopologicalSorter

# Example input: {"libfoo": [], "appbar": ["libfoo"], "baz": ["libfoo", "appbar"]}
manifest = json.load(sys.stdin)
sorter = TopologicalSorter(manifest)
sorter.prepare()

wave_num = 1
while sorter.is_active():
    ready = sorted(sorter.get_ready())
    print(f"wave={wave_num}: {' '.join(ready)}")
    for pkg in ready:
        sorter.done(pkg)
    wave_num += 1
```

Running this against a dependency graph guarantees `libfoo` completes and enters the local staging repository before `appbar` starts, while independent packages in the same wave fan out across parallel runners.

## Concrete Pipeline Implementation with `mkosi` and QEMU

For modern distributions, `mkosi` (v24+ / v25+) unifies package compilation, rootfs assembly, UKI (Unified Kernel Image) generation, and QEMU boot testing into a single declarative configuration. The GitHub Actions workflow below builds an `x86_64` image from local packages, boots it in QEMU/KVM, and verifies that the system reaches `running` state without failed units:

```yaml
name: Distro Build and Boot Verification

on:
  pull_request:
    branches: [main]
  push:
    branches: [main]

permissions:
  contents: read
  id-token: write

jobs:
  build-and-test:
    runs-on: ubuntu-24.04
    timeout-minutes: 45
    steps:
      - name: Checkout distro recipes
        uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Install build dependencies
        run: |
          sudo apt-get update
          sudo apt-get install -y --no-install-recommends \
            mkosi systemd-container qemu-system-x86 ovmf \
            dosfstools squashfs-tools zstd

      - name: Build packages and OS image offline-first
        env:
          SOURCE_DATE_EPOCH: ${{ github.event.head_commit.timestamp }}
        run: |
          mkosi --debug \
            --output-directory=out \
            --environment="SOURCE_DATE_EPOCH=$(git log -1 --pretty=%ct)" \
            build

      - name: Boot image in QEMU and verify systemd health
        run: |
          timeout 180s mkosi --directory=. --output-directory=out qemu \
            -nographic \
            -append "systemd.unit=multi-user.target console=ttyS0" \
            | tee boot.log
          grep -q "Startup finished" boot.log

      - name: Upload image artifacts
        if: github.ref == 'refs/heads/main'
        uses: actions/upload-artifact@v4
        with:
          name: distro-image-x86_64
          path: out/*.raw.zst
          retention-days: 14
```

> [!NOTE]
> GitHub-hosted `ubuntu-24.04` runners support nested KVM (`/dev/kvm`) on standard x86_64 runners when enabled, or fall back to TCG emulation. On self-hosted bare-metal runners with `/dev/kvm`, `mkosi qemu` boots a full kernel + `systemd` userspace in under 5 seconds.

## Caching, Lookaside Mirrors, and Runner Sizing

Distro builds are both CPU-bound (LTO linking) and I/O-bound (extracting thousands of small header files into fresh chroots).

- **Content-addressed lookaside cache**: Never point CI directly at upstream GitHub release tarballs or SourceForge mirrors during builds. Upstream tags can be force-pushed or rate-limited. Mirror every upstream tarball into an internal S3/HTTP lookaside store keyed by SHA-256 (`<pkg>/<filename>/sha256/<digest>/<filename>`).
- **`ccache` and `sccache` boundaries**: Compiler caches cut incremental PR build times by 60–80%, especially for C++ and Rust packages. However, **disable `ccache` on official release/reproducible builds** (`CCACHE_DISABLE=1`), because cache hits can mask compiler-flag changes or embed stale debug paths.
- **`tmpfs` build directories**: Mounting `/var/tmp/build` on `tmpfs` (or NVMe scratch RAID-0) eliminates `fsync` overhead from `dpkg` and `rpm` database writes.
- **Parallelism vs. cgroup memory limits**: `make -j$(nproc)` reads host `/proc/cpuinfo` rather than the container's cgroup memory limit. On a 64-core runner where each job container is capped at 8 GiB of RAM, `make -j64` on C++ templates or `rustc` invokes 64 concurrent linker/compiler processes and triggers an immediate OOM kill (`exit code 137`). Compute job parallelism from *available cgroup memory* (typically 1 job per 2 GiB of RAM for C++/Rust LTO):

```bash
# Respect cgroup v2 memory cap when sizing -j
mem_limit=$(cat /sys/fs/cgroup/memory.max 2>/dev/null || echo "max")
if [ "$mem_limit" != "max" ]; then
  max_jobs_by_mem=$(( mem_limit / (2 * 1024 * 1024 * 1024) ))
  [ "$max_jobs_by_mem" -lt 1 ] && max_jobs_by_mem=1
  cpus=$(nproc)
  JOBS=$(( cpus < max_jobs_by_mem ? cpus : max_jobs_by_mem ))
else
  JOBS=$(nproc)
fi
export MAKEFLAGS="-j${JOBS}"
```

## Signing and Supply-Chain Trust Boundaries

A compromised PR must never gain access to distribution repository signing keys. Enforce a strict two-tier runner split:

1. **Untrusted build tier**: Runs PRs and branch builds. Has no repository credentials, no GPG/HSM access, and no write access to production mirrors. Outputs packages, `.buildinfo`, and SLSA provenance into an immutable staging bucket.
2. **Trusted signing and publish tier**: Triggered only on protected `main`/release tags after human review or automated policy checks. Downloads staged artifacts, verifies provenance and checksums, signs repository metadata (`Release.gpg`, `repomd.xml.asc`, or Sigstore bundles), and atomically swaps mirror symlinks.

> [!CAUTION]
> Never store an unencrypted GPG private key in a CI secret variable accessible to pull-request workflows, and never publish repository metadata before all referenced `.deb`/`.rpm` files have finished uploading to the mirror. Partial uploads cause `404` or hash-mismatch errors for every `apt-get update` / `dnf upgrade` client.

For repository metadata formats and atomic mirror publication mechanics, see [Creating a Custom Repository](../06-package-management/04-creating-a-custom-repository.md). For SBOM generation and SLSA provenance attestation in distro pipelines, see [Distro SBOMs and SLSA Provenance](../15-modern-immutable-and-multiarch/03-distro-sboms-and-slsa-provenance.md).

## Common Pipeline Failure Modes

- **Metadata race conditions on concurrent merges**: Two pipelines finishing simultaneously and running `createrepo_c` or `apt-ftparchive` against the same directory corrupt `repomd.xml` or drop one another's packages. Serialize repository updates with a single-writer queue or lock (`flock` / distributed mutex) and publish via atomic directory symlinks.
- **Unpinned build environments**: Using `:latest` container tags causes builds to break silently when a base image updates `gcc` or `python`. Pin builder images by immutable SHA-256 digest (`debian@sha256:...`).
- **Silent test skips**: Build scripts that fall back to skipping unit tests when an optional test dependency is missing hide regressions. Pass explicit flags (such as Meson's `-Dtests=enabled` or Debian's `DEB_BUILD_OPTIONS=hardening=+all`) and fail on missing test harnesses.
