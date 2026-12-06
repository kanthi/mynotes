---
title: stdenv and build phases
---

# stdenv and build phases

Every high-level package builder in Nixpkgs—whether for C, Rust, Go, or Python—is a thin wrapper around `stdenv.mkDerivation`. Under the hood, `stdenv.mkDerivation` invokes the low-level `builtins.derivation` primitive with a standardized bash builder (`$stdenv/setup`), a curated set of POSIX utilities (`coreutils`, `gnugrep`, `gnused`, `gawk`, `patchelf`, `gcc`), and an isolated build sandbox. Understanding this phase machine lets you package any software and diagnose any build failure systematically.

## The build sandbox and environment

When Nix executes a derivation build:

1. **No network access**: Standard derivations run in an isolated network namespace with only `lo` (`127.0.0.1`). Any build step attempting to download dependencies fails immediately (only fixed-output derivations with a declared output hash get network access).
2. **Deterministic filesystem**: Builds execute in a fresh temporary directory (`/build` on Linux) with `HOME=/homeless-shelter` (a non-existent path) and `SOURCE_DATE_EPOCH=315532800` (1980-01-01).
3. **Read-only store inputs**: All `nativeBuildInputs` and `buildInputs` are mounted read-only under `/nix/store`. The builder may write only to `/build` and `$out` (and any additional split outputs such as `$dev` or `$lib`).

## Modern `finalAttrs` syntax

In current Nixpkgs (2025–2026), always pass a function `(finalAttrs: { ... })` to `stdenv.mkDerivation` rather than using `rec { ... }`. Because `finalAttrs` is a fixed-point evaluation, `.overrideAttrs` updates `version` and automatically recomputes `src`, `meta`, and any attribute referencing `finalAttrs.version`:

```nix
{ lib
, stdenv
, fetchFromGitHub
, cmake
, pkg-config
, openssl
}:

stdenv.mkDerivation (finalAttrs: {
  pname = "example-daemon";
  version = "2.4.1";

  src = fetchFromGitHub {
    owner = "example";
    repo = "example-daemon";
    tag = "v${finalAttrs.version}";
    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
  };

  strictDeps = true;

  nativeBuildInputs = [
    cmake
    pkg-config
  ];

  buildInputs = [
    openssl
  ];

  cmakeFlags = [
    (lib.cmakeBool "ENABLE_TLS" true)
  ];

  doCheck = true;

  meta = {
    description = "Example network daemon";
    homepage = "https://github.com/example/example-daemon";
    license = lib.licenses.mit;
    mainProgram = "example-daemon";
    platforms = lib.platforms.linux;
  };
})
```

> [!WARNING]
> Avoid `rec { version = "2.4.1"; src = fetchFromGitHub { tag = "v${version}"; ... }; }`. With `rec`, `src` binds eagerly to the original `version`; calling `pkg.overrideAttrs { version = "2.5.0"; }` silently builds the old `2.4.1` tarball unless `src` is also overridden manually.

## `nativeBuildInputs` vs. `buildInputs` and `strictDeps`

Separating build-time tools from host-platform libraries is mandatory for clean closures and cross-compilation:

- **`nativeBuildInputs`**: Tools executed **during the build** on the build machine (`cmake`, `meson`, `ninja`, `pkg-config`, `makeWrapper`, `autoPatchelfHook`, `python3` code generators). Their `bin/` directories are added to `PATH`, and their setup hooks run on the build host.
- **`buildInputs`**: Libraries and headers linked into the **target binary** (`openssl`, `zlib`, `sqlite`, `systemd`). Their `lib/` and `include/` directories are exposed to the compiler and linker.

Always set `strictDeps = true;` in new derivations. Without `strictDeps = true`, Nixpkgs allows `buildInputs` on `PATH` during native builds, which masks missing `nativeBuildInputs` declarations until someone tries to cross-compile the package.

## The standard phase lifecycle

`genericBuild` in `$stdenv/setup` executes phases in a fixed sequence. Every phase runs `pre<Phase>` and `post<Phase>` hooks around its main body.

| Phase | Purpose | Key variables & hooks |
| :--- | :--- | :--- |
| `unpackPhase` | Extracts `$src` and `cd`s into `$sourceRoot` | `sourceRoot`, `unpackCmd`, `setSourceRoot` |
| `patchPhase` | Applies `patches` and runs `substituteInPlace` | `patches`, `patchFlags`, `postPatch` |
| `configurePhase` | Runs `./configure`, `cmake`, or `meson` | `configureFlags`, `cmakeFlags`, `mesonFlags`, `dontConfigure` |
| `buildPhase` | Compiles artifacts (`make -j$NIX_BUILD_CORES`) | `makeFlags`, `buildFlags`, `enableParallelBuilding` |
| `checkPhase` | Runs test suite if `doCheck = true` | `doCheck`, `nativeCheckInputs`, `checkFlags` |
| `installPhase` | Copies binaries, libs, and data into `$out` | `installFlags`, `postInstall` |
| `fixupPhase` | Patches RPATHs, shebangs, and compresses manpages | `dontStrip`, `dontPatchELF`, `dontPatchShebangs` |
| `installCheckPhase` | Verifies installed artifacts in `$out` | `doInstallCheck`, `nativeInstallCheckInputs` |
| `distPhase` | Optional source distribution archive | `doDist` |

