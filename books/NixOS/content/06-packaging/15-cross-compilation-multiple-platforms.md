---
title: Cross-Compilation for Multiple Platforms
---

# Cross-Compilation for Multiple Platforms

Cross-compilation in Nixpkgs is not an ad-hoc environment variable (`CC=aarch64-linux-gnu-gcc`) bolted onto a build script. Every `mkDerivation` invocation is evaluated inside a platform-parameterized package set that tracks where the build runs, where the output executes, and what architecture any generated code targets. Getting cross-compilation right means placing every dependency in the exact platform slot that matches its execution role.

## The Three-Platform Model: `build`, `host`, and `target`

GNU autotools and Nixpkgs classify every compilation step using three platforms, accessible via `stdenv.buildPlatform`, `stdenv.hostPlatform`, and `stdenv.targetPlatform`:

| Platform | Definition | Example: Building an `aarch64` router binary on `x86_64` | Example: Building an `x86_64`→`riscv64` GCC on `aarch64` |
| :--- | :--- | :--- | :--- |
| **`buildPlatform`** | Machine executing the Nix builder | `x86_64-linux` | `aarch64-linux` |
| **`hostPlatform`** | Machine executing the compiled output | `aarch64-linux` | `x86_64-linux` |
| **`targetPlatform`** | Architecture emitted by the compiled output (compilers/assemblers only) | `aarch64-linux` (same as `host`) | `riscv64-linux` |

For 99% of packages (libraries, daemons, CLI tools), `hostPlatform` and `targetPlatform` are identical. The `targetPlatform` distinction matters only when packaging compilers, linkers, debuggers, or emulators such as `gcc`, `binutils`, `rustc`, or `qemu`.

In `stdenv`, Nixpkgs exposes predicate helpers derived from these platforms:

```nix
# Inside a derivation's attributes or hooks:
doCheck = stdenv.buildPlatform.canExecute stdenv.hostPlatform;
```

`canExecute` returns `true` for native builds, compatible 32-on-64 builds (such as `i686-linux` on `x86_64-linux`), and systems where `binfmt` emulation is declared. When `canExecute` is `false`, `stdenv` automatically skips `checkPhase` and `installCheckPhase` unless `doCheck = true` is forced.

## Dependency Splicing and the Six Input Attributes

Because a single derivation may invoke build-time code generators on `buildPlatform` while linking libraries for `hostPlatform`, Nixpkgs splices dependencies across six `mkDerivation` attributes defined by `(build_offset, host_offset)` relative to the current derivation:

| Attribute | Offset | Runs On | Links / Targets | Examples |
| :--- | :--- | :--- | :--- | :--- |
| `depsBuildBuild` | `(-1, -1)` | `build` | `build` | `buildPackages.stdenv.cc` used to compile a build-time generator |
| `nativeBuildInputs` | `(-1, 0)` | `build` | `host` | `cmake`, `meson`, `pkg-config`, `rustc`, `protoc`, cross-compiler |
| `depsBuildTarget` | `(-1, 1)` | `build` | `target` | Cross-assembler used when building a compiler |
| `depsHostHost` | `(0, 0)` | `host` | `host` | Rare; host libraries needed by host-only helpers |
| `buildInputs` | `(0, 1)` | `host` | `target` (usually `host`) | `openssl`, `zlib`, `sqlite`, `liburing` |
| `depsTargetTarget` | `(1, 1)` | `target` | `target` | `libgcc` / `glibc` for a compiler's target runtime |

For standard applications and libraries, two attributes cover almost everything:

- **`nativeBuildInputs`**: Tools executed *during* the build on `buildPlatform` (`cmake`, `ninja`, `pkg-config`, `python3` codegen scripts, `wrapGAppsHook4`).
- **`buildInputs`**: Libraries and headers linked *into* the resulting binary for `hostPlatform` (`openssl`, `systemd`, `zlib`).

```nix
{ lib
, stdenv
, fetchFromGitHub
, cmake
, pkg-config
, protobuf
, openssl
, zlib
}:

stdenv.mkDerivation (finalAttrs: {
  pname = "edge-telemetry";
  version = "1.4.2";

  src = fetchFromGitHub {
    owner = "example";
    repo = "edge-telemetry";
    tag = "v${finalAttrs.version}";
    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
  };

  # Executed on buildPlatform (x86_64-linux) during compilation:
  nativeBuildInputs = [
    cmake
    pkg-config
    protobuf # Provides `protoc` for buildPlatform
  ];

  # Linked for hostPlatform (aarch64-linux) at runtime:
  buildInputs = [
    openssl
    zlib
    protobuf # Provides libprotobuf headers/libs for hostPlatform
  ];
})
```

