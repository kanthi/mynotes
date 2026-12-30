---
title: Reproducible Builds and Determinism
---

# Reproducible Builds and Determinism

A package build is **reproducible** when two independent builders—starting from the exact same source tarball, build recipe, and pinned dependency versions—produce bit-for-bit identical `.deb`, `.rpm`, `.pkg.tar.zst`, or `.apk` artifacts with matching SHA-256 digests. Without reproducibility, users cannot verify that a binary package distributed by a mirror was actually compiled from its published source code rather than backdoored on a compromised build node.

![Declared build inputs such as source tarballs, compiler versions, and build flags versus undeclared ambient inputs like wall-clock time, build paths, locale, and filesystem ordering.](../../images/diagram-concept-reproducible-build-inputs.svg)

Most build non-determinism is accidental rather than malicious. Compilers, archivers, and documentation generators routinely read undeclared **ambient inputs**—the current wall-clock time, the working directory path, the host's `LC_ALL` locale, `readdir()` inode order, or CPU core count—and bake them directly into ELF debug sections, compressed headers, or generated man pages.

## Eliminating Ambient Timestamps

### `SOURCE_DATE_EPOCH`

The Reproducible Builds project standardized `SOURCE_DATE_EPOCH`: an integer Unix timestamp (for example, the Git commit timestamp of the upstream tag or the distribution changelog entry) exported into the build environment.

```bash
export SOURCE_DATE_EPOCH="$(git -C "$src" log -1 --pretty=%ct)"
```

Modern 2025–2026 toolchains honor `SOURCE_DATE_EPOCH` automatically:

- **GCC and Clang**: Replace `__DATE__`, `__TIME__`, and `__TIMESTAMP__` preprocessor macros with the UTC date/time derived from `SOURCE_DATE_EPOCH` instead of `gettimeofday()`.
- **GNU `tar` and `gzip`**: When archiving or compressing, `gzip -n` omits the original filename and timestamp from the gzip header, while `tar --mtime="@${SOURCE_DATE_EPOCH}"` clamps all member mtimes.
- **Python bytecode (`.pyc`)**: Python 3.7+ supports `--invalidation-mode=checked-hash` or honors `SOURCE_DATE_EPOCH` when writing `.pyc` headers so compiled bytecode inside `/usr/lib/python3.*/site-packages` matches across rebuilds.
- **Documentation generators**: `sphinx`, `doxygen`, `pod2man`, and `help2man` read `SOURCE_DATE_EPOCH` to stamp man-page headers and HTML footers deterministically.

> [!NOTE]
> `SOURCE_DATE_EPOCH` must be set to a fixed value per source version—never `$(date +%s)` inside the build script, which defeats reproducibility on every rebuild.

### Deterministic Archives (`ar` and `tar`)

Static libraries (`.a`) are `ar` archives containing member timestamps, UIDs, and GIDs. Pass deterministic mode (`D`) or build binutils with `--enable-deterministic-archives`:

```bash
export ARFLAGS="crD"
ranlib -D libexample.a
```

When creating the final package tarball or `pkgroot` archive, clamp metadata and sort entries explicitly because `readdir()` order varies across `ext4`, `xfs`, and `tmpfs`:

```bash
tar --sort=name \
    --mtime="@${SOURCE_DATE_EPOCH}" \
    --owner=0 --group=0 --numeric-owner \
    --pax-option=exthdr.name=%d/PaxHeaders/%f,delete=atime,delete=ctime \
    -cf - -C "$pkgroot" . | zstd -19 -T0 -o "${pkg_name}.tar.zst"
```

## Scrubbing Build Paths and Host Identity

Every build container or temporary directory uses a unique path such as `/var/tmp/build-94821/src`. Compilers embed this path in DWARF debug info (`DW_AT_comp_dir`), `__FILE__` assertions, Rust panic messages, and Go stack traces.

### C and C++ Prefix Mapping

Pass `-ffile-prefix-map` (supported by GCC 8+ and Clang 10+) in `CFLAGS` and `CXXFLAGS`:

```bash
export CFLAGS="${CFLAGS} -ffile-prefix-map=${PWD}=/usr/src/debug/${pkg_name}-${pkg_ver}"
export CXXFLAGS="${CXXFLAGS} -ffile-prefix-map=${PWD}=/usr/src/debug/${pkg_name}-${pkg_ver}"
```

`-ffile-prefix-map` implies both `-fdebug-prefix-map` (rewriting DWARF paths) and `-fmacro-prefix-map` (rewriting `__FILE__` and `__BASE_FILE__`). Always prefer `-ffile-prefix-map` over `-fdebug-prefix-map` alone, because `assert()` macros and kernel `BUG()` messages expand `__FILE__` directly into `.rodata`.

### Rust and Go Path Remapping

- **Rust**: Pass `--remap-path-prefix` via `RUSTFLAGS` so crate source paths and `$CARGO_HOME` registry paths do not leak into `.rodata` or DWARF:
  ```bash
  export RUSTFLAGS="--remap-path-prefix=${PWD}=/usr/src/debug/${pkg_name} --remap-path-prefix=${CARGO_HOME:-/root/.cargo}=/usr/src/cargo"
  ```
