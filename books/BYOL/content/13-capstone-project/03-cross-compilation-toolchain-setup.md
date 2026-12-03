---
title: Cross-Compilation Toolchain Setup
---

# Cross-Compilation Toolchain Setup

Building an independent `x86_64-byol-linux-musl` operating system from an existing Linux workstation requires breaking a circular dependency: GCC needs target C library headers and startup objects (`crt1.o`, `crti.o`, `crtn.o`) to compile `libgcc` and `libstdc++`, while `musl-libc` needs a working cross-compiler to compile itself. Resolving this cycle cleanly—without ever pulling headers or libraries from the host's `/usr/include` or `/lib`—requires a staged bootstrap anchored to `$SYSROOT`.

```text
Host GCC ──► [1. Linux UAPI Headers] ──► $SYSROOT/usr/include
         ──► [2. Cross-Binutils 2.42] ──► $TOOLS/bin/x86_64-byol-linux-musl-{as,ld}
         ──► [3. GCC 14.1.0 Stage 1]  ──► Freestanding C compiler (no libc)
                                              │
                                              ▼
                                      [4. musl-libc 1.2.5] ──► $SYSROOT/usr/lib/libc.so
                                              │
                                              ▼
         ──► [5. GCC 14.1.0 Stage 2]  ──► Full C/C++ compiler linked to $SYSROOT
```

## Sysroot Isolation Mechanics

Before running any `configure` script, verify that your build shell has sourced `$BYOL_ROOT/env.sh` from [Setting Up the Build Environment](./02-setting-up-build-environment.md):

```bash
source "$BYOL_ROOT/env.sh"
echo "TARGET=$TARGET TOOLS=$TOOLS SYSROOT=$SYSROOT"
```

Passing `--with-sysroot="$SYSROOT"` to both Binutils and GCC instructs the cross-linker (`$TARGET-ld`) and compiler driver (`$TARGET-gcc`) to treat `$SYSROOT` as the logical `/` when resolving system headers (`/usr/include`) and libraries (`/lib`, `/usr/lib`). Without `--with-sysroot`, GCC falls back to host paths or fails to locate `libc.so` during target linking.

> [!IMPORTANT]
> Never set `CFLAGS`, `CXXFLAGS`, `LDFLAGS`, or `PKG_CONFIG_PATH` globally during the toolchain bootstrap. Host optimization flags or host pkg-config paths routinely leak into `libgcc` and `musl` builds.

## Step 1: Linux 6.10.2 UAPI Headers

The C library and Stage 2 compiler require kernel user-space API (UAPI) headers (`linux/types.h`, `asm/unistd.h`, `linux/elf.h`). Installing sanitized headers does not compile the kernel; it strips internal kernel-only macros and copies the public ABI into `$SYSROOT/usr/include`.

```bash
cd "$BYOL_ROOT/build"
tar -xf "$BYOL_ROOT/sources/linux-6.10.2.tar.xz"
cd linux-6.10.2

make mrproper
make ARCH="$ARCH" headers
find usr/include -type f ! -name '*.h' -delete
mkdir -p "$SYSROOT/usr"
cp -rv usr/include "$SYSROOT/usr/"
```

Using `make headers` followed by `find ... -delete` and `cp -rv` avoids requiring `rsync` on minimal build hosts while producing an identical sanitized header tree in `$SYSROOT/usr/include`.

## Step 2: Cross-Binutils (2.42)

Binutils provides the target assembler (`$TARGET-as`), linker (`$TARGET-ld`), archiver (`$TARGET-ar`), and ELF inspection tools (`$TARGET-readelf`, `$TARGET-strip`). Always build Binutils and GCC in dedicated out-of-tree build directories so failed attempts can be wiped without touching the extracted source tree.

```bash
cd "$BYOL_ROOT/build"
tar -xf "$BYOL_ROOT/sources/binutils-2.42.tar.xz"
mkdir -p binutils-build && cd binutils-build

../binutils-2.42/configure \
  --prefix="$TOOLS" \
  --target="$TARGET" \
  --with-sysroot="$SYSROOT" \
  --disable-nls \
  --disable-werror \
  --enable-default-hash-style=gnu

make
make install
```

