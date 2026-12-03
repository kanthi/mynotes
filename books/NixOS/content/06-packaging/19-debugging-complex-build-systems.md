---
title: Debugging Complex Build Systems in Nix
---

# Debugging Complex Build Systems in Nix

Complex C, C++, and polyglot build systems (CMake, Meson, Autotools, Bazel) frequently fail inside Nix even when they build cleanly on a traditional Linux distribution. The failures almost always stem from the same root cause: upstream build scripts assume a mutable FHS filesystem (`/usr/include`, `/bin/bash`, `/tmp`), live network access, or implicit host-toolchain behavior, all of which Nix's hermetic sandbox removes.

## What the Nix Sandbox Changes

Inside a standard Linux `mkDerivation` sandbox:

- **No network access**: Only fixed-output derivations (FODs) with a declared `hash` can reach the network ([Fetchers and FODs](02-fetchers-fod.md)).
- **No FHS paths**: `/usr/include`, `/usr/lib`, `/usr/local`, and `/bin/bash` do not exist; only `/bin/sh` and `/nix/store/...` paths declared in `nativeBuildInputs` and `buildInputs` are visible.
- **Read-only `$src` and deterministic clock**: Unpacked sources in `$TMPDIR` are writable, but `SOURCE_DATE_EPOCH` is pinned (`315532800`, 1980-01-01) so builds do not embed wall-clock timestamps.
- **Compiler wrappers (`cc-wrapper` / `bintools-wrapper`)**: `gcc` and `clang` are shell wrappers that inject `-isystem` include paths, `-L` library paths, hardening flags (`-fstack-protector-strong`, `_FORTIFY_SOURCE`), and `-rpath` entries automatically.

When a build fails, inspect the exact sandbox environment using `--keep-failed` and `breakpointHook` ([Debugging Builds](07-debug-builds.md)), or reproduce phases interactively in `nix develop`:

```bash
# Re-run phases interactively in a clean build directory
nix develop .#my-pkg
mkdir -p /tmp/dbg && cd /tmp/dbg
unpackPhase
cd "$sourceRoot"
configurePhase
buildPhase
```

> [!TIP]
> Add `NIX_DEBUG=1` (or higher, up to `NIX_DEBUG=6`) in `nix develop` or a temporary `overrideAttrs` to make `cc-wrapper` and `bintools-wrapper` print every compiler and linker flag they inject to stderr.

## CMake and Meson Pitfalls

### Setup Hook Hijacking (`dontUseCmakeConfigure` / `dontUseMesonConfigure`)

Adding `cmake` or `meson` to `nativeBuildInputs` activates their Nixpkgs setup hooks, which **replace** `configurePhase` with `cmakeConfigurePhase` or `mesonConfigurePhase`. If an outer build system (such as a Python `setup.py`, Rust `build.rs`, or top-level `Makefile`) invokes `cmake` internally, the setup hook hijacks `configurePhase`, runs CMake directly, and skips the outer build completely.

Disable the automatic configure phase while keeping `cmake` or `meson` on `PATH`:

```nix
nativeBuildInputs = [ cmake ninja pkg-config ];
dontUseCmakeConfigure = true;
# Or for Meson:
# dontUseMesonConfigure = true;
```

### `GNUInstallDirs` and Multiple Outputs

CMake's `GNUInstallDirs` sometimes computes absolute install paths (`CMAKE_INSTALL_FULL_LIBDIR`) incorrectly when `out`, `lib`, and `dev` are split into separate outputs ([Multiple Outputs](06-multiple-outputs.md)), producing broken `.pc` files with `/nix/store/...-out//nix/store/...-dev/include`. Nixpkgs' `cmake` hook passes `-DCMAKE_INSTALL_INCLUDEDIR=${placeholder "dev"}/include` and related flags automatically, but custom `CMakeLists.txt` files that hardcode `DESTINATION lib` or concatenate `${CMAKE_INSTALL_PREFIX}/${CMAKE_INSTALL_LIBDIR}` break it. Patch `CMakeLists.txt` to use relative paths (`${CMAKE_INSTALL_LIBDIR}`) instead of prefixing `${CMAKE_INSTALL_PREFIX}/`.

### Offline `FetchContent` and `ExternalProject_Add`

CMake projects using `FetchContent_Declare` with `GIT_REPOSITORY` or `URL` fail in the sandbox with network errors. Fix this cleanly by fetching the subproject via `fetchFromGitHub` in Nix and pointing CMake's `FETCHCONTENT_SOURCE_DIR_<UPPERCASE_NAME>` to it:

```nix
cmakeFlags = [
  (lib.cmakeBool "FETCHCONTENT_FULLY_DISCONNECTED" true)
  (lib.cmakeFeature "FETCHCONTENT_SOURCE_DIR_FMT" "${fmt.src}")
];
```

