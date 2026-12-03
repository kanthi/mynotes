---
title: How Nix Normalizes Metadata for Reproducibility
---

# How Nix Normalizes Metadata for Reproducibility

Two builds of the same derivation on different machines, at different times, under different `umask` settings and build-user UIDs must produce identical bytes in `/nix/store` and identical cryptographic NAR hashes. Standard POSIX filesystems record volatile metadata—modification timestamps (`mtime`), ownership (`uid`/`gid`), inode numbers, extended attributes, and arbitrary permission bits—that would break content-addressed caching and binary cache verification if left unnormalized.

![Nix store metadata normalization stripping timestamps, permissions, and ownership before NAR hashing](../../images/diagram-nixos-derivation-normalization.svg)

## Why POSIX metadata breaks bit-for-bit reproducibility

During a build, tools like `make`, `install`, `tar`, and compilers write files with metadata reflecting the local execution environment:

- **Timestamps (`mtime`, `ctime`)**: Every file created during `buildPhase` or `installPhase` carries the wall-clock time of the build. Even `cp -a` or `tar` extraction preserves or sets timestamps differently depending on filesystem precision.
- **Ownership (`uid`/`gid`)**: Multi-user Nix runs builds under ephemeral `nixbld*` accounts (`nixbld1`, `nixbld2`, or dynamic UIDs via `auto-allocate-uids`), whereas single-user installs run under the invoking user's UID.
- **Directory entry ordering**: `readdir()` returns directory entries in filesystem-specific hash or B-tree order (`ext4` vs `btrfs` vs `tmpfs`), so naively archiving a directory produces different byte streams on different filesystems.
- **Permission bits and xattrs**: `umask` variations (`0022` vs `0002`), setuid/setgid bits, POSIX ACLs, and SELinux labels (`security.selinux`) would all leak host state into the store path.

## Store-path canonicalization by `nix-daemon`

Immediately after a builder exits successfully—and before registering the output path in Nix's SQLite database—`nix-daemon` canonicalizes the entire output tree on disk:

1. **Ownership**: Every entry is chowned to `root:root` (`0:0`) in multi-user mode (or the store owner in single-user mode).
2. **Permissions**: Nix discards fine-grained POSIX mode bits and collapses them to two canonical states:
   - Regular files with any execute bit set (`0111`) become `0555` (`r-xr-xr-x`).
   - All other regular files become `0444` (`r--r--r--`).
   - Directories become `0555` (`r-xr-xr-x`).
   - Setuid, setgid, and sticky bits are stripped; store paths cannot grant privilege escalation.
3. **Timestamps**: `mtime` and `atime` on all entries are reset to `1970-01-01 00:00:01 UTC` (Unix epoch `+ 1` second).
4. **Extended attributes and ACLs**: Stripped so host security labels never enter the store hash.
5. **Deduplication**: When `auto-optimise-store = true` is enabled, identical files across store paths are hardlinked to `/nix/store/.links/<sha256>`.

> [!NOTE]
> Store canonicalization happens *after* `installPhase` and `fixupPhase` complete, so your derivation's `installPhase` can write temporary files normally without manually running `chmod 0444` or `touch -d @1`.

## The NAR (Nix Archive) canonical format

When Nix computes the cryptographic hash of a store path (for `narHash` in binary caches, fixed-output derivations, or content-addressed derivations), it serializes the directory tree into the **NAR** format rather than `tar` or `zip`.

NAR eliminates every remaining source of filesystem nondeterminism:

- **Lexicographical sorting**: Directory entries are sorted strictly by byte order of their filenames (`strcmp`), making `readdir()` order irrelevant.
- **Minimal metadata model**: Each node records only its type (`regular`, `directory`, or `symlink`), an optional `executable` flag (empty string marker) for regular files, and its raw byte contents or symlink target.
- **No timestamps, no UIDs, no GIDs, no hardlinks**: Hardlinks inside an output are serialized as independent regular files, ensuring the NAR stream depends solely on the logical tree structure.

Inspect a NAR directly from the CLI to observe its canonical structure:

```bash
nix nar ls /nix/store/...-hello-2.12.1 /bin
nix nar dump-path /nix/store/...-hello-2.12.1 | sha256sum
```

## Build-time normalization in `stdenv`

Filesystem canonicalization alone cannot fix nondeterminism that compilers or packagers embed *inside* file contents. `stdenv` applies several build-time normalizations automatically:

- **`SOURCE_DATE_EPOCH=315532800`**: `stdenv` exports `SOURCE_DATE_EPOCH` set to `1980-01-01 00:00:00 UTC` (`315532800`) rather than `0` (`1970-01-01`) because the ZIP archive format (used by `.whl`, `.jar`, and `.zip`) cannot represent timestamps before 1980. Compilers, `gzip -n`, Sphinx, and Python `wheel` tools honor `SOURCE_DATE_EPOCH` when embedding build timestamps.
- **`fixupPhase`**: Strips debug symbols (`strip`), rewrites interpreter shebangs to `/nix/store/...` (`patchShebangs`), and shrinks `RPATH` entries (`patchelf --shrink-rpath`) so temporary `/tmp/nix-build-*` paths are never embedded in ELF binaries.
- **Deterministic archive flags**: Toolchain wrappers pass `-D` (deterministic mode, zeroing timestamps and UIDs) to `ar` and `ranlib` when building static `.a` libraries.

> [!WARNING]
> C/C++ macros such as `__DATE__` and `__TIME__`, build-host CPU detection (`-march=native`), and unordered map iteration in code generators bypass `SOURCE_DATE_EPOCH` and still produce non-reproducible binaries unless patched or configured with `-ffile-prefix-map` / `-frandom-seed`.

## Verifying reproducibility in practice

Test whether a derivation builds bit-for-bit identically by forcing a local rebuild and comparing the resulting NAR against the existing store path:

```bash
nix build .#packages.x86_64-linux.hello --rebuild --check
```

If the rebuild produces a different hash, Nix preserves the mismatched output and reports the differing store path. Use `diffoscope` to pinpoint the exact byte offset, ELF section, or timestamp inside an archive that diverged:

```bash
nix run nixpkgs#diffoscope -- /nix/store/<original>-hello /nix/store/<rebuilt>-hello
```
