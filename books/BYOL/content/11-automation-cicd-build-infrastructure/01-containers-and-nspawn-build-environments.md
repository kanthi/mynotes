---
title: Docker, LXC, and systemd-nspawn for Build Environments
---

# Docker, LXC, and systemd-nspawn for Build Environments

Building a Linux distribution package or root filesystem directly on a developer workstation or shared CI host guarantees eventual contamination. Host `pkg-config` files, `/usr/local` headers, ambient environment variables (`LANG`, `CFLAGS`), host kernel versions leaked via `uname -r`, and leftover temporary files silently alter compilation outputs. Production build infrastructure isolates every build inside a clean, reproducible root filesystem backed by Linux kernel namespaces and control groups.

Three container runtimes dominate distribution build pipelines: **OCI containers** (Docker and Podman with BuildKit), **system containers** (LXC and Incus), and **`systemd-nspawn`**. Each wraps the same kernel primitives—mount, PID, UTS, IPC, network, user, and cgroup v2 namespaces—with different trade-offs around privilege boundaries, filesystem snapshots, and init-system fidelity.

## Isolation Primitives Under the Hood

A Linux build sandbox must enforce four invariants before invoking `gcc`, `meson`, or `dpkg-buildpackage`:

1. **Filesystem hermeticity**: Only the target base rootfs and declared build dependencies are visible. Host `/usr`, `/etc`, and `/var` are unreachable (`pivot_root` or `chroot` inside a private mount namespace).
2. **Network isolation**: After source tarballs and dependency archives are fetched and checksum-verified, the compilation phase runs inside an unshared network namespace (`CLONE_NEWNET`) containing only a loopback interface (`lo`). Any build script that tries to `curl` dependencies or phone home fails immediately.
3. **Privilege minimization**: The build runs in a user namespace (`CLONE_NEWUSER`) where UID `0` inside the sandbox maps to an unprivileged UID (for example, `100000`) on the host, blocking module loading, raw block-device writes, and host process signaling.
4. **Resource bounding**: Cgroup v2 limits (`MemoryMax`, `CPUQuota`, `TasksMax`) prevent runaway `cc1plus` or `rustc` processes from triggering a host-wide out-of-memory (OOM) panic.

| Runtime | Primary Unit | Init / systemd Support | Rootless / Unprivileged | CoW Snapshot Backend | Typical Distro Tooling |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **OCI (Docker / Podman)** | Layered application image | Partial (needs `--systemd` / cgroup delegation) | Native in Podman; rootless mode in Docker | `overlayfs`, `fuse-overlayfs` | GitHub Actions, GitLab CI, BuildKit, `debos` |
| **LXC / Incus** | Full OS system container | Native (`systemd`, OpenRC, runit) | Native via `subuid`/`subgid` idmaps | ZFS, Btrfs, LVM thin, `dir` | Nested builders, kernel/initramfs test harnesses |
| **`systemd-nspawn`** | Directory or raw disk image | Native (`--boot` or `--as-pid2`) | Supported via `--private-users=pick` | Btrfs subvolumes, `overlayfs` (`--ephemeral`) | `arch-nspawn` (`devtools`), `mock`, `sbuild`, `mkosi` |

## OCI Containers and BuildKit (Docker and Podman)

OCI containers excel at **ephemeral, single-package or rootfs-assembly jobs** in cloud CI where runners already provide Docker or Podman. Modern builds rely on **BuildKit** (default in Docker Engine 23+ and standalone `buildctl`) or **rootless Podman** rather than the legacy Docker builder.

### Hermetic Package Builds with BuildKit

BuildKit separates source acquisition from offline compilation and supports cache mounts (`--mount=type=cache`) that persist `ccache` or Cargo registries across runs without baking them into the output artifact.

```dockerfile
# syntax=docker/dockerfile:1.9
FROM debian:trixie-slim AS build-env

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential devscripts debhelper-compat fakeroot ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY mypkg-1.4.2.tar.zst mypkg-1.4.2.tar.zst.sha256 ./
RUN sha256sum -c mypkg-1.4.2.tar.zst.sha256 \
    && tar --zstd -xf mypkg-1.4.2.tar.zst

# Compile with network disabled at runtime or via BuildKit --network=none
FROM build-env AS builder
ARG SOURCE_DATE_EPOCH=1735689600
ENV SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH} \
    LC_ALL=C.UTF-8 \
    TZ=UTC

RUN --network=none \
    --mount=type=cache,target=/root/.cache/ccache \
    cd mypkg-1.4.2 && dpkg-buildpackage -us -uc -b

FROM scratch AS artifacts
COPY --from=builder /src/*.deb /src/*.buildinfo /src/*.changes /
```