Key flags:
- `--disable-nls`: Skips localized message catalogs, accelerating builds and removing host `gettext` dependencies.
- `--disable-werror`: Prevents newer host GCC versions from aborting the build on benign compiler warnings.
- `--enable-default-hash-style=gnu`: Generates `.gnu.hash` sections by default, which `musl-libc` 1.2.5 supports for faster dynamic symbol lookup.

Verify `$TOOLS/bin/$TARGET-ld` exists and is on `PATH` before proceeding.

## Step 3: Stage 1 GCC (14.1.0, Freestanding C)

Stage 1 GCC builds only the C compiler (`cc1`) and a minimal static `libgcc` without requiring any target C library headers or `libc.so`. Extract GMP, MPFR, and MPC directly inside the GCC source directory so GCC builds them statically in-tree, eliminating runtime dependencies on host shared libraries.

```bash
cd "$BYOL_ROOT/build"
tar -xf "$BYOL_ROOT/sources/gcc-14.1.0.tar.xz"
cd gcc-14.1.0

tar -xf "$BYOL_ROOT/sources/gmp-6.3.0.tar.xz" && mv gmp-6.3.0 gmp
tar -xf "$BYOL_ROOT/sources/mpfr-4.2.1.tar.xz" && mv mpfr-4.2.1 mpfr
tar -xf "$BYOL_ROOT/sources/mpc-1.3.1.tar.gz" && mv mpc-1.3.1 mpc

# Enforce /lib instead of /lib64 on x86_64 to match musl's standard layout
sed -e '/m64=/s/lib64/lib/' -i.orig gcc/config/i386/t-linux64

mkdir -p "$BYOL_ROOT/build/gcc-stage1" && cd "$BYOL_ROOT/build/gcc-stage1"

../gcc-14.1.0/configure \
  --prefix="$TOOLS" \
  --target="$TARGET" \
  --with-sysroot="$SYSROOT" \
  --with-newlib \
  --without-headers \
  --enable-languages=c \
  --disable-nls \
  --disable-shared \
  --disable-multilib \
  --disable-threads \
  --disable-libatomic \
  --disable-libgomp \
  --disable-libquadmath \
  --disable-libssp \
  --disable-libvtv \
  --disable-libstdcxx

make all-gcc all-target-libgcc
make install-gcc install-target-libgcc
```

The `sed` patch on `gcc/config/i386/t-linux64` is essential: `musl-libc` expects `/lib/ld-musl-x86_64.so.1` and `/usr/lib`, whereas upstream GCC defaults to `/lib64` on `x86_64` unless adjusted.

## Step 4: Cross-Compiling musl-libc (1.2.5)

With `$TARGET-gcc` available, compile `musl-libc` and install its headers, `libc.so`, `libc.a`, startup objects (`crt1.o`, `crti.o`, `crtn.o`), and dynamic linker symlink into `$SYSROOT`.

```bash
cd "$BYOL_ROOT/build"
tar -xf "$BYOL_ROOT/sources/musl-1.2.5.tar.gz"
cd musl-1.2.5

CROSS_COMPILE="$TARGET-" \
./configure \
  --prefix=/usr \
  --target="$TARGET" \
  --syslibdir=/lib

make
make DESTDIR="$SYSROOT" install
```

Inspect the dynamic linker symlink created in `$SYSROOT/lib`:

```bash
ls -la "$SYSROOT/lib/ld-musl-x86_64.so.1"
```

`musl`'s `install-libs` target creates `/lib/ld-musl-x86_64.so.1 -> /usr/lib/libc.so`. Because `$SYSROOT` will become `/` at runtime, that absolute symlink target resolves inside the booted system. However, if you use host tools that inspect `$SYSROOT` directly, verify `$SYSROOT/usr/lib/libc.so` is present and readable.

