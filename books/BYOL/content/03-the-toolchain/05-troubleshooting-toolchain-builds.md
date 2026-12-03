---
title: 'Troubleshooting: Toolchain Build Failures'
---

# Troubleshooting: Toolchain Build Failures

Cross-compilation and multi-pass toolchain builds fail differently from ordinary application builds. When a package fails to compile, the error usually points to a missing header or a syntax issue in that package. When a toolchain build fails, the root cause is often two passes earlier: a leaked host header, an unpatched dynamic linker path, a misconfigured `--with-sysroot`, or a compiler pass that silently linked against the host's `libc`.

Diagnosing these failures requires inspecting the exact compiler driver configuration, preprocessor search paths, and ELF headers of intermediate binaries rather than guessing from the final `make` error line.

## Systematic Triage Workflow

Before changing build flags or re-running `make`, isolate the failure layer:

1. **Preserve the full build log and run single-threaded.** Parallel builds (`make -j$(nproc)`) interleave stdout and stderr from unrelated compilation units, hiding the actual failing command. Re-run with `make -j1 V=1` (or `VERBOSE=1` for CMake, `ninja -v` for Meson/Ninja) to capture the exact failing invocation.
2. **Identify the pass and role.** Determine whether the failure occurred in the host-to-cross binutils, GCC Pass 1 (freestanding/no-libc), Linux UAPI headers, target C library (`glibc` or `musl`), or GCC Pass 2 (full C/C++ with target `libgcc` and `libstdc++`).
3. **Check environment hygiene.** Host environment variables frequently override `./configure` flags. Verify that `CPATH`, `C_INCLUDE_PATH`, `CPLUS_INCLUDE_PATH`, `LIBRARY_PATH`, `LD_LIBRARY_PATH`, `PKG_CONFIG_PATH`, and `CFLAGS`/`LDFLAGS` are unset or explicitly scoped.

```bash
# Audit environment variables that commonly poison cross-toolchain builds
env | grep -E '^(CC|CXX|LD|AR|AS|RANLIB|CFLAGS|CXXFLAGS|LDFLAGS|CPATH|C_INCLUDE_PATH|CPLUS_INCLUDE_PATH|LIBRARY_PATH|LD_LIBRARY_PATH|PKG_CONFIG_PATH)='
```

> [!WARNING]
> Setting `LD_LIBRARY_PATH` or `LIBRARY_PATH` globally in a build container can cause `ld` during GCC Pass 1 or `glibc` configuration to resolve host shared libraries instead of target sysroot libraries, producing binaries that work on the build host and segfault or fail with `ENOENT` in the target rootfs.

## Host Contamination and Sysroot Leaks

The most insidious toolchain failures are silent host leaks: the build succeeds on the host machine because the host happens to share the target architecture (for example, `x86_64-pc-linux-gnu` building for `x86_64-custom-linux-gnu`), while secretly embedding host paths or host symbols.

### Detecting Leaked Header Search Paths

Use the compiler's `-v` and `-E` flags to dump the exact preprocessor include search order. Every path in the target cross-compiler's search list must reside inside your toolchain prefix or `--with-sysroot`; any bare `/usr/include` or `/usr/local/include` indicates a misconfigured `--with-sysroot` or `--without-headers` leak.

```bash
# Inspect include search paths for the target C compiler
$TARGET-gcc -xc -E -v /dev/null 2>&1 | sed -n '/#include <...> search starts here:/,/End of search list./p'
```

If `/usr/include` appears in the output above, check how GCC was configured with `$TARGET-gcc -v`. Common causes include:

- Omitting `--with-sysroot=$SYSROOT` during `binutils` and `gcc` configuration.
- Passing `--with-native-system-header-dir=/usr/include` when your sysroot places headers directly under `$SYSROOT/include` instead of `$SYSROOT/usr/include` (common in minimal or `musl`-based layouts).
- Running `fixincludes` during GCC Pass 1 without disabling or constraining it, which copies and mutates host headers into GCC's private `include-fixed/` directory.

