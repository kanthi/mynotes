---
title: 'The Bootstrap Process: Pass One and Pass Two'
---

# The Bootstrap Process: Pass One and Pass Two

Building a self-contained Linux toolchain from scratch presents a circular dependency: GCC requires a C library (`glibc` or `musl`) and startup objects (`crt1.o`) to build its full runtime (`libgcc_s.so` and `libstdc++`), while the C library requires a working C compiler targeting the new system to compile itself. Breaking this cycle cleanly—without leaking host headers, host libraries, or host dynamic linker paths into the target system—requires a **two-pass cross-compilation bootstrap**.

![Two-pass cross-compilation toolchain bootstrap pipeline showing Pass 1 cross-tools, target libc, and Pass 2 native toolchain](../../images/diagram-toolchain-two-pass-bootstrap.svg)

## Why a Synthetic Cross-Triplet Breaks Host Contamination

Even when your build machine (`x86_64`) and target machine (`x86_64`) share the same CPU architecture, configuring the bootstrap toolchain with the identical triplet (`x86_64-pc-linux-gnu`) tricks Autotools and GCC into assuming a native build. A native build skips cross-compilation guards, runs compiled test binaries on the host, and defaults to searching `/usr/include` and `/usr/lib`.

By changing the vendor field to a synthetic name—such as `x86_64-lfs-linux-gnu` or `x86_64-byol-linux-gnu`—`--build` (`x86_64-pc-linux-gnu`) and `--target` (`x86_64-byol-linux-gnu`) differ. Every `configure` script immediately enters cross-compilation mode, honors `--with-sysroot`, and refuses to probe host system directories.

```bash
export TARGET="x86_64-byol-linux-gnu"
export SYSROOT="/opt/byol/rootfs"
export TOOLS="/opt/byol/cross-tools"
export PATH="${TOOLS}/bin:${PATH}"
```

## Pass 1: Building the Cross-Toolchain and Target C Library

Pass 1 runs on the build host (`--build=$MACHTYPE --host=$MACHTYPE`) and outputs target binaries (`--target=$TARGET`) into `$SYSROOT`.

### Step 1: Cross-Binutils (Pass 1)

Binutils has no dependency on the target C library. Building it first provides `${TARGET}-as`, `${TARGET}-ld`, and `${TARGET}-ar` configured to treat `$SYSROOT` as the root of all library searches:

```bash
../binutils-2.43/configure \
  --prefix="${TOOLS}" \
  --with-sysroot="${SYSROOT}" \
  --target="${TARGET}" \
  --disable-nls \
  --enable-gprofng=no \
  --disable-werror \
  --enable-default-hash-style=gnu

make -j"$(nproc)" && make install
```

### Step 2: Linux Kernel UAPI Headers

Before compiling either GCC's target libraries or `glibc`, install the sanitized kernel headers into `$SYSROOT/usr/include`:

```bash
make mrproper
make ARCH=x86_64 headers
find usr/include -type f ! -name '*.h' -delete
cp -rv usr/include "${SYSROOT}/usr/"
```

### Step 3: Cross-GCC Stage 1 (C-Only, Headerless)

Stage 1 GCC disables every feature that requires a target C library: threads, shared libraries, `libatomic`, `libgomp`, and C++. Passing `--with-newlib` and `--without-headers` tells GCC not to expect `<stdio.h>` or `<stdlib.h>` when building a minimal static `libgcc.a`:

```bash
../gcc-14.2.0/configure \
  --target="${TARGET}" \
  --prefix="${TOOLS}" \
  --with-glibc-version=2.40 \
  --with-sysroot="${SYSROOT}" \
  --with-newlib \
  --without-headers \
  --enable-default-pie \
  --enable-default-ssp \
  --disable-nls \
  --disable-shared \
  --disable-multilib \
  --disable-threads \
  --disable-libatomic \
  --disable-libgomp \
  --disable-libquadmath \
  --disable-libssp \
  --disable-libvtv \
  --disable-libstdcxx \
  --enable-languages=c,c++

make -j"$(nproc)" && make install
```

> [!WARNING]
> Because Stage 1 GCC was built without target headers, its internal `include-fixed/limits.h` lacks `MB_LEN_MAX` and other libc limits. After installing GCC Stage 1, generate the complete `limits.h` in GCC's internal include directory using `cat gcc/limitx.h gcc/glimits.h gcc/limity.h > "$(${TARGET}-gcc -print-libgcc-file-name | xargs dirname)/include/limits.h"`—otherwise Pass 2 builds fail with `limits.h: No such file or directory` or `MB_LEN_MAX undeclared`.

### Step 4: Target C Library (`glibc`)

With `${TARGET}-gcc` and kernel headers in place, compile the target C library and install it into `$SYSROOT`. Passing `libc_cv_slibdir=/usr/lib` enforces a modern merged-`/usr` layout (where `/lib` and `/lib64` are symlinks to `/usr/lib`):