> [!TIP]
> Create a `$SYSROOT/usr/bin/ldd` symlink pointing to `/lib/ld-musl-x86_64.so.1` later when populating userland; on `musl`, the dynamic linker itself acts as `ldd` when invoked directly.

## Step 5: Stage 2 GCC (14.1.0, Full C and C++)

Now that `$SYSROOT/usr/include` and `$SYSROOT/usr/lib/libc.so` exist, rebuild GCC in a fresh directory (`gcc-stage2`) with shared libraries, POSIX threads, and C++ (`libstdc++`) enabled.

```bash
mkdir -p "$BYOL_ROOT/build/gcc-stage2" && cd "$BYOL_ROOT/build/gcc-stage2"

../gcc-14.1.0/configure \
  --prefix="$TOOLS" \
  --target="$TARGET" \
  --with-sysroot="$SYSROOT" \
  --enable-languages=c,c++ \
  --disable-nls \
  --disable-multilib \
  --disable-libsanitizer \
  --disable-libvtv \
  --enable-default-pie

make
make install
```

`--disable-libsanitizer` is required because GCC's Address/Thread Sanitizer runtime (`libsanitizer`) relies on `glibc`-specific internal structures and fails to compile against `musl-libc` 1.2.5.

## Step 6: Verification and Zero-Host-Leakage Smoke Test

Compile a minimal dynamically linked C program and inspect its ELF headers to confirm the toolchain targets `$SYSROOT` and `musl-libc` exclusively:

```bash
cat <<'EOF' > "$BYOL_ROOT/build/hello.c"
#include <stdio.h>
int main(void) {
    printf("Hello from %s!\n", "BYOL Linux 1.0");
    return 0;
}
EOF

"$TARGET-gcc" -Wall -O2 "$BYOL_ROOT/build/hello.c" -o "$BYOL_ROOT/build/hello"
"$TARGET-readelf" -l "$BYOL_ROOT/build/hello" | grep -E 'interpreter|Requesting'
"$TARGET-readelf" -d "$BYOL_ROOT/build/hello" | grep NEEDED
"$TARGET-gcc" -print-sysroot
```

Expected output:

```text
      [Requesting program interpreter: /lib/ld-musl-x86_64.so.1]
 0x0000000000000001 (NEEDED)             Shared library: [libc.so]
/home/user/byol-workspace/sysroot
```

If `readelf -l` prints `/lib64/ld-linux-x86-64.so.2`, host contamination occurred or the `t-linux64` `sed` adjustment was missed.

## Failure-Mode Analysis

| Symptom | Root Cause | Remediation |
| :--- | :--- | :--- |
| `fatal error: stdio.h: No such file or directory` during Stage 2 GCC | `musl-libc` headers were not installed into `$SYSROOT/usr/include` or `--with-sysroot` was omitted | Re-run Step 4 with `DESTDIR="$SYSROOT"` and verify `$SYSROOT/usr/include/stdio.h` exists |
| `libsanitizer` fails with missing `crypt.h` or `rpc/` headers | `--disable-libsanitizer` omitted in Stage 2 GCC | Clean `gcc-stage2`, reconfigure with `--disable-libsanitizer`, and rebuild |
| `readelf -l` shows `/lib64/ld-linux-x86-64.so.2` | `gcc/config/i386/t-linux64` still points to `lib64`, or host `gcc` was invoked instead of `$TARGET-gcc` | Verify `which "$TARGET-gcc"` resolves inside `$TOOLS/bin` and re-apply the `sed` patch |
| `cannot find crt1.o: No such file or directory` | `$SYSROOT/usr/lib/crt1.o` missing or `--with-sysroot` mismatch | Confirm `$TARGET-gcc -print-sysroot` matches `$SYSROOT` and `musl` installed into `$SYSROOT/usr/lib` |

With the cross-compiler verified and isolated, proceed to [Kernel and Initramfs Construction](./04-kernel-and-initramfs-construction.md).
