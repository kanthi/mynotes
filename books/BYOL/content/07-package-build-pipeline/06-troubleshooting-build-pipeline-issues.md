---
title: 'Troubleshooting: Build Pipeline Issues'
---

# Troubleshooting: Build Pipeline Issues

Build pipeline failures rarely surface at the exact line that caused them. An Autotools `configure` script reports a missing library when the real problem is an incompatible compiler flag; a linker fails with `undefined reference` because a static archive appeared before its consumer on the command line; or `cc1plus` dies with exit code `137` because Ninja spawned too many LTO link jobs for the container's cgroup memory limit. Effective triage starts by reading the build system's structured diagnostic logs rather than the last ten lines of stdout.

## Reading Build System Diagnostic Logs

Each build system writes a detailed probe log that records the exact compiler invocation, `stderr`, and exit status for every failed check:

| Build System | Primary Diagnostic Log | What It Reveals |
| :--- | :--- | :--- |
| GNU Autotools | `build/config.log` | Exact `gcc` test program, `CFLAGS`/`LDFLAGS`, and linker error for every `checking for... no` line. |
| CMake | `build/CMakeFiles/CMakeConfigureLog.yaml` (CMake 3.26+) or `CMakeError.log` | Failed `try_compile` sources, `find_package()` search paths, and compiler probe output. |
| Meson | `build/meson-logs/meson-log.txt` | Full `pkg-config` queries, cross-file resolution, and failed compiler/linker sanity checks. |
| Ninja | `ninja -C build -v` / `ninja -C build -d explain` | Exact command lines (`-v`) and why a target was rebuilt (`-d explain`). |

> [!TIP]
> When `configure` fails with `error: C compiler cannot create executables`, open `config.log`, search for `cannot create executables`, and read upward 20 lines. Nine times out of ten, `LDFLAGS` contains a typo or `--sysroot` points to a directory missing `crt1.o`.

## Compiler and Linker Failures

### GCC 14/15 Strictness (`-Werror=implicit-function-declaration`)

Modern GCC (14+) promotes legacy C99 constraint violations—implicit function declarations, implicit `int` return types, and incompatible pointer conversions—from warnings to hard errors. Older upstream tarballs fail with:

```text
error: implicit declaration of function 'strlcpy' [-Wimplicit-function-declaration]
error: passing argument 2 of 'foo' from incompatible pointer type [-Wincompatible-pointer-types]
```

**Diagnosis and Fix**:
- Prefer patching the missing `#include <string.h>` or fixing the function prototype in the source so the fix can be upstreamed.
- For unmaintained legacy packages where patching hundreds of call sites is impractical, scope `-Wno-error=implicit-function-declaration` or `-std=gnu17` to that single recipe's `CFLAGS` rather than relaxing distribution-wide defaults.

### `multiple definition of` (`-fno-common`)

Since GCC 10, `-fno-common` is the default: defining a global variable without `extern` in a header included by two `.c` files fails at link time with `multiple definition of 'global_state'`. Fix the header by declaring `extern int global_state;` and defining `int global_state = 0;` in exactly one `.c` file.

### `undefined reference` with `--as-needed` and Static Archives

When `LDFLAGS` includes `-Wl,--as-needed`, the GNU `ld` linker discards libraries that resolve no symbols needed by objects *preceding* them on the command line. If an upstream Makefile puts `$(LDFLAGS) $(LIBS)` **before** the `.o` object files (`gcc -lssl -lz main.o`), `ld` drops `-lssl` and `-lz` and then fails on `main.o`.

```bash
# Broken order under --as-needed: libraries precede objects
gcc -Wl,--as-needed -lssl -lcrypto main.o -o app

# Correct order: objects precede libraries
gcc -Wl,--as-needed main.o -o app -lssl -lcrypto
```

### Missing `-fPIC` When Linking Static Libraries into Shared Objects

