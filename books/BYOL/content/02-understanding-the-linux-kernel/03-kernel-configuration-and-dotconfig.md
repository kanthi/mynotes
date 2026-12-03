---
title: Kernel Configuration and the .config Workflow
---

# Kernel Configuration and the .config Workflow

Building a Linux kernel for a distribution is rarely about writing C code; it is about managing **Kconfig**—a dependency graph of over 15,000 compile-time symbols that decide what is compiled into `vmlinuz`, what becomes a loadable `.ko` module, and what is excluded entirely.

## How Kconfig and `.config` Work

Every subsystem directory in the kernel source tree contains a `Kconfig` file defining symbols (`CONFIG_*`), their types, help text, and constraints:

- **`bool`**: Either built-in (`=y`) or disabled (`# CONFIG_FOO is not set`).
- **`tristate`**: Built-in (`=y`), loadable module (`=m`), or disabled (`n`).
- **`string` / `int` / `hex`**: Literal configuration values (for example, `CONFIG_DEFAULT_HOSTNAME`).

Two dependency directives govern how symbols interact:
- **`depends on`**: Hides a symbol until its prerequisites are enabled.
- **`select`**: Force-enables a target symbol whenever the current symbol is enabled, *even if the target's own `depends on` constraints are not met* (a frequent source of build warnings).
- **`imply`**: Suggests a default `=y`/`=m` without forcing it, allowing overrides.

When you save a configuration, Kbuild writes the flat `.config` file at the root of the build directory and generates `include/generated/autoconf.h` (for C preprocessor `#ifdef CONFIG_*` checks) and `include/config/auto.conf` (for `Makefiles`).

> [!IMPORTANT]
> Never hand-edit `.config` and immediately run `make` without normalizing dependencies. Always run `make olddefconfig` afterward so Kbuild resolves `select`, `depends on`, and newly introduced symbols consistently.

## Generating a Starting Configuration

Starting from a blank `.config` is error-prone. Use one of four standard baselines depending on your distribution's goal:

| Target | Command | Best For | Pitfall |
| :--- | :--- | :--- | :--- |
| Architecture default | `make defconfig` | Initial bring-up of `x86_64` or `arm64` systems | Includes legacy drivers; misses some distro container/cgroup features |
| Minimal baseline | `make allnoconfig` / `make tinyconfig` | Embedded appliances and ultra-minimal VMs | Disables networking, TTYs, `procfs`, `sysfs`, and `devtmpfs` by default |
| Host hardware snapshot | `make localmodconfig` | Fast developer rebuilds on a specific machine | Strips every module not *currently* loaded (for example, USB storage or `btrfs` if unmounted) |
| Existing distro config | `zcat /proc/config.gz > .config` | Customizing an existing distribution kernel | Produces a massive config with thousands of unused drivers |

> [!WARNING]
> If you run `make localmodconfig` without plugging in your USB drive, mounting your backup filesystem, or starting a container first, Kbuild disables `usb-storage`, `btrfs`, and `overlayfs`—leaving your new kernel unable to mount them later.

## Composable Config Fragments (`merge_config.sh`)

Production distributions do not maintain a monolithic `.config` by hand across architectures and kernel releases. Instead, they store a base `defconfig` plus small, audited **config fragments** (for example, `common.config`, `systemd.config`, `containers.config`, `hardening.config`) and merge them at build time using `scripts/kconfig/merge_config.sh`.

```bash
# Example: compose a minimal distro kernel config for x86_64 from fragments
cat << 'EOF' > /tmp/distro-base.config
CONFIG_BLK_DEV_NVME=y
CONFIG_EXT4_FS=y
CONFIG_DEVTMPFS=y
CONFIG_DEVTMPFS_MOUNT=y
CONFIG_CGROUPS=y
CONFIG_NAMESPACES=y
CONFIG_BPF_SYSCALL=y
CONFIG_DEBUG_INFO_BTF=y
CONFIG_PSI=y
CONFIG_PREEMPT_DYNAMIC=y
EOF

# Inside the kernel source tree (using an out-of-tree build dir O=build):
make O=build x86_64_defconfig
./scripts/kconfig/merge_config.sh -m -O build build/.config /tmp/distro-base.config
make O=build olddefconfig
```

The `-m` flag merges fragments without running `make` interactively, and `make O=build olddefconfig` applies defaults for any remaining dependent options. You can inspect the exact delta from the baseline with `scripts/diffconfig`:

```bash
./scripts/diffconfig build/.config.old build/.config
```

## Critical Production `.config` Decisions (2025–2026)

When building a modern distribution kernel (Linux 6.12 LTS or newer), verify these four categories before compiling:

### 1. Boot and Root Filesystem (`=y` vs `=m`)

