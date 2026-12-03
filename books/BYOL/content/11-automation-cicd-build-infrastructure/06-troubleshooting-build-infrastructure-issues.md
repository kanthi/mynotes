---
title: 'Troubleshooting: Build Infrastructure Issues'
---

# Troubleshooting: Build Infrastructure Issues

Production distribution build farms fail at the boundaries between ephemeral sandboxes, scheduler state machines, cross-architecture emulation, and distributed artifact stores. Diagnosing these failures requires isolating whether a fault originates in the package source, the container runtime, the repository metadata pipeline, or the host kernel.

## Symptom-to-Root-Cause Triage Matrix

| Observed Symptom | Primary Suspect Subsystem | First Diagnostic Command |
| :--- | :--- | :--- |
| Build exits `137` or `cc1plus` killed silently | Cgroup v2 memory/OOM limit or host `/tmp` tmpfs exhaustion | `cat /sys/fs/cgroup/memory.events` and `df -h /tmp` |
| `Operation not permitted` on `mknod`, `mount`, or `unshare` | Missing user-namespace `subuid`/`subgid` range or seccomp profile | `cat /etc/subuid` and `grep Seccomp /proc/self/status` |
| `Dep-Wait` or `Needs-Build` deadlock across 2+ packages | Circular build dependency or uncoordinated SONAME transition | `dose-builddebcheck` / `dnf repoquery --whatrequires` |
| `Exec format error` inside arm64/riscv64 chroot | `binfmt_misc` missing `F` (fix-binary) flag in container namespace | `cat /proc/sys/fs/binfmt_misc/qemu-aarch64` |
| Random TLS failures or `make: Clock skew detected` | Host NTP drift or stale `SOURCE_DATE_EPOCH` leakage | `timedatectl status` and `env \| grep SOURCE_DATE` |
| `404 Not Found` on freshly built dependency | Mirror/repo metadata (`Packages`/`repodata`) sync race | Compare `repomd.xml` / `InRelease` timestamp vs pool |
| Non-deterministic cache hits with corrupt debug symbols | `ccache`/`sccache` missing `-fdebug-prefix-map` | `ccache -s -v` and `readelf --debug-dump=info` |

## Ephemeral Build Sandbox Failures

Modern builders (`sbuild` with `unshare` backend, Fedora `mock` with `systemd-nspawn` or `podman`, Alpine `abuild` in rootless containers) rely on Linux namespaces, overlayfs, and cgroup v2 limits. Unlike long-lived chroots, ephemeral workers fail cleanly—often leaving zero persistent logs inside the sandbox unless captured by the supervisor.

### Cgroup v2 OOM Kills and Tmpfs Exhaustion

Parallel LTO (`-flto=auto`) links for Chromium, LLVM, or Rust crates routinely spike above 32 GiB of RSS. When a build worker hits its cgroup memory ceiling, the kernel OOM killer terminates `ld` or `rustc` with exit status `137` (`SIGKILL`), while the build log often prints only `collect2: fatal error: ld terminated with signal 9`.

Inspect cgroup v2 memory pressure and OOM events on the worker host immediately after a suspicious `137` exit:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Inspect cgroup v2 memory limits and OOM counters for a systemd build unit
UNIT="${1:-build-worker.slice}"
CG_PATH="/sys/fs/cgroup/$(systemctl show -p ControlGroup --value "$UNIT")"

if [[ ! -d "$CG_PATH" ]]; then
  echo "Cgroup path not found: $CG_PATH" >&2
  exit 1
fi

echo "=== Memory Configuration ($UNIT) ==="
printf "memory.max:  %s\n" "$(cat "$CG_PATH/memory.max")"
printf "memory.high: %s\n" "$(cat "$CG_PATH/memory.high")"
printf "memory.peak: %s\n" "$(cat "$CG_PATH/memory.peak" 2>/dev/null || echo 'n/a')"