Invoke BuildKit so the final stage exports `.deb` files directly to the host `./out` directory without creating a runnable image:

```bash
DOCKER_BUILDKIT=1 docker build \
  --output type=local,dest=./out \
  --build-arg SOURCE_DATE_EPOCH="$(git log -1 --pretty=%ct)" \
  .
```

> [!IMPORTANT]
> Always enforce `--network=none` on the compilation `RUN` step (supported since `dockerfile:1.4`). Relying on "clean" base images alone does not catch build scripts that silently download prebuilt binaries or language toolchains from the internet during `make`.

### Rootless Podman for Shared Build Hosts

Docker's daemon traditionally runs as `root`, meaning anyone granted socket access effectively holds host root privileges. On multi-tenant build machines, **rootless Podman** executes containers entirely under the invoking user's UID using `newuidmap` and `fuse-overlayfs` (or native kernel `overlayfs` on Linux 5.11+):

```bash
podman run --rm \
  --network=none \
  --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=2G \
  --tmpfs /var/tmp:rw,size=4G \
  --security-opt=no-new-privileges \
  --userns=keep-id \
  -v "$PWD/src:/work/src:ro,Z" \
  -v "$PWD/out:/work/out:rw,Z" \
  -e SOURCE_DATE_EPOCH=1735689600 \
  localhost/distro-builder:trixie \
  /usr/local/bin/build-package.sh
```

The `:Z` mount suffix relabels SELinux contexts privately for the container, `--read-only` forces the build to write only to explicit scratch `tmpfs` mounts and `/work/out`, and `--network=none` blocks outbound sockets.

### OCI Failure Modes in Distro Workloads

- **Nested `overlayfs` failures**: Running `debootstrap`, `pacstrap`, or `buildah` inside an OCI container backed by `overlayfs` fails when the inner tool attempts to mount `overlayfs` on top of an `overlayfs` upperdir, or when `mknod` is blocked by device cgroup rules.
- **File-descriptor exhaustion**: `dpkg` and `rpm` iterate up to `RLIMIT_NOFILE` when closing descriptors before `exec`. Docker's default soft/hard limits on older configurations (`1048576` or `1073741824` on some systemd hosts) can cause quadratic slowdown inside `fakeroot` or `python` subprocess loops unless `--ulimit nofile=1024:65536` is explicitly bounded.
- **Missing `CAP_SYS_ADMIN` for loop/image creation**: Assembling raw disk images (`losetup`, `mount -o loop`, `mkfs.ext4`) inside Docker requires `--privileged` or fine-grained device passthrough, eroding container isolation. For disk-image assembly, prefer `mkosi` or unprivileged `mke2fs -d` / `mksquashfs` that operate purely in userspace without `mount(2)`.

## LXC and Incus for Full-System Build Workers

When a build workload requires a persistent, multi-service Linux environment—such as running a local `systemd` init, testing service unit activation, running `udev` rules, or nesting OCI/Podman builds—**Incus** (the community fork of LXD) and **LXC** provide OS-level system containers.

Unlike OCI containers, an Incus instance boots a full distribution userspace from `/sbin/init`, manages its own `/var/log/journal`, and can safely mount `overlayfs` or run Docker/Podman inside an unprivileged container when `security.nesting=true` is enabled.

### Provisioning Snapshotted Build Workers with Incus

Incus pairs naturally with **ZFS** or **Btrfs** storage pools. Instead of reinstalling `build-essential` for every build, you maintain a clean golden instance, snapshot it, and launch instant copy-on-write clones:

```bash
# 1. Create a golden Debian Trixie build template
incus launch images:debian/trixie build-template
incus exec build-template -- apt-get update
incus exec build-template -- apt-get install -y build-essential devscripts sbuild

# 2. Freeze and snapshot the clean state
incus stop build-template
incus snapshot create build-template clean-base

# 3. Clone an ephemeral worker from the snapshot (<1 second on ZFS/Btrfs)
incus copy build-template/clean-base worker-01
incus start worker-01

# 4. Run build with network disabled via a restricted profile or nftables
incus file push ./mypkg_1.4.2-1.dsc worker-01/tmp/
incus exec worker-01 --env SOURCE_DATE_EPOCH=1735689600 -- \
  bash -c 'cd /tmp && dpkg-source -x mypkg_1.4.2-1.dsc src && cd src && dpkg-buildpackage -us -uc -b'

# 5. Pull artifacts and destroy the worker
incus file pull worker-01/tmp/mypkg_1.4.2-1_amd64.deb ./out/
incus delete --force worker-01
```

> [!TIP]
> Incus supports **shiftfs** or kernel **idmapped mounts** (Linux 5.12+, standard on 6.x kernels). This eliminates slow recursive `chown` operations when starting unprivileged containers with large `/usr` trees.

