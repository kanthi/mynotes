---
title: 'Build Systems: autotools, meson, cmake, meson+ninja'
---

# Build Systems: autotools, meson, cmake, meson+ninja

Every package recipe in a Linux distribution translates upstream source code into a staged filesystem tree (`DESTDIR`) that an archiver can pack into a `.deb`, `.rpm`, `.pkg.tar.zst`, or `.apk`. Between `tar xf` and `pkg-create`, the build system is the compiler of build graphs: it probes the host and target environments, resolves compile-time feature flags, emits dependency-tracked compilation rules, and installs binaries, headers, `pkg-config` metadata, and systemd units into the right FHS paths.

Distribution maintainers rarely choose the build system—upstream does. A single base system pulls in GNU Autotools (`autoconf`, `automake`, `libtool`) for core GNU utilities and legacy C libraries, CMake for LLVM, KDE, and modern C++ middleware, and Meson paired with Ninja for GNOME, systemd, Mesa, and Wayland compositors. Understanding how each system models configuration, out-of-tree builds, compiler flags, and `DESTDIR` staging prevents silent miscompilations, hardcoded build-host paths, and broken shared-library dependencies.

## The Two-Phase Build Graph

Modern build tools separate **configuration** (probing headers, libraries, and compiler capabilities to generate a build graph) from **execution** (running the compiler and linker in topological order). Older systems like hand-written Makefiles conflate both phases, forcing `make` to re-evaluate shell probes on every invocation.

| Build System | Configuration Language | Graph Generator | Default Executor | Typical Footprint |
| :--- | :--- | :--- | :--- | :--- |
| GNU Autotools | `configure.ac` (M4) + `Makefile.am` | `autoconf` / `automake` -> `./configure` | GNU Make | Legacy GNU, `glibc`, `binutils`, `coreutils` |
| CMake | `CMakeLists.txt` | `cmake` | Ninja or GNU Make | LLVM, KDE, `curl`, C++ libraries |
| Meson | `meson.build` | `meson setup` | Ninja (`ninja` / `muon` / `samu`) | `systemd`, Mesa, GNOME, Wayland |

```text
Upstream Tarball
   │
   ├─► [Configure Phase] ──► Probes toolchain, pkg-config, headers, endianness
   │                              │
   │                              ▼
   │                     Generated Build Graph (Makefile / build.ninja)
   │                              │
   └─► [Build Phase] ─────────────┴──► Parallel compile + link (make -jN / ninja)
                                          │
                                          ▼
                                 [Install Phase] ──► DESTDIR=/pkg/staging install
```

> [!IMPORTANT]
> Never let a distribution package build mutate `/usr` or `/lib` directly during `install`. Always stage into an isolated `DESTDIR` (or `meson install --destdir`) so the packaging tool can inspect file ownership, strip debug symbols, and record exact file manifests.

## GNU Autotools

Autotools exists to make C source tarballs portable across POSIX variants without requiring `autoconf` or `automake` on the user's machine. Upstream runs `autoreconf -fi` before cutting a release tarball, shipping a generated POSIX `/bin/sh` script named `configure` and `Makefile.in` templates.

### Standard Packaging Invocation

A distribution build script runs `configure` from a separate build directory when supported, passes explicit FHS paths, disables static archives, and exports hardened toolchain flags:

```bash
mkdir -p build && cd build
../configure \
  --prefix=/usr \
  --sysconfdir=/etc \
  --localstatedir=/var \
  --libdir=/usr/lib \
  --disable-static \
  --enable-shared \
  CFLAGS="-O2 -pipe -fstack-protector-strong -D_FORTIFY_SOURCE=3" \
  LDFLAGS="-Wl,-O1,--as-needed,-z,relro,-z,now"

make -j"$(nproc)"
make DESTDIR="$PWD/../pkgroot" install
```

### When You Must Run `autoreconf`

If a package applies a distribution patch to `configure.ac` or `Makefile.am`, or pulls directly from a Git tag rather than a release tarball, the pre-generated `configure` script is either stale or absent. Regenerate the autotools files before configuring:

```bash
autoreconf -fiv
```

Running `autoreconf` introduces build-time dependencies on `autoconf`, `automake`, `libtool`, and often `pkg-config` or `gettext-autopoint` (for M4 macros like `PKG_CHECK_MODULES`). Missing M4 macros produce cryptic syntax errors inside `./configure` (such as `PKG_CHECK_MODULES: command not found`) because `autoconf` leaves unrecognized macro names verbatim in the shell script.

### Failure Modes: Libtool `.la` Files and RPATH Leakage

GNU Libtool generates `.la` text files alongside shared libraries to track transitive link dependencies on non-ELF platforms. On modern Linux distributions using ELF dynamic linkers (`ld.so`) and `pkg-config`, `.la` files cause cascading over-linking and embed build-time `DESTDIR` paths.