- **Go**: Always pass `-trimpath` to `go build`, which strips the local `$GOPATH` and module cache prefix from stack traces and debug symbols, and set `CGO_CFLAGS="-ffile-prefix-map=${PWD}=."` if Cgo is enabled.

### Locale, Timezone, and Umask

Sorting (`LC_COLLATE`), character classification, and date formatting change output when a developer builds under `en_US.UTF-8` while CI builds under `C`. Pin all three at the top of the build wrapper:

```bash
export TZ=UTC0
export LC_ALL=C.UTF-8
export LANG=C.UTF-8
umask 0022
```

Notice `LC_ALL=C.UTF-8` rather than `LC_ALL=C`: Python 3 and modern Rust/Go tools expect UTF-8 filesystem encoding, whereas `C.UTF-8` preserves byte-wise deterministic `strcmp()` collation order while still handling UTF-8 filenames cleanly.

## Compiler and Linker Non-Determinism

Even with identical paths and timestamps, compilers and linkers can introduce subtle variance:

1. **Random symbol seeds in C++ / LTO**: GCC uses temporary symbol suffixes for anonymous namespaces and LTO partitions. Pass `-frandom-seed=0` (or a hash of the source filename) when compiling with LTO, and avoid `-flto=auto` if your linker version emits non-deterministic partition ordering; pin `-flto=4` or use `mold`/`lld` with deterministic output flags.
2. **Parallel race conditions in `make install`**: Two Makefile rules writing to the same index file (such as `info/dir` or a shared cache) race under `make -jN`. Run `make -j1 install` if an upstream `install` target exhibits intermittent file corruption or ordering differences.
3. **Host CPU auto-detection (`-march=native`)**: Build scripts that probe `/proc/cpuinfo` or pass `-march=native` produce different instruction sets on AMD Zen 4 vs Intel Xeon builders. Explicitly pin `-march=x86-64-v2` (or `-march=x86-64-v3`) in distribution-wide `CFLAGS` and grep build logs for `-march=native` as a QA failure.

## Verifying Reproducibility with `diffoscope`

Never assume a build is reproducible without running a **variance test** (a "twice-build" check). Build the package once in `/tmp/build-a` with `TZ=UTC0`, then rebuild it in `/tmp/build-b` with a different path, different `TZ`, different `LC_ALL` (on the outer host before the wrapper normalizes it), and a synthetic future clock (`faketime`):

```bash
sha256sum out-a/zlib-1.3.1.tar.zst out-b/zlib-1.3.1.tar.zst
```

When the hashes differ, `diffoscope` recursively unpacks archives, disassembles ELF sections with `objdump`/`readelf`, and pinpoints the exact differing bytes:

```bash
diffoscope --html diff-report.html out-a/zlib-1.3.1.tar.zst out-b/zlib-1.3.1.tar.zst
```

| `diffoscope` Symptom | Root Cause | Fix |
| :--- | :--- | :--- |
| Differing `DW_AT_comp_dir` in `.debug_info` | Build path leaked into DWARF | Add `-ffile-prefix-map=${PWD}=...` |
| Differing `.rodata` string `/tmp/build-...` | `__FILE__` macro or `PKG_CONFIG` path | Use `-ffile-prefix-map` and check generated headers |
| Differing gzip header bytes 4–7 | Missing `gzip -n` | Set `GZIP=-n` or patch `Makefile` |
| Differing file order in `.tar.zst` | Unsorted `readdir()` | Add `tar --sort=name` |
| Differing `.pyc` header bytes 8–12 | Python timestamp mismatch | Export `SOURCE_DATE_EPOCH` before `python3 -m compileall` |

## Isolate an archive difference without a full rebuild

Try this in a disposable directory with GNU tar or bsdtar. It produces two archives of the same bytes from two directories. Only the modification times of the input files differ. The member name stays `config` because each command changes directory before collecting it.

```bash
set -eu
work=$(mktemp -d)
cd "$work"
mkdir first second
for dir in first second; do
    printf '%s\n' 'mode=release' > "$dir/config"
done
touch -t 202401010000 first/config
touch -t 202402010000 second/config
cmp first/config second/config

for dir in first second; do
    tar --format=ustar -cf "$dir.tar" -C "$dir" config
    touch -t 202401010000 "$dir/config"
    tar --format=ustar -cf "$dir.fixed.tar" -C "$dir" config
done
if cmp -s first.tar second.tar; then
    printf '%s\n' 'Unexpected match. Inspect the input timestamps.'
    exit 1
fi
cmp first.fixed.tar second.fixed.tar
printf 'Compared archives in %s\n' "$work"
```

The payload comparison succeeds immediately. The first archive pair differs because tar stores a modification time alongside the data. The normalized pair should match. To challenge that explanation, make one input executable and recreate only its normalized archive. The mode is part of the header too. A timestamp policy cannot resolve a permissions difference.

Use the same reasoning for a distribution build. First identify whether the mismatch is in the archive metadata or an extracted member. Then change one build input and repeat the comparison. Keep the test archives until you have explained the difference.
