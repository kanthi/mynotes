---
title: Defining Goals and Choosing Components
---

# Defining Goals and Choosing Components

Building a bootable Linux distribution from source succeeds or fails at the specification stage. Before compiling a single line of C, every architectural boundary—target CPU ABI, C standard library, kernel feature set, userspace footprint, and boot media format—must be locked into a coherent contract. Changing the C library or target tuple mid-build invalidates every compiled object in the sysroot.

## Architectural Scope and Design Constraints

The capstone distribution targets a **minimalist, reproducible, live-bootable `x86_64` system** capable of booting on both modern UEFI firmware and legacy BIOS hardware (via QEMU/KVM or bare metal).

Lock these five engineering constraints upfront:
1. **Architecture**: `x86_64` (64-bit little-endian). Cross-compiled from the host using an explicit target tuple (`x86_64-byol-linux-musl`) so host libraries can never leak into target binaries.
2. **Storage & Boot Medium**: A hybrid ISO 9660 image containing a Linux kernel, an early-userspace `initramfs`, and a compressed `SquashFS` root filesystem mounted read-only with a writable `OverlayFS` upper layer in RAM.
3. **Footprint**: Under 100 MB compressed ISO, booting to an interactive root shell in under 3 seconds under KVM.
4. **Init & Userspace**: Single-binary multi-call `BusyBox` providing POSIX utilities, `ash` shell, `mdev` device management, and `/sbin/init`.
5. **No Host Contamination**: Every target binary is compiled against headers and libraries inside an isolated `$SYSROOT`, never `/usr/include` or `/lib` on the host machine.

## Component Selection Matrix

Each layer of the stack involves deliberate trade-offs between complexity, binary size, and ecosystem compatibility.

| Layer | Chosen Component | Version | Rejected Alternative | Rationale |
| :--- | :--- | :--- | :--- | :--- |
| **C Library** | `musl-libc` | `1.2.5` | `glibc` | Single-step cross-build, clean static linking, small (~600 KB) footprint, strict POSIX compliance |
| **Compiler** | `gcc` | `14.1.0` | `clang`/`llvm` | Standard two-pass bootstrap with `libgcc`; universal upstream kernel and BusyBox support |
| **Binary Utilities** | `binutils` | `2.42` | `lld` + `llvm-ar` | Predictable `--with-sysroot` behavior during Pass 1/Pass 2 cross-compilation |
| **Kernel** | `linux` | `6.10.2` | Distribution-patched kernels | Clean upstream `defconfig` baseline with `CONFIG_OVERLAY_FS` and `CONFIG_SQUASHFS` |
| **Core Userspace** | `busybox` | `1.36.1` | GNU Coreutils + `util-linux` + `bash` | Consolidates 300+ utilities and `init` into one binary; eliminates dozens of separate build recipes |
| **Bootloader** | `GRUB 2` | `2.12` | `systemd-boot` | Supports both UEFI (`x86_64-efi`) and legacy BIOS (`i386-pc`) inside a single `xorriso` hybrid ISO |

### Why `musl-libc` Over `glibc` for a From-Scratch Build

As detailed in [glibc vs musl](../03-the-toolchain/03-glibc-vs-musl.md), `glibc` requires complex multi-stage header bootstrapping, relies heavily on GNU-specific extensions, and dynamically loads NSS (`libnss_*.so`) modules at runtime even in static binaries. `musl-libc` compiles cleanly in a single pass once a freestanding Pass 1 `gcc` exists, produces deterministic static or dynamic binaries, and ships a unified `libc.so` that also acts as the dynamic linker (`/lib/ld-musl-x86_64.so.1`).

> [!NOTE]
> Selecting `musl` means proprietary prebuilt `glibc` binaries (such as closed-source GPU drivers or commercial agents) will not execute natively without a compatibility layer. For a clean-room source distribution, this trade-off eliminates entire classes of ABI drift.

## Target Tuple and Filesystem Contract

Every build script in the remaining capstone chapters relies on a fixed directory layout and environment contract:

```text
$BYOL_ROOT/
├── sources/     # Verified upstream tarballs and checksum manifests
├── build/       # Ephemeral unpacked source and out-of-tree build directories
├── tools/       # Host-executable cross-compiler ($TOOLS/bin/$TARGET-gcc)
├── sysroot/     # Target root filesystem (headers, musl, BusyBox, /etc)
└── iso/         # Staged kernel, initramfs, rootfs.squashfs, and GRUB config
```

| Variable | Value | Purpose |
| :--- | :--- | :--- |
| `BYOL_ROOT` | `/opt/byol` (or `$HOME/byol`) | Top-level workspace owned by the build user |
| `TARGET` | `x86_64-byol-linux-musl` | Cross-compilation triplet (`arch-vendor-os-abi`) |
| `TOOLS` | `$BYOL_ROOT/tools` | Prefix for cross-binutils and cross-GCC |
| `SYSROOT` | `$BYOL_ROOT/sysroot` | Target `/` staging directory passed via `--with-sysroot` |

Using a custom vendor field (`byol`) in `x86_64-byol-linux-musl` is deliberate: because it differs from the host tuple (`x86_64-pc-linux-gnu`), Autotools and GCC treat every build as a true cross-compile rather than accidentally falling back to host execution tests or host `/usr/include` paths.

## Failure-Mode Analysis

### Scope Creep into Desktop or Multi-Package Managers

- **Mechanism**: Adding a full package manager (`apt`/`pacman`), `systemd`, `glibc`, and X11/Wayland during the initial bootstrap multiplies the dependency graph from ~8 tarballs to 150+ packages, obscuring core toolchain and boot-chain mechanics.
- **Mitigation**: Complete the minimal `musl` + `BusyBox` + `SquashFS` bootable ISO first as a working baseline, then layer package management or additional services onto a known-good kernel and toolchain.

### Host-Target Tuple Collision

- **Mechanism**: Setting `TARGET=x86_64-linux-gnu` on an `x86_64` host tricks configure scripts into assuming `build == host`, causing `configure` to run compiled target binaries on the host or probe host `/usr/lib` for libraries.
- **Mitigation**: Always keep the distinct `-byol-linux-musl` tuple and pass `--build`, `--host`, and `--target` explicitly where Autotools requires them (see [Cross-Compilation Toolchain Setup](03-cross-compilation-toolchain-setup.md)).

Proceed next to [Setting Up the Build Environment](02-setting-up-build-environment.md) to provision the isolated workspace, verify host tools, and fetch cryptographically verified source tarballs.