- **Over-linking via `.la` files**: If `libfoo.la` references `/usr/lib/libbar.la`, upgrading `libbar` or removing its `-dev` package breaks unrelated builds that link `libfoo`.
- **RPATH injection**: `libtool` sometimes embeds `-rpath /tmp/build/pkgroot/usr/lib` when libraries are relinked during `make install`.

> [!WARNING]
> Delete `*.la` files at the end of every Autotools `install` step (`find "$pkgroot" -name '*.la' -delete`) unless the package uses `libltdl` plugins that explicitly load `.la` metadata at runtime. Audit binaries with `readelf -d` or `chrpath -l` to strip stray build-directory `RPATH`/`RUNPATH` entries.

## CMake

CMake replaces M4 and shell-script probing with a cross-platform DSL (`CMakeLists.txt`). While CMake historically generated Makefiles, modern distribution packaging pairs it with the **Ninja** backend (`-G Ninja`) to eliminate recursive `make` overhead and maximize core saturation.

### Modern Distribution CMake Invocation

CMake 3.13+ supports `-S` (source directory) and `-B` (build directory) without `cd` gymnastics, and `cmake --build` / `cmake --install` abstract the underlying generator:

```bash
cmake -S . -B build -G Ninja \
  -DCMAKE_BUILD_TYPE=None \
  -DCMAKE_INSTALL_PREFIX=/usr \
  -DCMAKE_INSTALL_LIBDIR=lib \
  -DCMAKE_INSTALL_SYSCONFDIR=/etc \
  -DBUILD_SHARED_LIBS=ON \
  -DCMAKE_C_FLAGS_RELEASE="" \
  -DCMAKE_CXX_FLAGS_RELEASE="" \
  -Wno-dev

cmake --build build --parallel "$(nproc)"
DESTDIR="$PWD/pkgroot" cmake --install build
```

Notice `-DCMAKE_BUILD_TYPE=None` (or `RelWithDebInfo` depending on distro policy). In CMake, `-DCMAKE_BUILD_TYPE=Release` appends `-O3 -DNDEBUG`, which overrides or conflicts with distribution-wide `CFLAGS`/`CXXFLAGS` (for example, overriding `-O2` or stripping assertions where distro policy keeps them). Setting `CMAKE_BUILD_TYPE=None` instructs CMake to respect the `CFLAGS`, `CXXFLAGS`, and `LDFLAGS` environment variables verbatim.

### Failure Modes in CMake Packaging

1. **Multi-arch `lib64` drift**: On x86_64 systems where `/usr/lib64` exists (or Debian multiarch triplets), `GNUInstallDirs` auto-detects `CMAKE_INSTALL_LIBDIR` as `lib64` or `lib/x86_64-linux-gnu`. Always pass `-DCMAKE_INSTALL_LIBDIR=...` explicitly to match your distribution's [Filesystem Hierarchy Standard](../01-anatomy-of-a-linux-system/02-filesystem-hierarchy-standard.md) layout.
2. **Vendored `FetchContent` network access**: Upstream `CMakeLists.txt` files frequently call `FetchContent_Declare()` or `ExternalProject_Add()` to clone GitHub dependencies during `cmake -S . -B build`. In an isolated, offline build sandbox, this fails immediately. Pass `-DFETCHCONTENT_FULLY_DISCONNECTED=ON` or patch `find_package()` calls to consume system libraries.
3. **Exported CMake targets with build paths**: `install(EXPORT ...)` generates `*Targets.cmake` files. If upstream hardcodes `${CMAKE_BINARY_DIR}` instead of generator expressions (`$<BUILD_INTERFACE:...>` vs `$<INSTALL_INTERFACE:...>`), downstream packages fail to find headers after the build directory is deleted.

## Meson and Ninja

Meson was designed specifically around distribution packaging and cross-compilation pain points. Its configuration language (`meson.build`) is intentionally non-Turing-complete—no arbitrary shell execution or user-defined functions—which guarantees fast, predictable dependency graphs executed by Ninja.

### Standard Meson + Ninja Workflow

Meson enforces out-of-source builds and ships a standardized `setup`, `compile`, `test`, `install` CLI:

```bash
meson setup build \
  --prefix=/usr \
  --libexecdir=lib \
  --sbindir=bin \
  --buildtype=plain \
  --auto-features=enabled \
  --wrap-mode=nodownload \
  -Db_lto=true \
  -Db_pie=true

meson compile -C build -j "$(nproc)"
meson test -C build --no-rebuild --print-errorlogs
meson install -C build --destdir "$PWD/pkgroot" --no-rebuild
```

### Critical Meson Flags for Distributions