echo "=== OOM & Pressure Events ==="
cat "$CG_PATH/memory.events"
cat "$CG_PATH/memory.pressure"
```

If `oom_kill` in `memory.events` is non-zero, either raise `MemoryMax` for heavy-build worker queues or cap linker parallelism via `LDFLAGS="-Wl,--no-keep-memory"` and `CARGO_BUILD_JOBS` / `CMAKE_BUILD_PARALLEL_LEVEL`.

> [!WARNING]
> Putting `/var/lib/mock` or `/var/cache/sbuild` on `tmpfs` accelerates I/O, but an unquoted `tmpfs` defaults to 50% of host RAM. A single Rust or C++ debug build generating 15 GiB of `.o` files can silently consume RAM needed by the linker and trigger a host-wide OOM kill.

### User Namespaces, Rootless Containers, and Seccomp

Since 2024, rootless `unshare` (`sbuild --chroot-mode=unshare`, `podman`, `bwrap`) has largely replaced `setuid` root chroots. Rootless sandboxes fail when:

1. `/etc/subuid` or `/etc/subgid` lacks a contiguous 65,536-ID allocation for the builder service account (`_sbuild`, `mockbuild`, or `gitlab-runner`).
2. AppArmor on Ubuntu 24.04+ / Debian 13+ restricts unprivileged user namespaces (`kernel.apparmor_restrict_unprivileged_userns=1`).
3. Seccomp filters block `io_uring_setup`, `clone3`, or `landlock_create_ruleset` used by newer toolchains and Go/Rust runtimes.

Verify user-namespace and filesystem readiness from the exact builder service user:

```bash
# Run as the builder user (e.g., sudo -u mockbuild bash)
unshare --user --map-root-user --mount --pid --fork /bin/true \
  && echo "unshare OK" \
  || echo "unshare BLOCKED: check subuid/subgid and AppArmor userns sysctl"

# Check kernel sysctls affecting rootless sandboxes
sysctl -n kernel.unprivileged_userns_clone 2>/dev/null || true
sysctl -n kernel.apparmor_restrict_unprivileged_userns 2>/dev/null || true
```

## Scheduler Deadlocks and Repository Sync Races

Distributed orchestrators such as [Debian's buildd network](03-debian-buildd-network.md) and [Fedora's Koji](04-fedora-koji-build-system.md) decouple source submission from binary compilation. Most multi-package outages stem from dependency graph cycles or asynchronous metadata propagation.

### Breaking Dependency Cycles (`Dep-Wait` / `Needs-Build`)

When Package A (`Build-Depends: libb-dev`) and Package B (`Build-Depends: liba-dev`) bump SONAMEs simultaneously, both enter `Dep-Wait` indefinitely. Automated schedulers cannot solve cyclic build-order bootstrapping without human intervention.

Resolve cycles using one of three mechanisms:

- **Build Profiles (`<!stage1>`)**: In Debian (`dpkg-checkbuilddeps -P stage1`) or RPM (`--without docs --with bootstrap`), compile Package A with minimal features to break the cycle, upload, build Package B, then rebuild Package A cleanly.
- **Side Tags / Staging Repos**: In Koji (`koji wait-repo --build=...` inside a `fedpkg request-side-tag` tag) or Arch `[staging]`, isolate interdependent rebuilds from the main repository until the entire graph closes.
- **Bootstrap Binaries**: Temporarily inject a bootstrap binary package into the buildroot tag, then immediately schedule a self-hosted rebuild (`binNMU` / bump release) so no unverified binary remains in production.

### Repository Metadata Sync Races

A frequent failure in custom CI pipelines occurs when a worker uploads `.deb` or `.rpm` artifacts to object storage, triggers `createrepo_c` or `apt-ftparchive`, and immediately dispatches downstream builds. If CDN caches or worker mirrors serve a stale `repomd.xml` alongside updated primary XML blobs—or a new `InRelease` before all `Packages.xz` files finish uploading—builders fail with `Hash Sum mismatch` or `404 Not Found`.

Always publish repository metadata atomically using immutable directory snapshots and a final symlink or manifest swap:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Atomic RPM/APT metadata publication pattern
REPO_ROOT="/srv/repos/distro/x86_64"
STAGE_DIR="$(mktemp -d "${REPO_ROOT}/.staging.XXXXXX")"
trap 'rm -rf "$STAGE_DIR"' EXIT

# 1. Copy/hardlink pool packages into staging and generate fresh metadata
cp -al "${REPO_ROOT}/packages" "${STAGE_DIR}/packages"
createrepo_c --update --workers 4 "${STAGE_DIR}"

# 2. Sign repomd.xml while still hidden from workers
gpg --batch --yes --detach-sign --armor "${STAGE_DIR}/repodata/repomd.xml"

# 3. Swap current symlink atomically (POSIX rename of symlink via -T)
ln -sfn "${STAGE_DIR}" "${REPO_ROOT}/current.new"
mv -Tf "${REPO_ROOT}/current.new" "${REPO_ROOT}/current"
trap - EXIT
```