If your distribution boots without an `initramfs`, every driver on the path to `/` **must** be `=y`:
- Bus & controller: `CONFIG_PCI=y`, `CONFIG_BLK_DEV_NVME=y`, `CONFIG_VIRTIO_BLK=y` (for QEMU/KVM).
- Root filesystem: `CONFIG_EXT4_FS=y` or `CONFIG_BTRFS_FS=y`.
- Early console & `/dev`: `CONFIG_DEVTMPFS=y`, `CONFIG_DEVTMPFS_MOUNT=y`, `CONFIG_TTY=y`, `CONFIG_SERIAL_8250_CONSOLE=y`.

If you ship an `initramfs`, keeping storage and filesystem drivers as `=m` keeps `vmlinuz` small while letting `dracut`, `mkinitcpio`, or `mkinitfs` bundle only what is needed.

### 2. `systemd`, Containers, and eBPF

Modern userspace supervisors (`systemd`), container engines (`podman`, `containerd`), and observability tools (`bpftrace`, Cilium) require:

```ini
CONFIG_CGROUPS=y
CONFIG_MEMCG=y
CONFIG_CGROUP_PIDS=y
CONFIG_NAMESPACES=y
CONFIG_USER_NS=y
CONFIG_NET_NS=y
CONFIG_OVERLAY_FS=m
CONFIG_SECCOMP=y
CONFIG_SECCOMP_FILTER=y
CONFIG_BPF_SYSCALL=y
CONFIG_BPF_JIT=y
CONFIG_DEBUG_INFO_BTF=y
CONFIG_PSI=y
```

> [!TIP]
> Enabling `CONFIG_DEBUG_INFO_BTF=y` embeds compact type metadata (`/sys/kernel/btf/vmlinux`) so eBPF CO-RE tools work without shipping gigabytes of DWARF debug symbols. Building it requires `pahole` (`dwarves` package) on the build host.

### 3. Security and Hardening Baseline

Production distribution kernels enable stack protection, address-space randomization, and module verification:

```ini
CONFIG_RANDOMIZE_BASE=y
CONFIG_STACKPROTECTOR_STRONG=y
CONFIG_STRICT_KERNEL_RWX=y
CONFIG_STRICT_MODULE_RWX=y
CONFIG_FORTIFY_SOURCE=y
CONFIG_INIT_ON_ALLOC_DEFAULT_ON=y
CONFIG_MODULE_SIG=y
CONFIG_SECURITY_LOCKDOWN_LSM=y
```

Avoid enabling `CONFIG_KASAN` or `CONFIG_PROVE_LOCKING` in release kernels—they are powerful debugging tools for development builds, but they impose substantial memory and CPU overhead.

### 4. Exposing Configuration at Runtime

Setting `CONFIG_IKCONFIG=m` and `CONFIG_IKCONFIG_PROC=y` embeds a compressed copy of `.config` inside the kernel, readable at `/proc/config.gz`. This adds ~50 KiB to the kernel image and makes field debugging far easier when comparing builds.

## Building, Installing, and Reproducibility

Use an out-of-tree build directory (`O=../build`) to keep the kernel source tree clean, and set `KBUILD_BUILD_*` variables for reproducible builds:

```bash
export KBUILD_BUILD_TIMESTAMP="2026-01-01T00:00:00Z"
export KBUILD_BUILD_USER="builder"
export KBUILD_BUILD_HOST="distro-ci"

make O=../build -j"$(nproc)" bzImage modules
make O=../build INSTALL_MOD_PATH=../rootfs modules_install
cp ../build/arch/x86/boot/bzImage ../rootfs/boot/vmlinuz-custom
```

During `modules_install`, pass `INSTALL_MOD_STRIP=1` if you want stripped `.ko` files to save rootfs space (reducing module size by 5–10x while keeping exported symbol tables intact).

## Common Failure Modes

| Symptom | Root Cause | Resolution |
| :--- | :--- | :--- |
| `VFS: Cannot open root device` during boot | Root filesystem or NVMe/VirtIO driver compiled as `=m` with no `initramfs` | Change driver to `=y` or package it into `initramfs` |
| `BTF: .tmp_vmlinux.btf: pahole version ...` build failure | `CONFIG_DEBUG_INFO_BTF=y` enabled without a compatible `pahole` (`dwarves`) installed | Install/upgrade `dwarves` (`>= 1.24`) or disable `CONFIG_DEBUG_INFO_BTF` |
| `systemd` fails at boot with `Failed to mount cgroup2` | Missing `CONFIG_CGROUPS=y` or `CONFIG_BPF_SYSCALL=y` | Enable cgroups, namespaces, and `CONFIG_DEVTMPFS` in `.config` |
| Config options silently disappear after `make` | Missing parent `depends on` symbol caused `olddefconfig` to drop the option | Search for the symbol in `make O=../build menuconfig` (`/`) to inspect unmet dependencies |
| Kernel upgrade drops custom settings | Copying an old `.config` and running `make oldconfig` blindly | Maintain explicit config fragments and re-apply via `merge_config.sh` on each new kernel release |

If a newly configured kernel fails to boot despite passing compilation, follow the panic and early-boot diagnostic workflow in [Troubleshooting Kernel Panics](04-troubleshooting-kernel-panics.md).