```text
/usr/bin/ld: libfoo.a(bar.o): relocation R_X86_64_PC32 against symbol `baz' can not be used when making a shared object; recompile with -fPIC
```

This occurs when a shared library (`.so`) links against a static archive (`.a`) that was compiled without `-fPIC` (position-independent code). Rebuild the static dependency with `-fPIC` (or CMake `-DCMAKE_POSITION_INDEPENDENT_CODE=ON`), or switch the link to the shared `.so` variant.

### Missing `-latomic` on 32-bit ARM and RISC-V

On `x86_64` and `aarch64`, 64-bit atomic operations emit native CPU instructions. On `riscv64` (without `Zaamo`/`Zalrsc` sub-word ops) or `armv7l`, GCC emits calls to `__atomic_fetch_add_8` or `__atomic_load_1` in `libatomic`. If a package fails to link with `undefined reference to '__atomic_compare_exchange_1'`, append `-latomic` (or `-Wl,--push-state,--as-needed,-latomic,--pop-state`) for that target architecture.

## Parallelism, OOM Kills, and Race Conditions

### Silent OOM Kills (Exit Code 137 / `Killed signal terminated program cc1plus`)

Inside a cgroup-limited CI container (for example, 8 GB RAM on a 32-core host), `make -j32` or `ninja` launches 32+ C++ compiler or `ld.lld` LTO workers simultaneously, triggering the kernel OOM killer:

```text
g++: fatal error: Killed signal terminated program cc1plus
compilation terminated.
```

**Diagnosis**: Check `dmesg -T | grep -i -E 'oom|killed process'` on the host or inspect `/sys/fs/cgroup/memory.events` (`oom_kill` counter).

**Fix**: Bound `-j` by available cgroup memory (typically 2 GiB per C++ compilation unit and 4 GiB per LTO link) and use `mold` or `lld` instead of `ld.bfd` to cut peak linker memory by 50–70%.

### Race Conditions in Parallel `make`

If a build fails intermittently with `fatal error: generated_header.h: No such file or directory` on `-j16` but succeeds on `-j1`, the upstream `Makefile` is missing a dependency edge between the code generator and the C object rule.

```bash
# Confirm whether the failure is a parallel race
make -j1
```

If `-j1` passes reliably, either patch the missing dependency in `Makefile.am` / `CMakeLists.txt` or restrict that recipe's `make` invocation to `-j1` with a comment explaining the race.

## Cross-Compilation and Staging (`DESTDIR`) Pitfalls

### `Exec format error` During Build

```text
./mk_tables: ./mk_tables: cannot execute binary file: Exec format error
```

The build compiled a helper tool (`mk_tables`) using the cross-compiler (`$CC`) instead of the build-host compiler (`$CC_FOR_BUILD` / `BUILD_CC`), then tried to execute the `aarch64` binary on the `x86_64` builder. Override `CC_FOR_BUILD=gcc` in Autotools, mark the executable `native: true` in Meson, or build the host-tools package first and pass its path (for example, `-DPROTOC_EXECUTABLE=/usr/bin/protoc`) into the cross-build.

### `DESTDIR` Baked into Installed Artifacts

When `pkgroot` is staged at `/tmp/build/pkgroot`, buggy `install` scripts sometimes copy `$DESTDIR` literally into `.pc` files, wrapper scripts, or symlinks:

```bash
# Detect any staging path leaked into text files or symlinks
grep -rn "$pkgroot" "$pkgroot" || true
find "$pkgroot" -type l -lname "*${pkgroot}*" -print
```

**Root Cause**: Upstream used `$(prefix)` during `configure` as `/tmp/build/pkgroot/usr` instead of `--prefix=/usr` + `make DESTDIR="$pkgroot" install`, or wrote `ln -s $(DESTDIR)$(bindir)/foo $(DESTDIR)$(bindir)/bar` instead of `ln -s foo $(DESTDIR)$(bindir)/bar`. Always configure with `--prefix=/usr` and pass `DESTDIR` only at `install` time.

### Clock Skew (`modification time in the future`)

If container clocks drift or an archive extracted files with future timestamps relative to the builder's RTC, `make` prints `Warning: File 'configure.ac' has modification time 3600 s in the future` and loops infinitely re-running `automake` or `autoconf`. Normalize unpacked source timestamps before configuring:

```bash
find "$src" -exec touch -h -d "@${SOURCE_DATE_EPOCH:-$(date +%s)}" {} +
```

## Systematic Triage Checklist

When a build fails in CI, isolate the layer in order rather than guessing flags:

1. **Environment**: Run `env | sort` inside the build sandbox; verify `CC`, `CFLAGS`, `PKG_CONFIG_LIBDIR`, `SOURCE_DATE_EPOCH`, and `LC_ALL`.
2. **Logs**: Read `config.log`, `CMakeConfigureLog.yaml`, or `meson-log.txt` for configure failures; re-run with `VERBOSE=1` or `ninja -v` for compile/link failures.
3. **Concurrency**: Re-run with `-j1` to distinguish missing dependency edges and OOM kills from genuine compiler errors.
4. **Staging**: Run the post-install QA linter from [Quality Assurance: Testing and Linting](05-qa-testing-and-linting.md) to catch `RPATH`, `TEXTREL`, and `DESTDIR` leaks before packaging.
