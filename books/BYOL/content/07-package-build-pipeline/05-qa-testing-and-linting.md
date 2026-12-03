---
title: 'Quality Assurance: Testing and Linting'
---

# Quality Assurance: Testing and Linting

A package that compiles cleanly with exit code `0` can still brick a user's system: it might install files into `/usr/local`, embed a `RUNPATH` pointing at the CI runner's `/tmp` directory, omit PIE/RELRO hardening, break the ABI of `libssl.so.3` without bumping its `SONAME`, or ship `x86_64` binaries in an `aarch64` archive. Production distribution pipelines enforce two complementary QA gates between `install` and archive creation: **upstream test execution** (verifying runtime behavior) and **post-install static linting** (verifying packaging invariants).

## Running Upstream Test Suites in Isolated Sandboxes

Every build recipe should execute upstream tests (`make check`, `ctest --output-on-failure --parallel "$(nproc)"`, or `meson test -C build --print-errorlogs`) before `install` stages files into `DESTDIR`.

### Sandbox Constraints and Test Failures

Hermetic distribution builders run without internet access, without `CAP_SYS_ADMIN`, and often without `/dev/shm` or a running D-Bus daemon. Upstream suites frequently fail in these environments for environmental rather than code reasons:

- **Networked tests**: Suites that query `1.1.1.1` or `github.com` fail in `--network=none` containers. Disable only the specific networked test via upstream flags (for example, `ctest --exclude-regex 'test_http_live'`) rather than skipping the entire suite.
- **Root-only / namespace tests**: Tests calling `mount()`, `unshare(CLONE_NEWUSER)`, or `setrlimit()` fail inside unprivileged containers. Run them in an integration VM tier (QEMU/KVM) rather than disabling all unit tests.
- **Cross-compilation**: Do not skip `check` silently; execute tests when building natively and skip only when `build != host` (or run under `qemu-user` in a dedicated QA stage).

> [!CAUTION]
> Never ignore test failures globally with `make check || true`. If a test is genuinely broken on your target architecture or libc (such as a `glibc`-specific locale test on `musl`), patch or exclude that single test case with a documented comment referencing the upstream issue.

## ELF Binary and Shared Library Auditing

Before stripping debug symbols and packing `DESTDIR`, inspect every ELF object in the staged tree.

### Security Hardening Verification

Modern distributions enforce baseline exploit mitigations across all compiled binaries (`-fPIE -pie`, `-Wl,-z,relro,-z,now`, `-fstack-protector-strong`, `-D_FORTIFY_SOURCE=3`, non-executable stack). Verify compiled ELF files with `readelf` or `hardening-check` (from `devscripts`):

```bash
# Check RELRO, BIND_NOW, PIE, and NX across staged executables
find "$pkgroot/usr/bin" -type f -executable | while read -r bin; do
  file -b "$bin" | grep -q "ELF" || continue
  dyn=$(readelf -d "$bin" 2>/dev/null || true)
  hdr=$(readelf -h "$bin" 2>/dev/null || true)

  echo "$hdr" | grep -q "Type:.*DYN" || echo "WARN: Not PIE: $bin"
  readelf -l "$bin" | grep -q "GNU_RELRO" || echo "WARN: Missing RELRO: $bin"
  echo "$dyn" | grep -q "BIND_NOW\|FLAGS.*NOW" || echo "WARN: Missing Full RELRO (BIND_NOW): $bin"
done
```

### RPATH, Textrels, and Architecture Checks

Three ELF defects must always fail a package build:

1. **Build-directory `RPATH`/`RUNPATH`**: Any `RPATH` or `RUNPATH` referencing `/tmp`, `/var/tmp`, `/home`, or `$PWD` exposes the binary to local privilege escalation or missing-library crashes. Inspect with `readelf -d "$bin" | grep -E 'RPATH|RUNPATH'` and strip or fix the build flags.
2. **`TEXTREL` (Text Relocations)**: Executable code sections containing relocations violate W^X memory policies (`SELinux` `execmod` denials, `PaX`). Check with `readelf -d "$bin" | grep -q TEXTREL`. Common cause: compiling static assembly or C objects without `-fPIC` before linking into a shared library.
3. **Wrong `e_machine`**: Verify `readelf -h "$bin" | grep Machine:` matches the package's declared architecture—especially critical when cross-compiling or unpacking vendor binary blobs.

### Split Debuginfo and Build-IDs

Never ship unstripped 50 MB binaries in main runtime packages, and never discard debug symbols entirely. Extract debug sections into a companion `-dbg` / `-debuginfo` package linked by ELF **Build-ID** (`-Wl,--build-id=sha1`):