### LXC/Incus Failure Modes

- **SubUID/SubGID range exhaustion**: Unprivileged containers require at least `65536` subordinate UIDs/GIDs in `/etc/subuid` and `/etc/subgid` (e.g., `root:1000000:65536`). If a package creates high UIDs (like `systemd-coredump` or `nobody` at `65534`) and the allocated range is smaller than `65536`, `dpkg`/`tar` extraction fails with `EINVAL`.
- **Kernel-feature coupling**: System containers share the host kernel. Building or testing custom kernel modules, eBPF programs targeting a different kernel ABI, or SELinux policy reloads inside LXC/Incus still requires a lightweight VM (`incus launch --vm`), not a container.

## systemd-nspawn as the Lightweight Chroot Replacement

Traditional `chroot(8)` only changes the root directory; it leaves PIDs, mounts, IPC, network sockets, and hostname shared with the host. **`systemd-nspawn`** replaces `chroot` with full namespace isolation while keeping the operational simplicity of pointing at a plain directory tree.

This is why modern distribution build tools—Arch Linux's `arch-nspawn` (`devtools`), Fedora's `mock` (`--isolation=nspawn`), Debian's `sbuild` (alongside `unshare` mode), and `mkosi`—standardize on `systemd-nspawn`.

### Ephemeral Builds with `systemd-nspawn`

The `--ephemeral` (`-x`) flag creates a temporary Btrfs subvolume snapshot or `overlayfs` mount over the base rootfs and discards all mutations automatically when the container exits:

```bash
# Bootstrap a minimal Debian rootfs once with mmdebstrap
sudo mmdebstrap --variant=buildd trixie /var/lib/machines/trixie-buildd

# Run a completely isolated, ephemeral, offline package build
sudo systemd-nspawn \
  --directory=/var/lib/machines/trixie-buildd \
  --ephemeral \
  --as-pid2 \
  --private-network \
  --private-users=pick \
  --bind-ro="$PWD/src:/build/src" \
  --bind="$PWD/out:/build/out" \
  --setenv=SOURCE_DATE_EPOCH=1735689600 \
  --setenv=LC_ALL=C.UTF-8 \
  --chdir=/build/src \
  /bin/bash -ec '
    cp -a /build/src /tmp/work
    cd /tmp/work
    dpkg-buildpackage -us -uc -b
    cp -v ../*.deb ../*.buildinfo /build/out/
  '
```

Key flags in this invocation:
- `--ephemeral` (`-x`): Leaves `/var/lib/machines/trixie-buildd` untouched across runs.
- `--as-pid2`: Runs a tiny stub init as PID 1 so zombie processes spawned during parallel `make` are properly reaped and signals propagate cleanly.
- `--private-network`: Creates a private network namespace with only `lo`, preventing any outbound network access.
- `--private-users=pick`: Dynamically assigns a non-overlapping 65536-UID block via user namespaces so container `root` cannot touch host-owned files.

For cross-architecture builds (such as building `aarch64` packages on an `x86_64` host), see [Cross-Compilation of Packages](../07-package-build-pipeline/03-cross-compilation-of-packages.md). When `binfmt_misc` is registered with the `F` (fix-binary) flag on the host kernel, `systemd-nspawn` executes foreign-architecture binaries transparently without copying `qemu-aarch64-static` into the container rootfs.

## Choosing the Right Environment and Diagnosing Failures

Match the isolation tool to the build phase rather than forcing one runtime everywhere:

1. **Single-package CI jobs on cloud runners**: Use **Podman or Docker + BuildKit** with `--network=none` and `--mount=type=cache`.
2. **Official distro autobuilders (`mock`, `arch-nspawn`, `sbuild`)**: Use **`systemd-nspawn`** (or `unshare` mode in `sbuild`) for minimal overhead, native `--ephemeral` CoW overlays, and zero daemon dependency.
3. **Full-OS integration, nested container builds, or multi-service tests**: Use **Incus/LXC** backed by ZFS/Btrfs snapshots, escalating to a KVM microVM when kernel/module isolation is required.

> [!WARNING]
> Regardless of runtime, never bind-mount the host `/dev` or `/proc` directly into a build container. Always let the runtime mount a fresh `procfs` and minimal `/dev` (`null`, `zero`, `random`, `urandom`, `tty`, `pts`); otherwise, `ps`, `/proc/self/fd`, and device probes leak host state into the build.

For systematic debugging of namespace permission errors, `binfmt_misc` mismatches, and overlay storage exhaustion across these runtimes, see [Troubleshooting Build Infrastructure Issues](06-troubleshooting-build-infrastructure-issues.md).