> [!IMPORTANT]
> Never run `createrepo_c` or `dpkg-scanpackages` in-place against a directory actively served over HTTP to build workers. Even a 2-second metadata rewrite window causes parallel `dnf` or `apt` workers to observe mismatched checksums.

## Cross-Architecture Emulation (`binfmt_misc` and QEMU)

Building `aarch64` or `riscv64` packages on `x86_64` runners via `qemu-user-static` introduces subtle kernel and ABI failure modes that never appear on native hardware.

### Missing `F` (Fix-Binary) Flag in `binfmt_misc`

When a container or `systemd-nspawn` chroot launches an `aarch64` binary, the kernel checks `/proc/sys/fs/binfmt_misc/qemu-aarch64`. Without the `F` flag, the kernel attempts to open `/usr/bin/qemu-aarch64-static` *inside the container's mount namespace*. If the target chroot does not contain that exact host binary path, execution fails immediately with `exec /bin/sh: exec format error`.

With `F` enabled, the kernel opens the interpreter binary at registration time on the host and keeps the file descriptor pinned, making it available inside every chroot and container automatically.

Verify `binfmt_misc` registration flags across all architectures:

```python
#!/usr/bin/env python3
from pathlib import Path

binfmt_dir = Path("/proc/sys/fs/binfmt_misc")
for entry in sorted(binfmt_dir.glob("qemu-*")):
    text = entry.read_text()
    flags_line = next((l for l in text.splitlines() if l.startswith("flags:")), "")
    flags = flags_line.split(":", 1)[1].strip() if ":" in flags_line else ""
    status = "OK (fix-binary)" if "F" in flags else "BROKEN (missing F flag)"
    print(f"{entry.name:20s} flags={flags or '(none)':8s} -> {status}")
```

### Syscall Gaps and Page-Size Mismatches

Even with `F` set, `qemu-user-static` fails on:

- **Unsupported syscalls**: Older QEMU user-mode builds (< 9.0) return `ENOSYS` for newer Linux syscalls (`clone3` with cgroup args, `io_uring`, `mseal`), causing Go, Rust, or Node.js test suites to crash or hang.
- **Page-size assumptions**: `x86_64` hosts use 4 KiB pages, whereas `aarch64` (Asahi/RHEL) and `ppc64el` targets may configure 16 KiB or 64 KiB pages. Memory allocators (`jemalloc`, `mimalloc`) compiled under 4 KiB emulation can embed compile-time `PAGE_SIZE` constants that panic on real 64 KiB hardware.

When emulation fails on runtime syscalls or memory layout, route the package to native hardware workers or cross-compile with `nocheck` profile flags rather than patching around QEMU bugs.

## Distributed Cache and Signing Daemon Bottlenecks

At scale, build farms share `ccache`/`sccache` backends and central signing services. Misconfigured caches silently poison reproducibility, as detailed in [Reproducible Builds at Scale](05-reproducible-builds-at-scale.md).

### Compiler Cache Pollution

If two build workers mount their source trees at different paths (`/build/worker-01/pkg` vs `/build/worker-02/pkg`), `ccache` misses unless `CCACHE_BASEDIR` is set and `-fdebug-prefix-map` / `-ffile-prefix-map` normalize DWARF paths. Worse, if `ccache` ignores preprocessor timestamps or macro expansions (`__DATE__`, `__TIME__`) via overly permissive `sloppiness` settings, builds can pull stale object files across ABI changes.

Audit `ccache` configuration inside the builder image:

```bash
ccache --show-config | grep -E 'base_dir|hash_dir|sloppiness|compiler_check'
```

Ensure `compiler_check = content` (not `mtime`) inside container images where package rebuilds reset file timestamps, and keep `sloppiness` empty unless explicitly testing non-reproducible timestamps.

### Signing Daemon Contention

When 50 workers finish simultaneously and request GPG or Sigstore signatures from a single `gpg-agent` or HSM-backed signing server, UNIX socket backlog limits (`SOMAXCONN`) or smartcard PIN lock contention cause sporadic `gpg: signing failed: Timeout` errors.

Decouple compilation from signing: workers upload unsigned artifacts plus SHA-256 manifests to an isolated staging bucket, and a dedicated serialized signing queue verifies provenance before signing and publishing to the release pool.
