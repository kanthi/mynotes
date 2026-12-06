---
title: Language ecosystems (part A)
---

# Language ecosystems (part A)

Compiled language toolchains like Cargo and Go manage their own dependency resolution and network downloads. Inside a Nix build sandbox, `cargo build` and `go build` cannot reach `crates.io` or `proxy.golang.org`. Nixpkgs solves this with a two-stage pattern:

1. **A Fixed-Output Derivation (FOD)** reads the upstream lockfile (`Cargo.lock` or `go.mod` + `go.sum`), fetches all dependencies with network access, and writes an offline vendor directory to `/nix/store`.
2. **The main derivation** runs offline inside the standard sandbox, pointing Cargo or Go at that vendored `/nix/store` path.

## Rust with `rustPlatform.buildRustPackage`

`rustPlatform.buildRustPackage` wraps `stdenv.mkDerivation` with `cargoSetupHook`, `cargoBuildHook`, `cargoCheckHook`, and `cargoInstallHook`.

### Complete `buildRustPackage` example

```nix
{
  lib,
  rustPlatform,
  fetchFromGitHub,
  pkg-config,
  openssl,
}:

rustPlatform.buildRustPackage (finalAttrs: {
  pname = "example-rs";
  version = "1.2.0";

  src = fetchFromGitHub {
    owner = "example";
    repo = "example-rs";
    tag = "v${finalAttrs.version}";
    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
  };

  cargoHash = "sha256-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";

  nativeBuildInputs = [
    pkg-config
  ];

  buildInputs = [
    openssl
  ];

  # Force openssl-sys to link against nixpkgs' OpenSSL instead of building vendored C sources
  env = {
    OPENSSL_NO_VENDOR = 1;
  };

  meta = {
    description = "Example Rust CLI";
    license = lib.licenses.mit;
    mainProgram = "example-rs";
  };
})
```

### How `cargoHash` and `fetchCargoVendor` work

In current nixpkgs (25.05/26.05), `cargoHash` invokes `fetchCargoVendor` (replacing the older `cargoSha256` and `fetchCargoTarball` pipeline). `fetchCargoVendor` parses `Cargo.lock`, downloads every crate into a deterministic vendor directory, and generates a `.cargo/config.toml` that redirects `crates.io` and git sources to the vendored directory.

To compute `cargoHash`:

1. Set `cargoHash = lib.fakeHash;`.
2. Run `nix build`. The FOD will fetch the crates and fail with the actual `got: sha256-...` hash.
3. Replace `lib.fakeHash` with the reported hash.

### Handling missing `Cargo.lock` or git dependencies

- **Upstream omitted `Cargo.lock`**: Generate a `Cargo.lock` locally from the pinned source, place it alongside `package.nix`, and inject it in `postPatch`:

```nix
  postPatch = ''
    cp ${./Cargo.lock} Cargo.lock
  '';

  cargoLock = {
    lockFile = ./Cargo.lock;
  };
```

- **Git dependencies in `Cargo.lock`**: If `Cargo.lock` references a `git+https://...` crate without a crates.io checksum, `fetchCargoVendor` handles standard git dependencies automatically via `cargoHash`. When using `cargoLock.lockFile` directly, supply `cargoLock.outputHashes` mapping `"<crate>-<version>"` to its SRI hash.

### Workspace crates, features, and tests

For multi-crate workspaces or optional features:

```nix
  cargoBuildFlags = [ "--package" "my-cli" ];
  cargoTestFlags = [ "--package" "my-cli" ];

  buildNoDefaultFeatures = true;
  buildFeatures = [ "tls" "json" ];

  # Skip specific integration tests that require network or root
  checkFlags = [
    "--skip=net::tests::live_dns"
  ];
```

## Go with `buildGoModule`

`buildGoModule` wraps `stdenv.mkDerivation` with Go's module proxy/vendor hooks (`goBuildHook`, `goCheckHook`, `goInstallHook`).

### Complete `buildGoModule` example

```nix
{
  lib,
  buildGoModule,
  fetchFromGitHub,
}:

buildGoModule (finalAttrs: {
  pname = "example-go";
  version = "2.4.1";

  src = fetchFromGitHub {
    owner = "example";
    repo = "example-go";
    tag = "v${finalAttrs.version}";
    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
  };

  vendorHash = "sha256-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";

  subPackages = [ "cmd/example-go" ];

  ldflags = [
    "-s"
    "-w"
    "-X main.version=v${finalAttrs.version}"
  ];

  meta = {
    description = "Example Go service";
    license = lib.licenses.asl20;
    mainProgram = "example-go";
  };
})
```