### Detecting Leaked Libraries and Dynamic Linkers

Verify compiled test binaries and shared libraries using `readelf`, never `ldd` alone. Running `ldd` executes the binary via the host's dynamic linker, which can crash on foreign-architecture binaries or report host library resolutions for a target binary.

```bash
# Compile a minimal test binary and inspect its ELF interpreter and needed libraries
echo 'int main(void) { return 0; }' | $TARGET-gcc -x c - -o /tmp/abi_probe
readelf -l /tmp/abi_probe | grep -E 'Requesting program interpreter'
readelf -d /tmp/abi_probe | grep -E 'NEEDED|RPATH|RUNPATH'
```

Expected interpreter paths depend on the target C library and architecture:

| Target Triplet | C Library | Expected `PT_INTERP` |
| :--- | :--- | :--- |
| `x86_64-*-linux-gnu` | glibc | `/lib64/ld-linux-x86-64.so.2` (or `/lib/ld-linux-x86-64.so.2` on merged `/usr` without `lib64`) |
| `aarch64-*-linux-gnu` | glibc | `/lib/ld-linux-aarch64.so.1` |
| `x86_64-*-linux-musl` | musl | `/lib/ld-musl-x86_64.so.1` |
| `aarch64-*-linux-musl` | musl | `/lib/ld-musl-aarch64.so.1` |

If `readelf -l` shows a path prefixed with your build directory (such as `/home/builder/sysroot/lib/ld-linux-x86-64.so.2`), you passed the sysroot path to `--libdir` or `--prefix` during `glibc`/`musl` installation instead of using `DESTDIR=$SYSROOT` with `--prefix=/usr`.

## GCC Pass 1 and Pass 2 Failure Modes

Two-pass bootstrapping breaks the circular dependency between GCC and the target C library. Each pass has distinct failure signatures. See [The Bootstrap Process](02-the-bootstrap-process.md) for the full dependency graph.

### Missing or Truncated `limits.h` in Pass 2

**Symptom:** Building target packages or `libstdc++` fails with `MB_LEN_MAX undeclared` or `#include_next <limits.h>` errors.

**Cause:** GCC generates its own `limits.h` during compilation. If target C library headers are not yet installed in `$SYSROOT/usr/include` when GCC Pass 1 runs, GCC generates a stub `limits.h` without `#include_next <limits.h>`. In Pass 2, if `make` reuses an existing build directory or if `--with-sysroot` headers are still not visible at the path GCC expects, GCC fails to wrap the libc `limits.h`.

**Fix:** Always build GCC Pass 2 in a clean build directory after the target C library headers are installed into `$SYSROOT/usr/include`. When building GCC Pass 1 manually, ensure `syslimits.h` and `limits.h` are regenerated cleanly in Pass 2, or explicitly construct the combined `limits.h` from `gcc/limitx.h`, `gcc/glimits.h`, and `gcc/limity.h`.

### `libgcc` and Thread Support Mismatches

**Symptom:** `glibc` or `libstdc++` fails with `undefined reference to __pthread_key_create` or `gthr-default.h: No such file or directory`.

**Cause:** GCC Pass 1 must be built with `--disable-threads` and `--disable-shared` (with `--with-newlib` or `--without-headers`) so `libgcc` does not try to include `<pthread.h>` or link against `libc.so` before the C library exists. GCC Pass 2 must then be built with `--enable-threads=posix` and `--enable-shared`. If Pass 2 accidentally reuses Pass 1's `libgcc` artifacts or keeps `--disable-threads`, C++11 `std::thread` and exception unwinding break.

```bash
# Verify thread model and configuration flags of the built cross-compiler
$TARGET-gcc -v 2>&1 | grep -E 'Thread model|Configured with'
```

### `libstdc++` Configure Failing with "Link tests are not allowed after GCC_NO_EXECUTABLES"