```bash
../glibc-2.40/configure \
  --prefix=/usr \
  --host="${TARGET}" \
  --build="$(../glibc-2.40/scripts/config.guess)" \
  --enable-kernel=4.19 \
  --with-headers="${SYSROOT}/usr/include" \
  libc_cv_slibdir=/usr/lib

make -j"$(nproc)"
make DESTDIR="${SYSROOT}" install
```

### Step 5: Target `libstdc++`

Now that `$SYSROOT` contains a complete `glibc` and `crt*.o`, compile `libstdc++` from the GCC source tree using the Pass 1 cross-compiler. This is required before Pass 2 because modern GCC (`gcc-14`) is written in C++ and links against `libstdc++`.

```bash
../gcc-14.2.0/libstdc++-v3/configure \
  --host="${TARGET}" \
  --build="$(../gcc-14.2.0/config.guess)" \
  --prefix=/usr \
  --disable-multilib \
  --disable-nls \
  --disable-libstdcxx-pch \
  --with-gxx-include-dir="/usr/${TARGET}/include/c++/14.2.0"

make -j"$(nproc)"
make DESTDIR="${SYSROOT}" install
```

## Pass 2: Building the Native Target Toolchain

Pass 1 produced a **cross-compiler** (`x86_64-pc-linux-gnu` -> `x86_64-byol-linux-gnu`) residing in `$TOOLS`. That compiler cannot run inside a chroot or on the target machine because it is linked against the *host's* `glibc`. Pass 2 uses the Pass 1 cross-compiler to build **target-native** `binutils` and `gcc` (`--host=$TARGET --target=$TARGET`) installed into `$SYSROOT/usr`.

### Binutils and GCC (Pass 2)

```bash
# Binutils Pass 2: runs on TARGET, targets TARGET
../binutils-2.43/configure \
  --prefix=/usr \
  --build="$(../binutils-2.43/config.guess)" \
  --host="${TARGET}" \
  --disable-nls \
  --enable-shared \
  --enable-gprofng=no \
  --disable-werror \
  --enable-64-bit-bfd \
  --enable-default-hash-style=gnu

make -j"$(nproc)"
make DESTDIR="${SYSROOT}" install
```

GCC Pass 2 enables full C/C++ support, threads (`--enable-threads=posix`), and shared `libgcc_s.so` (`--enable-shared`), because `glibc` and `libstdc++` now exist inside `$SYSROOT`:

```bash
../gcc-14.2.0/configure \
  --build="$(../gcc-14.2.0/config.guess)" \
  --host="${TARGET}" \
  --target="${TARGET}" \
  --prefix=/usr \
  --with-build-sysroot="${SYSROOT}" \
  --enable-default-pie \
  --enable-default-ssp \
  --disable-nls \
  --disable-multilib \
  --disable-libatomic \
  --disable-libgomp \
  --disable-libquadmath \
  --disable-libsanitizer \
  --disable-libssp \
  --disable-libvtv \
  --enable-languages=c,c++

make -j"$(nproc)"
make DESTDIR="${SYSROOT}" install
ln -sv gcc "${SYSROOT}/usr/bin/cc"
```

Note `--with-build-sysroot="${SYSROOT}"`: while the resulting `gcc` binary will look at `/` once booted or `chroot`ed into `$SYSROOT`, during its own compilation on the build host it must look inside `$SYSROOT` to build `libgcc` and `libstdc++`.

## Verifying the Bootstrap and Catching Leaks

Before building any distribution packages, run a sanity check against the Pass 1 cross-toolchain and again inside the `$SYSROOT` chroot with the Pass 2 native compiler:

```bash
echo 'int main(void) { return 0; }' | "${TARGET}-gcc" -x c - -o /tmp/a.out
readelf -l /tmp/a.out | grep 'Requesting program interpreter'
```

Expected output on x86_64:

```text
      [Requesting program interpreter: /lib64/ld-linux-x86-64.so.2]
```

And verify header and library resolution with `-Wl,--verbose`:

```bash
echo 'int main(void) { return 0; }' | "${TARGET}-gcc" -x c - -Wl,--verbose -o /tmp/a.out 2>&1 | \
  grep -E 'succeeded|SEARCH_DIR'
```

### Common Bootstrap Failure Modes

- **Build fails with `cannot find -lgcc_s` during `glibc` build**: `glibc` expects `libgcc_s.so`, which Stage 1 GCC did not build (`--disable-shared`). Either ensure `glibc` is configured without forcing `libgcc_s` early, or symlink `libgcc.a` / pass `libc_cv_forced_unwind=yes` depending on the `glibc` version.
- **`libtool` `.la` files pointing to `$SYSROOT/usr/lib`**: Libtool archive files (`.la`) installed during Pass 1 or Pass 2 embed host build paths. Delete all `*.la` files in `$SYSROOT/usr/lib` (`find "${SYSROOT}/usr/lib" -name '*.la' -delete`) before building user-space packages.
- **Host `/usr/include` leaked into Pass 2**: Check `echo '#include <stdio.h>' | chroot "${SYSROOT}" /usr/bin/gcc -E -H - 2>&1 | head -n 5`. Every resolved path must begin with `/usr/include` inside the chroot, never `/opt/byol` or host paths.