## Autotools and Legacy Makefiles

- **Patched `configure.ac` or `Makefile.am`**: If your `patches` modify `.ac` or `.am` files, add `autoreconfHook` to `nativeBuildInputs` so `configure` and `Makefile.in` are regenerated before `configurePhase`.
- **Hardcoded `/bin/bash` or `/usr/bin/env`**: `fixupPhase` runs `patchShebangs` on `$out`, but scripts executed *during* `buildPhase` or `checkPhase` are not patched unless you call `patchShebangs .` in `postPatch` or `preConfigure`.
- **Parallel build races**: If a `Makefile` fails intermittently with missing generated headers (`fatal error: parser.tab.h: No such file or directory`), verify whether adding `enableParallelBuilding = false;` eliminates the flake, then either keep it disabled with a comment or patch the missing `Makefile` dependency edge.

## Bazel and Multi-Phase Vendored Builds

Bazel is uniquely hostile to hermetic sandboxes because it downloads `http_archive` rules, `.bzl` toolchains, and Maven/Go/Rust dependencies dynamically during `bazel build`, and probes `/usr/bin/gcc` directly while ignoring `CC` wrapper environment variables.

Nixpkgs' `buildBazelPackage` solves this with a two-derivation pattern:

1. **`deps` (FOD)**: Runs `bazel fetch` with network access enabled to populate a deterministic repository cache, pinned by `deps.sha256` (or `hash`).
2. **Main derivation**: Copies the `deps` repository cache into `$TMPDIR`, runs `bazel build --nofetch --distdir=...`, and wires Nix's `cc_configure` toolchain so Bazel uses `stdenv.cc` instead of probing `/usr/bin`.

When debugging a failing `buildBazelPackage` build:

- Pass `--verbose_failures --subcommands` in `bazelFlags` so Bazel prints the exact failing compiler command line rather than hiding it behind a progress spinner.
- Check whether a rule sets `use_default_shell_env = False` (Bazel's default), which strips `PATH`, `PKG_CONFIG_PATH`, and `NIX_CFLAGS_COMPILE` from genrules. Pass required Nix store paths explicitly via `--action_env=...` or `--host_action_env=...`.

## Dynamic Linking, `RPATH`, and `patchelf` Diagnostics

During `fixupPhase`, Nixpkgs runs `patchelf --shrink-rpath` on every ELF binary in `$out` to strip unused build-time library directories and ensure only runtime dependencies remain in `DT_RUNPATH`. For prebuilt closed-source binaries, `autoPatchelfHook` rewrites the ELF interpreter (`ld-linux-x86-64.so.2`) and resolves `DT_NEEDED` libraries from `buildInputs`.

When a built binary fails at runtime with `error while loading shared libraries: libfoo.so.1: cannot open shared object file`, inspect the ELF headers directly:

```bash
# 1. Check exact DT_NEEDED libraries and DT_RUNPATH baked into the binary
readelf -d ./result/bin/my-app | grep -E 'NEEDED|RUNPATH|RPATH'

# 2. Print only the RPATH/RUNPATH list
patchelf --print-rpath ./result/bin/my-app

# 3. Verify how the dynamic linker resolves each dependency
ldd ./result/bin/my-app
```

### Common ELF and `patchelf` Failure Modes

| Symptom | Root Cause | Fix |
| :--- | :--- | :--- |
| `libfoo.so: cannot open shared object file` even though `foo` is in `buildInputs` | Binary loads `libfoo.so` via `dlopen()` at runtime, so `DT_NEEDED` does not list it and `patchelf --shrink-rpath` stripped `foo/lib` | Add `appendRunpaths = [ "${lib.getLib foo}/lib" ];` (with `autoPatchelfHook`), or `patchelf --add-rpath` / `wrapProgram --prefix LD_LIBRARY_PATH` in `postFixup` |
| `autoPatchelfHook` fails: `missing dependencies: libinternal.so` | Library lives in a non-standard subdirectory (`$out/lib/my-app/`) | Call `addAutoPatchelfSearchPath $out/lib/my-app` in `preFixup` |
| Prebuilt binary crashes immediately with `No such file or directory` | ELF `PT_INTERP` still points to `/lib64/ld-linux-x86-64.so.2` | Add `autoPatchelfHook` to `nativeBuildInputs` |
| Go or eBPF binary loses embedded metadata or fails signature check after `fixupPhase` | `stripPhase` stripped custom ELF sections | Set `dontStrip = true;` in `mkDerivation` |

> [!WARNING]
> Never use `LD_LIBRARY_PATH` globally in a NixOS host environment to paper over a broken package. Always bake library paths into the derivation itself via `RUNPATH` (`patchelf`) or a per-binary wrapper (`makeWrapper`), so two packages requiring different versions of the same library never collide at runtime.