```bash
# Extract debug symbols while preserving .gnu_debuglink and Build-ID
build_id=$(readelf -n "$bin" | awk '/Build ID:/ {print $3}')
dbg_dir="$dbgroot/usr/lib/debug/.build-id/${build_id:0:2}"
mkdir -p "$dbg_dir"
objcopy --only-keep-debug "$bin" "${dbg_dir}/${build_id:2}.debug"
strip --strip-unneeded "$bin"
objcopy --add-gnu-debuglink="${dbg_dir}/${build_id:2}.debug" "$bin"
```

When `gdb` or `systemd-coredump` inspects a crash, it looks up `/usr/lib/debug/.build-id/<xx>/<yyyy>.debug` or fetches the exact file from a `debuginfod` server using the Build-ID hash.

## ABI Compatibility Checking with `libabigail`

Upgrading a shared library from `1.4.0` to `1.4.2` without changing its `SONAME` (`libfoo.so.1`) promises binary compatibility to every already-compiled package in the repository. Accidental ABI breaks—such as removing a public symbol, reordering struct fields, or changing an `enum` underlying size—cause silent memory corruption or `undefined symbol` crashes at runtime.

Run `abidiff` (from `libabigail`) in CI against the previous released package's `.so`:

```bash
abidiff \
  --headers-dir1 old_pkg/usr/include \
  --headers-dir2 new_pkg/usr/include \
  old_pkg/usr/lib/libfoo.so.1.4.0 \
  new_pkg/usr/lib/libfoo.so.1.4.2
```

`abidiff` encodes its result in a bitmask exit code: `0` means no ABI change; bit `2` (`4`) indicates incompatible ABI changes (removed symbols, altered struct layouts). Failing the pipeline on bit `2` forces the maintainer to either revert the break or bump the `SONAME` and rebuild reverse dependencies.

## Filesystem Hierarchy and Metadata Linting

Distribution linters (`lintian` for Debian, `rpmlint` for Fedora/RPM, `namcap` for Arch, `apkbuild-lint` for Alpine) codify hundreds of FHS and policy checks. Even in a custom distribution, a lightweight post-stage script catches the most damaging packaging bugs:

```bash
#!/usr/bin/env bash
set -euo pipefail

pkgroot="$1"
fail=0

# 1. Forbidden FHS paths
for bad in usr/local tmp var/tmp var/run lib64; do
  if [ -e "${pkgroot}/${bad}" ]; then
    printf 'ERROR: Forbidden path in package: /%s\n' "$bad" >&2
    fail=1
  fi
done

# 2. Stranded libtool archives and Perl/Texinfo global indexes
while IFS= read -r -d '' f; do
  printf 'ERROR: Disallowed build artifact: %s\n' "$f" >&2
  fail=1
done < <(find "$pkgroot" \( -name '*.la' -o -name 'perllocal.pod' -o -name '.packlist' -o -path '*/info/dir' \) -print0)

# 3. World-writable files or unexpected setuid/setgid binaries
while IFS= read -r -d '' f; do
  printf 'WARN: World-writable or special-mode file: %s\n' "$f" >&2
done < <(find "$pkgroot" \( -perm -0002 -o -perm /6000 \) ! -type l -print0)

# 4. Broken symlinks inside staged root
while IFS= read -r -d '' link; do
  target=$(readlink "$link")
  # Absolute symlinks are valid if they resolve inside pkgroot; relative symlinks must resolve from dirname
  if [[ "$target" == /* ]]; then
    [ -e "${pkgroot}${target}" ] || printf 'WARN: Dangling absolute symlink %s -> %s\n' "$link" "$target" >&2
  else
    [ -e "$(dirname "$link")/$target" ] || printf 'WARN: Dangling relative symlink %s -> %s\n' "$link" "$target" >&2
  fi
done < <(find "$pkgroot" -type l -print0)

exit "$fail"
```

| Check | Severity | Rationale |
| :--- | :--- | :--- |
| `/usr/local` or `/tmp` in `pkgroot` | Error | Reserved for local sysadmin installs and runtime scratch; never owned by packages. |
| `*.la` or `info/dir` files | Error | Causes file collisions between packages or stale transitive link dependencies. |
| `RPATH` pointing to `$PWD` | Error | Fails in production and creates security vulnerabilities if `/tmp` is writable. |
| World-writable (`o+w`) files | Error | Any local user can overwrite packaged binaries or configs. |
| Setuid/setgid (`4000`/`2000`) | Allowlist | Must be explicitly approved in recipe metadata (e.g., `sudo`, `passwd`). |
| Broken symlinks | Warning/Error | Often indicates a `DESTDIR` prefix leaked into `ln -s` during `install`. |