**Symptom:** During GCC Pass 2 or standalone `libstdc++-v3` configuration, `configure` aborts with:
`configure: error: Link tests are not allowed after GCC_NO_EXECUTABLES.`

**Cause:** `libstdc++`'s `configure` script attempted to compile and link a small test program with the newly built `xgcc`, and linking failed. Because `xgcc` could not produce an executable, Autoconf fell back to `GCC_NO_EXECUTABLES` and aborted on the next link check.

**Diagnosis:** Open `<build-dir>/$TARGET/libstdc++-v3/config.log` and search backwards from the end for `failed program was:` or `cannot find`. Almost always, one of the following is missing from `$SYSROOT`:
- `crt1.o`, `crti.o`, or `crtn.o` (C runtime startup objects not installed into `$SYSROOT/usr/lib` or `$SYSROOT/lib`).
- `libc.so` linker script pointing to an absolute host path rather than relative sysroot paths.
- Target `linux/` kernel headers missing from `$SYSROOT/usr/include`.

> [!TIP]
> Never debug an Autoconf failure from `make` stdout alone. The real compiler or linker error is always recorded verbatim in `config.log` inside the failing subdirectory (for example, `$TARGET/libstdc++-v3/config.log` or `$TARGET/libgomp/config.log`).

## C Library (`glibc` and `musl`) Failure Modes

### `glibc` `configure` Rejecting Kernel Headers or Host Tools

`glibc` strictly enforces minimum versions of `binutils`, `gcc`, `make`, `bison`, `gawk`, `python3`, and sanitized Linux kernel headers (`make headers_install`).

- **Broken `awk` or `mawk`:** Debian/Ubuntu hosts often ship `mawk` as `/usr/bin/awk`. Certain `glibc` `gen-sorted.awk` scripts fail or produce malformed header lists under `mawk`; install `gawk`.
- **Missing `libc_cv_forced_unwind=yes` in legacy bootstraps:** Modern `glibc` (2.34+) merged `libpthread`, `libdl`, `libutil`, and `libanl` into `libc.so.6`. If you see configure failures around `forced unwind support`, verify that Pass 1 GCC included `--enable-initfini-array` and target binutils matches a supported version.
- **`SYSROOT/usr/lib/libc.so` absolute path trap:** `glibc` installs `libc.so` as a GNU ld linker script rather than a binary ELF file. Inspect it directly:

```text
/* GNU ld script */
OUTPUT_FORMAT(elf64-x86-64)
GROUP ( /lib/libc.so.6 /usr/lib/libc_nonshared.a  AS_NEEDED ( /lib/ld-linux-x86-64.so.2 ) )
```

When `--with-sysroot=$SYSROOT` is passed to `ld`, GNU `ld` automatically prepends `$SYSROOT` to absolute paths inside `GROUP (...)`. If `ld` was built *without* `--with-sysroot`, it resolves `/lib/libc.so.6` against the **build host's** `/lib/libc.so.6`!

### `musl` Dynamic Linker and Symlink Failures

`musl` combines the C library and dynamic linker into a single shared object (`libc.so`). On target systems, `/lib/ld-musl-<arch>.so.1` must be a symlink to `libc.so` (often `/lib/libc.so`).

- **Missing dynamic linker symlink in rootfs:** Programs compile and link cleanly against `$SYSROOT/usr/lib/libc.so`, but fail to execute in QEMU or on target hardware with `No such file or directory` (the kernel returns `ENOENT` when `PT_INTERP` does not exist).
- **Relative symlink breakage across `/usr`-merged vs unmerged layouts:** If `libc.so` lives in `/usr/lib/libc.so` and `/lib` is not a symlink to `/usr/lib`, `/lib/ld-musl-x86_64.so.1 -> ../usr/lib/libc.so` must resolve cleanly inside the target rootfs without escaping `$SYSROOT`.