Notice `protobuf` appears in *both* `nativeBuildInputs` and `buildInputs`: `callPackage` automatically splices `protobuf` from `pkgsBuildHost` into `nativeBuildInputs` (giving you an `x86_64` `protoc` binary) and from `pkgsHostTarget` into `buildInputs` (giving you `aarch64` `libprotobuf.so` and headers).

> [!CAUTION]
> Putting `pkg-config` or `cmake` inside `buildInputs` instead of `nativeBuildInputs` causes `Exec format error` during cross-builds, because `callPackage` supplies an `aarch64` `cmake` binary that the `x86_64` builder cannot execute. Conversely, putting `openssl` in `nativeBuildInputs` links `x86_64` headers against an `aarch64` target, failing at link time with incompatible architecture errors.

### Manual `buildPackages` References in Scripts

When a derivation references a tool directly inside `preConfigure`, `postInstall`, or `substituteInPlace` instead of relying on `PATH` from `nativeBuildInputs`, use `pkgs.buildPackages` (or `lib.getExe'` on a `buildPackages` attribute):

```nix
postInstall = ''
  ${lib.getExe buildPackages.python3} ${./gen-manifest.py} $out/share/manifest.json
'';
```

Using `${python3}/bin/python3` directly interpolates the `hostPlatform` Python interpreter, which cannot run inside the `buildPlatform` sandbox.

## Building with `pkgsCross` and Flakes

Nixpkgs exposes preconfigured cross-compilation package sets under `pkgs.pkgsCross`. Common targets include:

- `pkgsCross.aarch64-multiplatform`: 64-bit ARM Linux (glibc)
- `pkgsCross.armv7l-hf-multiplatform`: 32-bit ARM hard-float Linux (glibc)
- `pkgsCross.musl64`: 64-bit x86_64 static-friendly Linux (musl)
- `pkgsCross.aarch64-multiplatform-musl`: 64-bit ARM Linux (musl)
- `pkgsCross.riscv64`: 64-bit RISC-V Linux (glibc)
- `pkgsCross.mingwW64`: 64-bit Windows PE binaries via MinGW-w64

In a flake, expose cross-compiled packages as outputs under the *build* system so CI runners on `x86_64-linux` can build `aarch64-linux` artifacts natively:

```nix
{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs = { self, nixpkgs }:
    let
      buildSystem = "x86_64-linux";
      pkgs = import nixpkgs { system = buildSystem; };
      myPkg = { pkgs }: pkgs.callPackage ./pkgs/edge-telemetry { };
    in
    {
      packages.${buildSystem} = {
        default = myPkg { inherit pkgs; };
        edge-telemetry-aarch64 = myPkg {
          pkgs = pkgs.pkgsCross.aarch64-multiplatform;
        };
        edge-telemetry-static = myPkg {
          pkgs = pkgs.pkgsStatic;
        };
        edge-telemetry-windows = myPkg {
          pkgs = pkgs.pkgsCross.mingwW64;
        };
      };
    };
}
```

Build the `aarch64-linux` binary on an `x86_64-linux` workstation or CI runner:

```bash
nix build .#edge-telemetry-aarch64
file ./result/bin/edge-telemetry
```

```text
./result/bin/edge-telemetry: ELF 64-bit LSB executable, ARM aarch64, version 1 (SYSV), dynamically linked, interpreter /nix/store/...-glibc-aarch64-unknown-linux-gnu-.../lib/ld-linux-aarch64.so.1, not stripped
```

### Cross-Compiling a Full NixOS System

To cross-compile an entire NixOS host image (for example, an `aarch64` appliance image built on an `x86_64` CI server), set `nixpkgs.buildPlatform` and `nixpkgs.hostPlatform` in the NixOS configuration:

```nix
{
  nixpkgs.buildPlatform = "x86_64-linux";
  nixpkgs.hostPlatform = "aarch64-linux";
}
```

## Choosing Between Native Cross, `binfmt` Emulation, and Remote Builders

Teams supporting multiple architectures have three execution strategies in Nix, each with distinct reliability and performance characteristics:

| Strategy | How It Works | Speed | Test (`doCheck`) Fidelity | Maintenance Burden |
| :--- | :--- | :--- | :--- | :--- |
| **`pkgsCross` (Native Cross)** | `x86_64` compiler emits `aarch64` machine code | Fast (native CPU speed) | Skips `doCheck` (`canExecute == false`) | Medium (some upstream packages lack cross fixes) |
| **`boot.binfmt.emulatedSystems`** | Linux kernel runs `aarch64` binaries via QEMU user-mode | Slow (5x–20x CPU overhead) | Runs `doCheck`, but QEMU futex/thread bugs can flake | Low (works with unmodified upstream expressions) |
| **Remote Builders** | Nix offloads `aarch64-linux` derivations over SSH | Fast (native hardware) | 100% native `doCheck` | Operational (requires managing `aarch64` builders) |