### `vendorHash`, `vendorHash = null`, and `proxyVendor`

- **`vendorHash = "sha256-..."`**: `buildGoModule` creates a `goModules` FOD that runs `go mod download` and `go mod vendor` using `go.mod` and `go.sum`.
- **`vendorHash = null`**: Use when the upstream repository already commits a `vendor/` directory. No `goModules` FOD is created.
- **`proxyVendor = true`**: Instead of running `go mod vendor` (which strips non-Go files and can change output layout across Go major versions), `proxyVendor = true` populates a local `GOPROXY=file://...` directory cache. Prefer `proxyVendor = true` when upstream uses `//go:embed` on non-Go files outside standard packages, or when `go mod vendor` hashes drift across Go toolchain updates.

### Cgo vs pure Go builds

By default, `buildGoModule` enables Cgo (`CGO_ENABLED=1` on native Linux) so packages wrapping C libraries work automatically.

- For a **pure Go** binary that should not link against `glibc` or C libraries, set `CGO_ENABLED = 0;` inside `env = { CGO_ENABLED = 0; };`.
- For **Cgo** packages (for example `mattn/go-sqlite3` or `libpcap` bindings), add `pkg-config` to `nativeBuildInputs` and the C libraries to `buildInputs`.

### Skipping flaky or network tests in `checkPhase`

`goCheckHook` runs `go test` on `subPackages` (or `./...` if `subPackages` is unset). Filter tests with `checkFlags`:

```nix
  checkFlags = [
    "-skip"
    "TestNetworkIntegration|TestFlakyTimer"
  ];
```

## Failure modes and diagnostics

### Rust: `Cargo.lock` out of sync with `Cargo.toml`

`cargoBuildHook` passes `--frozen` (and `--offline`) to `cargo`. If upstream tagged a release without updating `Cargo.lock`, the build fails immediately with:

```text
error: the lock file /build/source/Cargo.lock needs to be updated but --frozen was passed to prevent this
```

Fix this by patching `Cargo.lock` or regenerating it locally and copying it in `postPatch` rather than disabling `--frozen`.

### Rust: `-sys` crate tries to compile bundled C sources

Crates like `openssl-sys`, `libgit2-sys`, or `zstd-sys` fall back to compiling vendored C code (often failing for missing `cc`/`cmake` or missing system headers) if `pkg-config` is not in `nativeBuildInputs` or the corresponding `-sys` environment variable is unset. Always put `pkg-config` in `nativeBuildInputs`, the C library in `buildInputs`, and set `OPENSSL_NO_VENDOR = 1` or `LIBZSTD_SYS_USE_PKG_CONFIG = 1` where required.

### Go: `vendorHash` mismatch after Go toolchain bump

When nixpkgs updates Go (for example from Go 1.25 to Go 1.26), `go mod vendor` output can change slightly, causing `vendorHash` mismatches on existing packages. Recomputing `vendorHash` fixes the immediate mismatch; switching to `proxyVendor = true` reduces sensitivity to `go mod vendor` formatting changes.

### Go: `subPackages` omits auxiliary binaries or tests

Setting `subPackages = [ "cmd/server" ];` speeds up builds and avoids building internal example binaries, **and** restricts `go test` to `cmd/server`. If the core unit tests live in `./pkg/...`, either leave `subPackages` unset and remove unwanted binaries in `postInstall`, or override `checkPhase` / `preCheck` to test `./...`.

## Cross-references

- How FODs hash directories and files: [Fetchers and fixed-output derivations](02-fetchers-fod.md)
- Python and Node.js builders: [Language ecosystems (part B)](04-language-ecosystems-b.md)
- Overriding `cargoHash` and `vendorHash` safely: [Patching and overrides](05-patching-overrides.md)

## Packaging a Python application

For an application with a conventional Python build backend, prefer the corresponding nixpkgs Python packaging helpers over invoking `pip install` against the global interpreter. Separate runtime dependencies from build tools, use a fixed source revision and hash, and ensure the package's entry points are installed where users can execute them. A project that bundles reusable modules and command-line scripts should expose those scripts through its package metadata rather than relying on a checkout-specific working directory. Test the built output in a clean environment; imports that happen to work from the source tree may fail after installation. Reference: [packaging a Python project with Nix](https://bkiran.com/blog/packaging-a-python-project-nixos).