## Linker, Assembler, and LTO Failures

### `relocation truncated to fit` and `-fPIC` / PIE Mismatches

**Symptom:** `ld` fails with `relocation R_X86_64_PC32 against symbol ... can not be used when making a shared object; recompile with -fPIC`.

**Cause:** Static archives (`libfoo.a`) compiled without `-fPIC` are being linked into a shared library or a Position Independent Executable (`-pie`). Modern GCC defaults to `--enable-default-pie`. Ensure static libraries intended for linking into shared objects or PIE binaries are compiled with `-fPIC`, or pass `-no-pie` where static non-PIC code is intentionally built.

### LTO Plugin Mismatch (`liblto_plugin.so`)

**Symptom:** `ar` or `ranlib` fails with `Cannot load plugin .../liblto_plugin.so` or `plugin needed to handle lto object`.

**Cause:** When `gcc` compiles objects with `-flto`, the resulting `.o` files contain GIMPLE intermediate representation instead of standard ELF sections. Invoking host `ar` or `ranlib` instead of `$TARGET-gcc-ar` and `$TARGET-gcc-ranlib` (or passing `--enable-plugins` to `binutils` during build) fails to index LTO symbols, causing undefined symbol errors at link time.

### Parallel Build Races and Stamp Corruption

When a toolchain build fails midway and you edit a configure flag, reusing the dirty build directory frequently causes stale `config.cache` or `Makefile` dependency stamps to mask the fix. Always delete the failing component's `build/` directory (keeping source tarballs intact) before re-running `./configure` with corrected flags.

## Automated Toolchain Verification Script

Run a smoke-test suite immediately after completing the toolchain build, before building any target distribution packages. The script below verifies freestanding compilation, C++ standard library linking, static linking, dynamic ELF interpreter paths, and zero host-library leakage:

```bash
#!/usr/bin/env bash
set -euo pipefail

: "${TARGET:?Set TARGET (e.g. x86_64-custom-linux-gnu)}"
: "${SYSROOT:?Set SYSROOT (e.g. /opt/cross/sysroot)}"

WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

echo "[1/4] Checking header search paths for host leaks..."
if $TARGET-gcc -xc -E -v /dev/null 2>&1 | grep -Eq '^\s+/usr/(local/)?include$'; then
    echo "ERROR: Bare host /usr/include found in $TARGET-gcc search path!" >&2
    exit 1
fi

echo "[2/4] Testing dynamic C compilation and ELF PT_INTERP..."
cat <<'EOF' > "$WORKDIR/test_c.c"
#include <stdio.h>
#include <limits.h>
int main(void) {
    printf("CHAR_BIT=%d\n", CHAR_BIT);
    return 0;
}
EOF
$TARGET-gcc -Wall -Werror "$WORKDIR/test_c.c" -o "$WORKDIR/test_c"
readelf -l "$WORKDIR/test_c" | grep -q 'Requesting program interpreter'

echo "[3/4] Testing static C compilation..."
$TARGET-gcc -static "$WORKDIR/test_c.c" -o "$WORKDIR/test_c_static"
file "$WORKDIR/test_c_static" | grep -qi 'statically linked'

echo "[4/4] Testing C++ compilation and libstdc++ linking..."
cat <<'EOF' > "$WORKDIR/test_cpp.cpp"
#include <iostream>
#include <thread>
int main() {
    std::thread t([]() { std::cout << "ok\n"; });
    t.join();
    return 0;
}
EOF
$TARGET-g++ -std=c++20 -pthread "$WORKDIR/test_cpp.cpp" -o "$WORKDIR/test_cpp"
readelf -d "$WORKDIR/test_cpp" | grep -q 'libstdc++.so'

echo "PASS: Toolchain $TARGET passed all sanity checks."
```

If all four checks pass and `readelf -d` shows no host-specific `RUNPATH` entries pointing outside the target rootfs, the toolchain is ready to build core userland packages.