- **`--buildtype=plain`**: Just like `CMAKE_BUILD_TYPE=None`, `plain` prevents Meson from injecting its own `-O2`/`-O3`/`-g` flags, letting your packaging wrapper's `CFLAGS`/`CXXFLAGS`/`LDFLAGS` take full control.
- **`--auto-features=enabled`**: Forces every `feature` option (`get_option('foo')` with `auto` default) to `enabled`. Without this, a missing optional build dependency silently disables a feature (such as `libzstd` compression or `systemd` socket activation) instead of failing the build. Explicit `-Dfoo=disabled` overrides `--auto-features=enabled` per option.
- **`--wrap-mode=nodownload`**: Blocks Meson subproject wraps from downloading tarballs or cloning Git repos at configure time, enforcing offline hermetic builds.
- **`--no-rebuild`**: Passed to `meson test` and `meson install` so Ninja does not re-trigger compilation under `fakeroot` or during the test phase if timestamps shifted.

### Ninja Execution Mechanics and Memory Pressure

Ninja builds are flat, non-recursive DAGs (`build.ninja`). By default, Ninja spawns `nproc + 2` parallel jobs. For C++ template-heavy codebases (LLVM, WebKit, Chromium) or Link-Time Optimization (`-Db_lto=true`), launching 32 parallel `cc1plus` or `ld.lld` processes on a 16 GB RAM builder triggers the Linux OOM killer.

Meson and Ninja provide **job pools** (`console`, `link_pool`) and explicit concurrency caps:

```bash
# Cap total jobs based on available RAM (~2 GiB per C++ link/compile job)
avail_gb=$(awk '/MemAvailable/ {printf "%d", $2/1024/1024}' /proc/meminfo)
jobs=$(( avail_gb / 2 ))
[ "$jobs" -lt 1 ] && jobs=1
[ "$jobs" -gt "$(nproc)" ] && jobs=$(nproc)

meson compile -C build -j "$jobs"
```

For systems bootstrapping a minimal distribution without Python (Meson's runtime), **Muon** (a C99 reimplementation of Meson) paired with **Samurai** (`samu`, a C99 reimplementation of Ninja) can interpret `meson.build` and `build.ninja` files with zero Python dependency.

## Unified Packaging Wrapper Pattern

Distribution build tools (`debhelper`, `rpmbuild`, `makepkg`, `abuild`) standardize these invocations into reusable macros so individual recipes stay concise and uniform. Below is a minimal, runnable shell helper demonstrating how a custom distribution builder normalizes all three systems around a shared `DESTDIR` and environment contract:

```bash
#!/usr/bin/env bash
set -euo pipefail

export CFLAGS="${CFLAGS:--O2 -pipe -fstack-protector-strong -fno-plt}"
export CXXFLAGS="${CXXFLAGS:-$CFLAGS}"
export LDFLAGS="${LDFLAGS:--Wl,-O1,--sort-common,--as-needed,-z,relro,-z,now}"

build_pkg() {
  local sys="$1" src="$2" stage="$3"
  shift 3

  case "$sys" in
    autotools)
      mkdir -p "$src/_build"
      (
        cd "$src/_build"
        ../configure --prefix=/usr --sysconfdir=/etc --localstatedir=/var --disable-static "$@"
        make -j"$(nproc)"
        make DESTDIR="$stage" install
      )
      find "$stage" -name '*.la' -delete
      ;;
    cmake)
      cmake -S "$src" -B "$src/_build" -G Ninja \
        -DCMAKE_BUILD_TYPE=None \
        -DCMAKE_INSTALL_PREFIX=/usr \
        -DCMAKE_INSTALL_LIBDIR=lib \
        -DBUILD_SHARED_LIBS=ON \
        -DFETCHCONTENT_FULLY_DISCONNECTED=ON "$@"
      cmake --build "$src/_build" -j"$(nproc)"
      DESTDIR="$stage" cmake --install "$src/_build"
      ;;
    meson)
      meson setup "$src/_build" "$src" \
        --prefix=/usr \
        --buildtype=plain \
        --auto-features=enabled \
        --wrap-mode=nodownload "$@"
      meson compile -C "$src/_build" -j"$(nproc)"
      meson install -C "$src/_build" --destdir "$stage" --no-rebuild
      ;;
    *)
      printf 'Unsupported build system: %s\n' "$sys" >&2
      return 1
      ;;
  esac
}
```

## Choosing and Auditing Build Output

Regardless of whether `make`, `cmake`, or `meson` generated the staged tree, verify three invariants before archiving `pkgroot`:

1. **No host-path leaks**: Grep `pkgroot` for the temporary build directory path (`grep -rn "$PWD" pkgroot/usr/lib/pkgconfig pkgroot/usr/lib/cmake`). Hardcoded staging paths break downstream builds.
2. **Consistent `pkg-config` locations**: Architecture-dependent `.pc` files belong in `/usr/lib/pkgconfig` (or `/usr/lib/<triplet>/pkgconfig`); architecture-independent `.pc` files belong in `/usr/share/pkgconfig`.
3. **No accidental static-only or stripped-symbol mismatches**: Verify ELF objects with `file` and `readelf -d` before the packaging tool runs `strip` and splits `-dbg` packages, as covered in [Quality Assurance: Testing and Linting](05-qa-testing-and-linting.md).