> [!NOTE]
> For production fleets, combine **native cross (`pkgsCross`)** for fast, deterministic artifact compilation of your own C/C++/Rust/Go services with **remote builders** ([Remote Builders](10-remote-builders.md)) for running full NixOS VM integration tests and building un-crossable third-party packages (such as Electron, GHC, or heavy Python scientific wheels).

## Ecosystem-Specific Cross Traps and Fixes

### Autotools `AC_TRY_RUN` and `configure` Probes

Autotools scripts that compile and execute a test binary (`AC_TRY_RUN`) fail during cross-compilation because the builder cannot execute `hostPlatform` binaries. Nixpkgs supplies cached answers via `config.site` files, or you can pass cache variables in `configureFlags`:

```nix
configureFlags = lib.optionals (!stdenv.buildPlatform.canExecute stdenv.hostPlatform) [
  "ac_cv_func_malloc_0_nonnull=yes"
  "ac_cv_func_realloc_0_nonnull=yes"
];
```

### Rust (`buildRustPackage`)

`rustPlatform.buildRustPackage` configures `CARGO_BUILD_TARGET` and the target linker automatically when evaluated under `pkgsCross`. Failures usually stem from `*-sys` crates (such as `openssl-sys` or `ring`) invoking a C compiler without respecting `CC_<target>` or `PKG_CONFIG_ALLOW_CROSS`:

- Ensure C libraries (`openssl`, `sqlite`) are in `buildInputs` and `pkg-config` is in `nativeBuildInputs`.
- If a `build.rs` script compiles a host-side code generator using `cc::Build`, verify `HOST_CC` points to `buildPackages.stdenv.cc` (Nixpkgs' `cargoBuildHook` sets `HOST_CC` and `TARGET_CC`, but custom `build.rs` scripts sometimes ignore `HOST_CC`).

### Go (`buildGoModule`)

Pure Go packages cross-compile cleanly with `CGO_ENABLED = 0` because `buildGoModule` sets `GOOS` and `GOARCH` from `stdenv.hostPlatform`. When `CGO_ENABLED = 1` is required (for SQLite, `libpcap`, or `systemd` bindings), ensure `stdenv.cc` is available and avoid hardcoding `GOARCH` in `buildFlags`.

### Static Builds with `pkgsStatic`

`pkgs.pkgsStatic` cross-compiles packages against `musl` with `-static` linker flags enabled globally. Keep two limitations in mind:

1. **`dlopen` plugins break in static musl binaries**: Applications that load shared objects at runtime (PAM modules, GStreamer plugins, NSS `libnss_dns`) cannot `dlopen` dynamically linked `.so` files from a fully static binary.
2. **Thread stack size**: `musl` defaults to a smaller thread stack (128 KiB) than `glibc` (8 MiB). Deeply recursive C/C++ parsers may segfault under `pkgsStatic` unless patched with `pthread_attr_setstacksize` or `-Wl,-z,stack-size=2097152`.

## Remote Linux builds from macOS

A macOS workstation can evaluate a flake and delegate Linux derivations to a remote Linux builder, then copy the resulting closures to a deployment target. This avoids treating cross-compilation as the only option when the output needs a native Linux toolchain. Keep builder SSH access restricted, configure the supported system features and architectures correctly, and distinguish a remote builder from a deployment target: the former executes builds; the latter runs the resulting system. Verify the generated image or closure on the target architecture before rollout. Reference: [building Linux systems from macOS with Nix](https://nixcademy.com/posts/macos-linux-builder/).

### Raspberry Pi images and macOS test hosts

Small ARM boards add platform and boot-support constraints on top of ordinary cross-compilation. For a Raspberry Pi 4, first confirm that the selected board module and kernel actually support the device; a generic ARM image may not include the required firmware, kernel, or modules. Building under QEMU user emulation can make a complete image possible from an x86 host, but it can be very slow, especially when image compression and optional filesystems add more work. Disable expensive image steps only when the resulting artifact and its deployment process do not need them. Test the image on the actual board before treating it as deployable.

A Mac can still act as the control and evaluation host for Linux work. With nix-darwin, the optional Linux Builder service supplies a local Linux VM for Linux derivations and NixOS VM integration tests. This is useful when the test target is Linux but the workstation runs macOS; it does not make Darwin itself a Linux build platform. A second build of an unchanged test derivation may return immediately from the store, which is expected caching behavior. Use `--rebuild` only when deliberately checking whether a cached result can be reproduced.

For a fleet of ARM devices, compare emulation with a native remote ARM builder: emulation reduces hardware needs but is slow and can expose emulator-specific failures, while native builders give more representative test runs.

Sources: [NixOS on Raspberry Pi](https://fzakaria.com/2024/08/13/nixos-raspberry-pi-me.html) and [NixOS tests from a Mac](https://paretosecurity.com/blog/being-a-happy-nixer-on-a-mac/).

