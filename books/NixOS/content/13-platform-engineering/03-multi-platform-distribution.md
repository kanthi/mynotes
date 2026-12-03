---
title: Multi-Platform Development and Distribution
---

# Multi-Platform Development and Distribution

Production platforms rarely target a single CPU architecture or operating system. Developer workstations run `aarch64-darwin` or `x86_64-linux`, cloud fleets run `x86_64-linux` and `aarch64-linux` (Graviton, Ampere), and edge appliances often require cross-compiled static binaries. Nix models every build along three platform axes—`buildPlatform`, `hostPlatform`, and `targetPlatform`—making multi-architecture distribution deterministic when configured properly.

## Defining Platform Matrices

Every Nix expression that produces packages, checks, or development shells must parameterize over `system`. Using `flake-parts`, a single `systems` list generates outputs across all supported targets without duplicating boilerplate:

```nix
# flake.nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    flake-parts.url = "github:hercules-ci/flake-parts";
  };

  outputs = inputs@{ flake-parts, ... }:
    flake-parts.lib.mkFlake { inherit inputs; } {
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
        "x86_64-darwin"
      ];

      perSystem = { pkgs, system, ... }: {
        packages.cli = pkgs.callPackage ./cli.nix { };
        devShells.default = pkgs.mkShell {
          packages = [ pkgs.go pkgs.just ]
            ++ pkgs.lib.optionals pkgs.stdenv.isLinux [ pkgs.strace ]
            ++ pkgs.lib.optionals pkgs.stdenv.isDarwin [ pkgs.darwin.apple_sdk.frameworks.Security ];
        };
      };
    };
}
```

Use `pkgs.lib.optionals pkgs.stdenv.isLinux` and `pkgs.stdenv.isDarwin` (or `pkgs.stdenv.hostPlatform.isLinux`) to guard platform-specific dependencies. Avoid hardcoding `x86_64-linux` inside `devShells` or `packages` so Apple Silicon developers and ARM CI runners evaluate the exact same flake structure.

## Native Builders, Emulation, and Cross-Compilation

When building an `aarch64-linux` artifact from an `x86_64-linux` laptop or CI runner, you have three execution strategies, each with distinct performance and correctness tradeoffs.

| Strategy | Setup Cost | Build Speed | Compatibility | Best Use Case |
| :--- | :--- | :--- | :--- | :--- |
| Native remote builder | Medium (SSH + Nix daemon) | 1x (native) | 100% | Heavy Rust/C++/LLVM builds, NixOS VM tests |
| `binfmt` QEMU emulation | Low (1 NixOS option) | 0.1x–0.25x | ~95% (threading edge cases) | Lightweight packages, quick local checks |
| `pkgsCross` cross-compile | Low (pure Nixpkgs) | 1x (native host) | ~80% (upstream build scripts vary) | Static Go/Rust/C edge binaries |

### QEMU `binfmt` Emulation

On NixOS, enabling `boot.binfmt.emulatedSystems` registers QEMU user-mode handlers with the kernel so `x86_64-linux` machines can transparently execute `aarch64-linux` derivations:

```nix
# configuration.nix on an x86_64-linux workstation or CI runner
{
  boot.binfmt.emulatedSystems = [ "aarch64-linux" ];
}
```

> [!WARNING]
> QEMU user-mode emulation translates every instruction at runtime and serializes certain atomic operations. Compiling LLVM, Chromium, or large Rust workspaces under `binfmt` can take 6–10x longer than native execution and occasionally triggers segfaults in Go or JVM garbage collectors. Reserve `binfmt` for small derivations or use remote `aarch64-linux` builders for CI.

### Linux Builders on macOS

macOS (`aarch64-darwin`) cannot natively execute ELF binaries or Linux systemd tests. On Apple Silicon workstations, enable Nix's managed Linux VM builder (or `nix-rosetta-builder` for fast `x86_64-linux` emulation via Rosetta 2) in `/etc/nix/nix.conf` or `nix-darwin`:

```nix
# darwin-configuration.nix (nix-darwin)
{
  nix.linux-builder = {
    enable = true;
    ephemeral = true;
    maxJobs = 4;
    config = {
      virtualisation = {
        darwin-builder = {
          diskSize = 40 * 1024;
          memorySize = 8 * 1024;
        };
        cores = 6;
      };
    };
  };
}
```

With `nix.linux-builder.enable = true`, running `nix build .#packages.aarch64-linux.oci-image` from macOS transparently dispatches the Linux derivation to the local VM.

### Cross-Compilation (`pkgsCross`)

Cross-compilation runs the compiler on `buildPlatform` (`x86_64-linux`) while emitting binaries for `hostPlatform` (`aarch64-linux`). Nixpkgs exposes pre-configured cross-compilation package sets under `pkgs.pkgsCross`:

```nix
# flake-module.nix
{ ... }:
{
  perSystem = { pkgs, system, ... }: {
    packages = pkgs.lib.optionalAttrs (system == "x86_64-linux") {
      agent-aarch64-static =
        pkgs.pkgsCross.aarch64-multiplatform-musl.callPackage ./agent.nix { };
    };
  };
}
```

To write cross-compilation-safe derivations, place build tools in `nativeBuildInputs` (executed on `buildPlatform`) and target libraries in `buildInputs` (linked for `hostPlatform`):

```nix
# agent.nix
{ lib, stdenv, cmake, pkg-config, openssl, zlib }:

stdenv.mkDerivation {
  pname = "edge-agent";
  version = "1.2.0";
  src = ./.;

  # Tools that run during the build on the builder CPU
  nativeBuildInputs = [ cmake pkg-config ];

  # Libraries linked into the final binary for the target CPU
  buildInputs = [ openssl zlib ];
}
```

Mixing `nativeBuildInputs` and `buildInputs` works unnoticed when `buildPlatform == hostPlatform`, but immediately fails during cross-compilation with `Exec format error` or linker architecture mismatches.

## Distributing Artifacts Beyond Nix

Not every consumer runs Nix. Platform teams distribute Nix-built artifacts as OCI container images, static binaries, and signed binary caches.

### Reproducible Layered OCI Images

`pkgs.dockerTools.buildLayeredImage` produces deterministic OCI tarballs without a running Docker daemon. Each Nix store dependency becomes its own image layer, maximizing registry layer reuse across deployments:

```nix
# oci.nix
{ pkgs, app }:

pkgs.dockerTools.buildLayeredImage {
  name = "ghcr.io/example/api";
  tag = "latest";
  maxLayers = 100;

  contents = [
    app
    pkgs.cacert
    pkgs.tzdata
  ];

  config = {
    Entrypoint = [ "${app}/bin/api" ];
    ExposedPorts = { "8080/tcp" = { }; };
    Env = [
      "SSL_CERT_FILE=${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt"
    ];
    User = "1000:1000";
  };
}
```

Push multi-architecture manifests (`linux/amd64` and `linux/arm64`) to a container registry without Docker using `skopeo` and `manifest-tool` (or `crane`):

```bash
# Build both architectures (via remote builder or native CI runners)
nix build .#packages.x86_64-linux.oci-image -o result-amd64
nix build .#packages.aarch64-linux.oci-image -o result-arm64

# Push individual architecture images
skopeo copy docker-archive:result-amd64 docker://ghcr.io/example/api:v1.4.0-amd64
skopeo copy docker-archive:result-arm64 docker://ghcr.io/example/api:v1.4.0-arm64

# Assemble the multi-arch OCI index
crane index append \
  -m ghcr.io/example/api:v1.4.0-amd64 \
  -m ghcr.io/example/api:v1.4.0-arm64 \
  -t ghcr.io/example/api:v1.4.0
```

### Signed Binary Caches for Nix Consumers

For teams consuming packages and NixOS closures directly via Nix, publish signed store paths to an S3-compatible bucket or a cache server such as Harmonia or Attic. Generate a signing key pair once, sign outputs post-build, and configure clients to trust the public key:

```bash
# Generate a signing key pair (run once in a secure environment)
nix key generate-secret --key-name cache.example.internal-1 > cache-priv-key.pem
nix key convert-secret-to-public < cache-priv-key.pem > cache-pub-key.pem

# Sign and upload a closure to an S3-backed binary cache
nix sign-paths --recursive --key-file cache-priv-key.pem ./result
nix copy --to "s3://nix-cache-prod?region=us-east-1" ./result
```

Consumers configure their hosts declaratively:

```nix
{
  nix.settings = {
    substituters = [
      "https://cache.nixos.org"
      "https://cache.example.internal"
    ];
    trusted-public-keys = [
      "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
      "cache.example.internal-1:YOUR_BASE64_PUBLIC_KEY_HERE="
    ];
  };
}
```

## Common Failure Modes

- **Darwin SDK and framework drift**: Upgrading `nixpkgs` on `aarch64-darwin` can bump the bundled macOS SDK, breaking C/Rust crates that expect older CoreFoundation or Security headers. Pin `nixpkgs` in `flake.lock` and test Darwin builds in CI before merging lockfile updates.
- **`streamLayeredImage` vs. `buildLayeredImage` in CI**: `buildLayeredImage` writes a full `.tar.gz` into `/nix/store`, consuming double disk space. In CI pipelines that immediately pipe into `skopeo` or `docker load`, use `streamLayeredImage` to stream layers directly without materializing a store tarball.
- **Missing `supported-features` on remote builders**: A remote `aarch64-linux` builder that omits `big-parallel` or `kvm` from `/etc/nix/machines` will be skipped for derivations requiring those features, causing builds to fall back to slow local emulation or fail with `unable to start build`.
