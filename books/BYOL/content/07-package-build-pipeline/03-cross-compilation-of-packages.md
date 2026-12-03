---
title: Cross-Compilation of Packages
---

# Cross-Compilation of Packages

Building an `aarch64` or `riscv64` Linux distribution on high-core-count `x86_64` CI runners requires cross-compilation: executing compiler binaries on one CPU architecture to emit ELF objects linked against libraries of another architecture. Cross-compiling a single static binary is trivial; cross-compiling hundreds of interconnected packages—where `pkg-config`, CMake, Autotools, Python C extensions, and code generators all probe the environment—breaks whenever build-host headers, libraries, or executables leak into the target build graph.

## Build, Host, and Target Triplets

GNU and LLVM toolchains classify machines into three distinct roles using `<arch>-<vendor>-<os>-<abi>` triplets (for example, `x86_64-pc-linux-gnu` or `aarch64-unknown-linux-musl`):

| Role | Meaning | Example (Compiling `gcc` on x86_64 for an ARM64 target) |
| :--- | :--- | :--- |
| **`build`** | Machine running the build commands right now | `x86_64-pc-linux-gnu` |
| **`host`** | Machine where the compiled binaries will execute | `aarch64-unknown-linux-gnu` |
| **`target`** | Machine for which a compiler/assembler emits code (relevant only for compilers/binutils) | `aarch64-unknown-linux-gnu` (or `riscv64-unknown-linux-gnu` for a Canadian cross) |

For 99% of user-space packages (`zlib`, `openssl`, `systemd`, `mesa`), `target` is irrelevant; only **`build`** and **`host`** matter.

> [!IMPORTANT]
> CMake and Meson invert Autotools' terminology. In Autotools, `--host` is the machine the built binary runs on. In Meson, `host_machine` matches Autotools `--host`, whereas in CMake `CMAKE_SYSTEM_PROCESSOR` and `CMAKE_C_COMPILER` describe the target/host machine and `CMAKE_HOST_SYSTEM_PROCESSOR` describes the builder. Always verify which role a variable refers to before writing a wrapper.

## Sysroot and `pkg-config` Isolation

A **sysroot** (`/opt/sysroots/aarch64`) is a directory containing the target architecture's `/usr/include`, `/usr/lib`, and `/lib` tree—populated by unpacking the target's `glibc`/`musl` and `-dev` packages built earlier in the pipeline.

Without strict sysroot isolation, compilers and `pkg-config` fall back to `/usr/include` and `/usr/lib` on the `x86_64` builder, causing subtle ABI corruption (wrong `off_t` size, wrong struct padding, or `file in wrong format` linker errors).

### Compiler and Linker Sysroot Flags

```bash
export TARGET_TRIPLE="aarch64-linux-gnu"
export SYSROOT="/var/lib/byol/sysroots/${TARGET_TRIPLE}"

export CC="${TARGET_TRIPLE}-gcc --sysroot=${SYSROOT}"
export CXX="${TARGET_TRIPLE}-g++ --sysroot=${SYSROOT}"
export AR="${TARGET_TRIPLE}-ar"
export RANLIB="${TARGET_TRIPLE}-ranlib"
export STRIP="${TARGET_TRIPLE}-strip"
```

### Isolating `pkg-config`

Standard `pkg-config` searches `/usr/lib/pkgconfig` and `/usr/share/pkgconfig` on the build host by default. To redirect it exclusively to the target sysroot:

```bash
export PKG_CONFIG_SYSROOT_DIR="${SYSROOT}"
export PKG_CONFIG_PATH=""
export PKG_CONFIG_LIBDIR="${SYSROOT}/usr/lib/pkgconfig:${SYSROOT}/usr/share/pkgconfig"
```

Setting `PKG_CONFIG_LIBDIR` **replaces** the built-in default search path, whereas `PKG_CONFIG_PATH` only **prepends** to it. When `PKG_CONFIG_SYSROOT_DIR` is set, `pkg-config` automatically rewrites `-I/usr/include/foo` to `-I${SYSROOT}/usr/include/foo` and `-L/usr/lib` to `-L${SYSROOT}/usr/lib`. Leaving `PKG_CONFIG_PATH` populated or `PKG_CONFIG_LIBDIR` unset is the single most common cause of cross-build host contamination.

> [!TIP]
> Prefer `pkgconf` over legacy `pkg-config` in distribution build containers. `pkgconf` supports `--personality` profiles and strict sysroot path rewriting with fewer edge-case bugs in `.pc` variable expansion.

## Configuring Each Build System for Cross-Compilation

### GNU Autotools

Autotools triggers cross-compilation mode whenever `--build` and `--host` differ:

```bash
./configure \
  --build="$(./config.guess)" \
  --host=aarch64-linux-gnu \
  --prefix=/usr \
  --sysconfdir=/etc \
  --with-sysroot="${SYSROOT}"
```

#### Handling `AC_RUN_IFELSE` Probes

Some `configure.ac` scripts compile and execute a small test binary (`AC_RUN_IFELSE`) to check `malloc(0)` behavior, stack direction, or `strnlen` correctness. In cross-compilation, the builder cannot execute an `aarch64` binary, so `configure` aborts unless a cached answer is provided via `ac_cv_*` environment variables or a `config.site` file:

```bash
export ac_cv_func_malloc_0_nonnull=yes
export ac_cv_func_realloc_0_nonnull=yes
```

### CMake Toolchain Files

CMake reads cross-compilation settings from a toolchain file passed via `-DCMAKE_TOOLCHAIN_FILE=...`. Never pass cross-compilers solely via `CC=` when you also need CMake's `find_package()` to ignore host libraries:

```cmake
# aarch64-toolchain.cmake
set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR aarch64)

set(CMAKE_SYSROOT "$ENV{SYSROOT}")
set(CMAKE_C_COMPILER aarch64-linux-gnu-gcc)
set(CMAKE_CXX_COMPILER aarch64-linux-gnu-g++)

# Search for programs on the build host, but headers/libraries/packages ONLY in SYSROOT
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
```

Invoke CMake with the toolchain file:

```bash
cmake -S . -B build -G Ninja \
  -DCMAKE_TOOLCHAIN_FILE="$PWD/aarch64-toolchain.cmake" \
  -DCMAKE_BUILD_TYPE=None \
  -DCMAKE_INSTALL_PREFIX=/usr \
  -DCMAKE_INSTALL_LIBDIR=lib
```

Setting `CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY` and `INCLUDE ONLY` prevents CMake's `find_library()` and `find_path()` from falling back to `/usr/lib/x86_64-linux-gnu` if a target dependency is missing from the sysroot.

### Meson Cross Files

Meson separates build-machine tools from host-machine tools cleanly using an INI-format cross file (`--cross-file`):

```ini
# aarch64-cross.ini
[binaries]
c = 'aarch64-linux-gnu-gcc'
cpp = 'aarch64-linux-gnu-g++'
ar = 'aarch64-linux-gnu-ar'
strip = 'aarch64-linux-gnu-strip'
pkg-config = 'pkgconf'

[built-in options]
c_args = ['--sysroot=/var/lib/byol/sysroots/aarch64-linux-gnu']
c_link_args = ['--sysroot=/var/lib/byol/sysroots/aarch64-linux-gnu']
cpp_args = ['--sysroot=/var/lib/byol/sysroots/aarch64-linux-gnu']
cpp_link_args = ['--sysroot=/var/lib/byol/sysroots/aarch64-linux-gnu']

[properties]
sys_root = '/var/lib/byol/sysroots/aarch64-linux-gnu'
pkg_config_libdir = '/var/lib/byol/sysroots/aarch64-linux-gnu/usr/lib/pkgconfig:/var/lib/byol/sysroots/aarch64-linux-gnu/usr/share/pkgconfig'

[host_machine]
system = 'linux'
cpu_family = 'aarch64'
cpu = 'aarch64'
endian = 'little'
```

```bash
meson setup build --cross-file aarch64-cross.ini --prefix=/usr --buildtype=plain
```

Meson natively tracks `native: true` targets inside `meson.build`—meaning if a package compiles a code-generator binary with `native: true`, Meson automatically invokes the build-host compiler (`gcc`) instead of `aarch64-linux-gnu-gcc`, while linking the final product with the cross-compiler.

## Cross-Compiling Non-C/C++ Ecosystems

Modern distributions ship Rust, Go, and Python packages in the base system. Each toolchain uses its own cross-compilation conventions:

- **Rust (`cargo`)**: Rust targets are configured via `--target aarch64-unknown-linux-gnu`. When a crate links C libraries (via `cc` or `pkg-config` crates), Cargo requires the target-specific linker and sysroot flags:
  ```bash
  export CARGO_BUILD_TARGET="aarch64-unknown-linux-gnu"
  export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER="aarch64-linux-gnu-gcc"
  export RUSTFLAGS="-C link-arg=--sysroot=${SYSROOT}"
  ```
- **Go**: Pure-Go binaries cross-compile with `GOOS=linux GOARCH=arm64 CGO_ENABLED=0`. When `CGO_ENABLED=1` is required (for example, `systemd` or `sqlite3` bindings), set `CC_FOR_TARGET="aarch64-linux-gnu-gcc --sysroot=${SYSROOT}"` alongside `GOOS=linux GOARCH=arm64`.
- **Python C Extensions**: Standard `python3 -m build` probes `sysconfig` of the running Python interpreter, returning `x86_64` flags. Use `crossenv` or `meson-python` (passing `-Csetup-args=--cross-file=aarch64-cross.ini`) so `setuptools` or `meson` reads the target Python's `_sysconfigdata` inside `${SYSROOT}`.

## Build-Time Code Generators vs. `qemu-user`

Many packages (GObject Introspection `g-ir-scanner`, Qt `moc`, Protobuf `protoc`, Perl/Python bytecode compilers) execute newly built tools during the build to generate headers, `.gir` metadata, or man pages. Two strategies exist:

1. **Two-pass native + cross build**: Build the package's host-tools subset first for `build` (`x86_64`), install `protoc` or `wayland-scanner` into a host-tools prefix on `PATH`, and then cross-compile the package for `host` (`aarch64`) pointing at the native tool. This is the cleanest, fastest, and most deterministic approach used by Buildroot, Yocto, and Void Linux (`xbps-src`).
2. **User-mode emulation (`qemu-user-static` + `binfmt_misc`)**: Register `qemu-aarch64-static` in the kernel's `binfmt_misc` handler so the `x86_64` kernel transparently executes `aarch64` binaries during `make` or `meson test`. While convenient for `gobject-introspection`, `qemu-user` adds 10x–30x CPU overhead, masks broken cross-compilation logic in upstream build scripts, and occasionally hits unsupported `ioctl`/`clone3` syscalls.

> [!WARNING]
> If you rely on `qemu-user` during cross-builds, disable it for `configure` probes or explicitly verify ELF machine headers (`readelf -h pkgroot/usr/bin/* | grep Machine`) at the end of the build. Otherwise, an accidentally host-compiled binary will execute normally under CI and silently ship `x86_64` code inside an `aarch64` package.
