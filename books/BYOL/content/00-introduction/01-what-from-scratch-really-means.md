---
title: What “From Scratch” Really Means
---

# What “From Scratch” Really Means

Building a Linux distribution "from scratch" is not a binary state; it is a set of engineering decisions about **trust boundaries**, **bootstrap depth**, and **ABI ownership**. Every Linux system rests on a chain of compilers, linkers, C libraries, and kernel interfaces. Where you enter that chain determines how much of the operating system you actually control, how reproducible the result is, and which subtle host-contamination bugs can leak into your target root filesystem.

## The Bootstrap Trust Spectrum

In production Linux engineering, "from scratch" spans four distinct tiers, each with different build times, auditability, and operational trade-offs:

| Tier | Representative Tooling | Starting Artifact | What You Own | Primary Risk |
| :--- | :--- | :--- | :--- | :--- |
| **1. Image Assembly** | `mkosi`, `kiwi`, `live-build` | Upstream binary packages (`.deb`, `.rpm`) | Partitioning, initramfs, kernel cmdline, unit enablement | Inherited upstream ABI, compiler flags, and CVE cadence |
| **2. Source Overlay** | Buildroot, Yocto/OpenEmbedded, Gentoo | Upstream source tarballs + host or SDK cross-compiler | `Kconfig`, `CFLAGS`, libc choice, package selection | Host header/tool leakage if sysroot isolation is incomplete |
| **3. Stage-0 Cross-Bootstrap** | Linux From Scratch (LFS), custom `Makefile`/CI | Host GCC + binutils + source tarballs | Entire toolchain, dynamic linker, C library, PID 1 | Stage-1 host contamination; non-deterministic build timestamps |
| **4. Full-Source Trust Bootstrap** | `stage0-posix`, `live-bootstrap`, GNU Mes / Guix | Minimal hex/assembly seed (< 1 KB) | Every compiler binary in the chain | Extreme build complexity; limited architecture support |

### Tier 1 and Tier 2: Assembly vs. Source Control

Image assembly tools such as `mkosi` (widely used in 2025–2026 for building Unified Kernel Images and `systemd-repart` disk images) do not compile C code. They assemble signed upstream packages into a clean rootfs, generate an initramfs, and seal `/usr` with `dm-verity`. You control the runtime footprint, not the binary ABI.

Source-based build systems (Yocto, Buildroot) cross-compile every target binary from source, giving you control over `musl` vs. `glibc`, compiler hardening flags (`-fstack-protector-strong`, `-D_FORTIFY_SOURCE=3`, `-fPIE`), and kernel `Kconfig`. However, they still trust the host OS to provide the initial `gcc`, `make`, and `python3` executables.

### Tier 3: Breaking Host Dependency via Multi-Stage Bootstrap

A classic "from scratch" build breaks host dependency through a multi-stage cross-compilation sequence:

1. **Pass 1 (Cross-Toolchain):** Use the host compiler to build a cross-assembler, cross-linker (`binutils`), and cross-compiler (`gcc` targeting a distinct triplet such as `x86_64-custom-linux-gnu` rather than the host's `x86_64-pc-linux-gnu`). Changing the vendor field in the target triplet forces `configure` scripts to treat the build as a true cross-compilation, preventing them from probing `/usr/include` or `/usr/lib` on the host.
2. **Target C Library & Headers:** Install sanitized Linux kernel UAPI headers (`make headers_install`) and compile the target `glibc` or `musl` using the Pass 1 cross-compiler.
3. **Pass 2 (Native Sysroot Toolchain):** Compile a native `gcc` and `binutils` *linked against the target C library* inside `$SYSROOT`.
4. **Isolation & Rebuild:** Enter an isolated environment (`chroot`, `bwrap`, or `systemd-nspawn`) rooted at `$SYSROOT` and rebuild core packages natively so zero references to the host's `/lib` or `/usr` remain.

> [!IMPORTANT]
> Changing the vendor string in the target triplet (for example, `x86_64-byol-linux-gnu` instead of `x86_64-pc-linux-gnu`) is not cosmetic. Autotools and Meson check whether `build == host`; if they match, build scripts silently execute test binaries on the host and link against host libraries.

### Tier 4: Solving the Trusting Trust Problem

Even after a clean Stage-3 rebuild, the resulting binaries were produced by a compiler whose binary came from the host distribution. In 1984, Ken Thompson demonstrated that a compromised compiler binary can inject backdoors into both the kernel and any future compiler it compiles, without leaving a trace in source code.

Projects like **Bootstrappable Builds** (`stage0-posix` and `live-bootstrap`) address this by starting from a few hundred bytes of auditable machine code (`hex0`), building a macro assembler, a tiny C compiler (`M2-Planet` / `TinyCC`), and stepping up through older GCC releases until modern GCC and `glibc` or `musl` can be built entirely from source. For most production engineering teams, Tier 3 inside pinned, reproducible containers is the practical boundary; Tier 4 is reserved for high-assurance supply-chain verification.

## What a Host Compiler Actually Leaks

Host contamination rarely causes an immediate compile error. Instead, it produces target binaries that work on your build machine and segfault or fail with `No such file or directory` on a clean target image. Common leak vectors include:

- **Wrong Dynamic Linker (`PT_INTERP`):** An ELF executable compiled without `--sysroot` or a custom `specs` file embeds `/lib64/ld-linux-x86-64.so.2` or a non-standard host path instead of your target's `/lib/ld-musl-x86_64.so.1` or `/lib64/ld-linux-x86-64.so.2`.
- **`RPATH` / `RUNPATH` Leakage:** Build systems like CMake or Meson can embed host build-tree paths (such as `/home/builder/sysroot/usr/lib`) into `DT_RUNPATH`.
- **Host Header Contamination:** GCC's `fixincludes` or `-I/usr/include` flags leak host `glibc` symbol versions (e.g., `GLIBC_2.38` when the target only ships `glibc` 2.36).
- **`pkg-config` Drift:** Unset `PKG_CONFIG_SYSROOT_DIR` or `PKG_CONFIG_LIBDIR` causes `pkg-config` to read `/usr/lib/pkgconfig/*.pc` from the host.

You can audit any compiled ELF binary in your staging rootfs before booting it:

```bash
#!/usr/bin/env bash
set -euo pipefail

TARGET_BIN="${1:?Usage: $0 <path-to-target-elf>}"

echo "=== ELF Interpreter (PT_INTERP) ==="
readelf -l "$TARGET_BIN" | grep -E 'INTERP|Requesting program interpreter' || echo "Static or no INTERP"

echo "=== Dynamic Dependencies & RPATH ==="
readelf -d "$TARGET_BIN" | grep -E 'NEEDED|RPATH|RUNPATH' || echo "No dynamic section"

echo "=== Highest GLIBC Symbol Versions ==="
readelf --version-info "$TARGET_BIN" 2>/dev/null | grep -oE 'GLIBC_[0-9.]+' | sort -Vu | tail -n 5 || true
```

> [!WARNING]
> Never run `ldd` on an untrusted or cross-compiled target binary. On many distributions, `ldd` is a shell script that invokes the dynamic linker directly on the binary, which fails across architectures and executes untrusted code paths in older linkers. Always use `readelf -d` or `objdump -p`.

## Modern 2025–2026 Baseline: Reproducibility, Provenance, and Immutability

Building a distribution from source in 2025–2026 requires more than producing a bootable disk image. Production toolchains enforce three properties from the first build script:

1. **Bit-for-Bit Reproducibility:** Export `SOURCE_DATE_EPOCH`, pass `-ffile-prefix-map=$PWD=.` to `CFLAGS`/`CXXFLAGS`, and disable timestamp embedding in `gzip` (`gzip -n`), `tar` (`--sort=name --mtime="@${SOURCE_DATE_EPOCH}" --owner=0 --group=0 --numeric-owner`), and `ar` (`ar -D`).
2. **Unprivileged Build Isolation:** Instead of running builds as `root` with `chroot`, modern pipelines use `bwrap` (Bubblewrap) or `systemd-nspawn` inside user namespaces so build scripts cannot write outside the staging tree or inspect host `/dev` and `/proc` state.
3. **Supply-Chain Provenance:** Capture exact source tarballs, SHA-256 digests, compiler versions, and `Kconfig` flags into an SPDX/CycloneDX SBOM and SLSA provenance manifest at build time rather than reconstructing them post-hoc.

## Failure Modes in Early Bootstrap

- **Kernel Header / Libc Skew:** Compiling `glibc` against kernel headers newer than the target runtime kernel works only if `--enable-kernel=<min-version>` is set appropriately. If omitted or set too high, `glibc` emits `FATAL: kernel too old` at PID 1 startup.
- **Hardcoded Host Tools in `PATH`:** If `awk`, `sed`, `perl`, or `python3` in Stage 2 resolves to `/usr/bin` on the host and gets recorded in generated scripts (e.g., `#!/usr/bin/perl` pointing to a version with host XS modules), target packages fail inside the chroot. Verify your bootstrap `PATH` and inspect shebangs in `$SYSROOT/usr/bin`.
- **Static vs. Dynamic Confusion in Early Init:** Compiling `/sbin/init` dynamically when `$SYSROOT/lib` lacks the exact `PT_INTERP` or `libc.so` results in the kernel panic `Attempted to kill init! exitcode=0x00007f00` (or `ENOENT` from `kernel_execve`) with no userspace error message.

For the detailed mechanics of cross-triplets, sysroots, and two-pass compilation, continue to [What a Toolchain Is](../03-the-toolchain/01-what-a-toolchain-is.md) and [The Bootstrap Process](../03-the-toolchain/02-the-bootstrap-process.md). For deterministic build flags, see [Reproducible Builds and Determinism](../07-package-build-pipeline/04-reproducible-builds-and-determinism.md).