### Preserving hooks when overriding a phase

If an upstream project has no `Makefile` and you write a custom `installPhase`, you **must** invoke `runHook preInstall` and `runHook postInstall`:

```nix
  installPhase = ''
    runHook preInstall

    install -Dm755 build/mytool "$out/bin/mytool"
    install -Dm644 docs/mytool.1 "$out/share/man/man1/mytool.1"

    runHook postInstall
  '';
```

> [!CAUTION]
> Omitting `runHook preInstall` or `runHook postInstall` inside a custom `installPhase` silently disables setup hooks attached to that phase—including `wrapProgram`, `qtWrapperArgs`, and `autoPatchelfHook`. Whenever possible, prefer `postInstall` over replacing `installPhase` wholesale.

## Setup hooks and `fixupPhase`

Setup hooks are bash fragments shipped inside a dependency's `nix-support/setup-hook` file. Adding `cmake` to `nativeBuildInputs` automatically replaces `configurePhase` with `cmakeConfigurePhase`; adding `makeWrapper` provides `wrapProgram` so you can inject `PATH` or environment variables into a wrapper script in `postInstall`:

```nix
  postInstall = ''
    wrapProgram "$out/bin/mytool" \
      --prefix PATH : "${lib.makeBinPath [ pkgs.jq pkgs.curl ]}"
  '';
```

During `fixupPhase`, `stdenv` automatically:
- Runs `patchShebangs` to rewrite `#!/usr/bin/env bash` or `#!/usr/bin/python3` into explicit `/nix/store/...` interpreter paths from `buildInputs` / `nativeBuildInputs`.
- Shrinks ELF `RPATH` entries (`patchelf --shrink-rpath`) so unused library directories are removed from the runtime closure.
- Splits outputs (`moveToOutput`) when `outputs = [ "out" "dev" ... ]` is declared.

## Interactive phase debugging

When a phase fails, reproduce the exact sandbox environment locally in two ways:

### Method 1: Step through phases with `nix develop`

```bash
mkdir -p /tmp/debug-pkg && cd /tmp/debug-pkg
nix develop .#example-daemon

# Execute phases one by one in the exact build environment
unpackPhase
cd "$sourceRoot"
patchPhase
configurePhase
buildPhase
```

### Method 2: Inspect a failed sandbox with `--keep-failed`

```bash
nix build .#example-daemon --keep-failed
# Nix prints the preserved build directory, e.g.:
# note: keeping build directory '/tmp/nix-build-example-daemon-2.4.1.drv-0'
```

Source `env-vars` inside that preserved directory to inspect exact compiler flags, `NIX_CFLAGS_COMPILE`, and `config.log` at the moment of failure.

## Common phase failure modes

| Symptom | Cause | Resolution |
| :--- | :--- | :--- |
| `patchShebangs` leaves `/usr/bin/env python3` unchanged | `python3` is missing from `buildInputs` (or `nativeBuildInputs` for build scripts) | Add `python3` to `buildInputs` for runtime scripts |
| `HOME=/homeless-shelter`: permission denied | Build tool tries to write cache/config to `$HOME` | Export `HOME=$(mktemp -d)` in `preBuild` or `preConfigure` |
| `checkPhase` fails with `Connection refused` or DNS timeout | Unit tests attempt external network calls or privileged ports | Disable specific network tests via `checkFlags` or patch them out |
| `cmake` runs instead of `./configure` | `cmake` in `nativeBuildInputs` overrides `configurePhase` | Set `dontUseCmakeConfigure = true;` if `cmake` is only needed by a sub-tool |
| `wrapProgram: command not found` | Missing wrapper hook | Add `makeWrapper` to `nativeBuildInputs` |

Related chapters: [Fetchers and fixed-output derivations](02-fetchers-fod.md) covers `src` fetching and SRI hashes, and [Debugging complex build systems](19-debugging-complex-build-systems.md) covers `NIX_DEBUG` and linker diagnostics.

## Packaging a local font

A font package can use the standard fetcher and hash workflow, then install font files under an output path such as `$out/share/fonts/truetype/<family>`. Expose that package through `fonts.packages` in NixOS so the system's font configuration sees it; do not copy the files imperatively into `/usr/share/fonts`. Check the upstream font's license and include its license metadata before distributing it. Reference: [packaging an unsupported font](https://www.adaltas.com/en/2022/03/29/nix-package-creation-install-font/).
