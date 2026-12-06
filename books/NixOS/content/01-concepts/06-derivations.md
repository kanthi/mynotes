---
title: Derivations as an idea
---

# Derivations as an idea

A derivation is not a compiled binary or an installed package; it is a serialized, immutable build recipe stored as a `.drv` file in `/nix/store`. Nix separates package construction into two distinct phases: **evaluation** transforms `.nix` expressions into `.drv` files, and **realization** executes those `.drv` files inside an isolated sandbox to produce store output paths.

## Anatomy of `builtins.derivation`

Every package in Nixpkgs ultimately reduces to a call to `builtins.derivation`. At minimum, it requires `name`, `system`, and `builder`:

```nix
# minimal-drv.nix
builtins.derivation {
  name = "hello-raw";
  system = builtins.currentSystem;
  builder = "/bin/sh";
  args = [ "-c" "echo 'hello from sandbox' > $out" ];
}
```

When Nix evaluates this expression, it does not run `/bin/sh`. Instead, it writes an ATerm-formatted `.drv` file into `/nix/store/<hash>-hello-raw.drv` and returns an attribute set whose `outPath` is computed deterministically from the inputs.

You can inspect any derivation's exact build plan without building it:

```bash
nix derivation show nixpkgs#hello
```

The JSON output lists:

- **`outputs`**: Output names (default `["out"]`) and their precomputed `/nix/store/...` paths.
- **`inputDrvs`**: Upstream `.drv` dependencies that must be realized before this build starts.
- **`inputSrcs`**: Local files copied into `/nix/store` (patches, scripts, source trees).
- **`builder` and `args`**: The executable and arguments invoked inside the sandbox.
- **`env`**: Every environment variable exposed to the builder, including `out`.

## Input-addressed vs. fixed-output derivations

Nix classifies derivations into two primary addressing modes depending on whether the build is permitted to touch the network.

| Property | Input-Addressed Derivation | Fixed-Output Derivation (FOD) |
| :--- | :--- | :--- |
| **Output path hash** | Hash of all build inputs, env vars, and builder | Hash of the expected output contents (`outputHash`) |
| **Network access** | Blocked (empty network namespace) | Allowed (isolated only by hash verification) |
| **Rebuild trigger** | Any change to any transitive input | Only when `outputHash` or `name` changes |
| **Primary use** | Compiling, linking, packaging | Fetching tarballs, Git repos, vendor dependencies |

A fixed-output derivation declares `outputHash`, `outputHashAlgo` (typically `"sha256"`), and `outputHashMode` (`"flat"` for a single file or `"recursive"` for a NAR directory tree). Because Nix verifies the output against `outputHash` immediately after the builder exits, it can safely grant the fetcher network access: if upstream serves a modified or corrupted artifact, the build fails with a hash mismatch before the output enters the store.

```nix
# Example FOD via pkgs.fetchurl
pkgs.fetchurl {
  url = "https://example.org/release-1.2.3.tar.gz";
  hash = "sha256-47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU=";
}
```

> [!NOTE]
> Modern Nix also supports experimental content-addressed derivations (`__contentAddressed = true` via `ca-derivations`), where even compiled outputs are addressed by their output hash rather than input hashes, enabling early cutoff when compiler flag changes produce identical binaries.

## From raw derivations to `stdenv.mkDerivation`

Raw `builtins.derivation` provides no `PATH`, no `coreutils`, no `tar`, and no compiler. Hardcoding `builder = "/bin/sh"` also breaks cross-platform purity because `/bin/sh` outside `/nix/store` is forbidden in strict sandboxes.

`pkgs.stdenv.mkDerivation` wraps `builtins.derivation` with a standard build environment (`bash`, `coreutils`, `gnugrep`, `gnused`, `gawk`, `gcc`/`clang`, `binutils`) and a phased build script:

1. `unpackPhase`: Extracts `src` into `/build` and enters the source directory.
2. `patchPhase`: Applies `patches` and runs `postPatch`.
3. `configurePhase`: Runs `./configure`, `cmake`, or `meson` depending on `nativeBuildInputs`.
4. `buildPhase`: Invokes `make` or the configured build tool.
5. `checkPhase`: Runs test suites when `doCheck = true`.
6. `installPhase`: Copies artifacts into `$out` (and `$dev`, `$doc`, `$man` if multi-output).
7. `fixupPhase`: Runs `patchelf` to shrink `RPATH`s, patches script shebangs (`patchShebangs`) to point to `/nix/store`, and strips debug symbols.

### `nativeBuildInputs` vs. `buildInputs`

Separating build-host tools from target-host libraries is mandatory for cross-compilation and clean closures:

```nix
stdenv.mkDerivation {
  pname = "my-service";
  version = "1.4.0";
  src = ./.;

  # Tools executed on the build machine during compilation
  nativeBuildInputs = [ pkg-config cmake ];

  # Libraries linked into the target binary (host platform)
  buildInputs = [ openssl zlib ];
}
```

If you place `cmake` in `buildInputs`, cross-compiling from `x86_64-linux` to `aarch64-linux` pulls an `aarch64` `cmake` binary that cannot execute on the `x86_64` builder.

### Multiple outputs

Large libraries often split outputs (`outputs = [ "out" "dev" "doc" ];`) so runtime services only pull `$out` (shared libraries) into their closure while build environments pull `$dev` (headers and `.pc` files).

## The build sandbox

On Linux, `nix-daemon` executes each derivation inside isolated kernel namespaces:

- **Mount namespace**: `/nix/store` is mounted read-only and bind-mounts only the exact closure of `inputDrvs` and `inputSrcs`. `/etc`, `/usr`, and `/home` do not exist (except minimal `/etc/passwd` and `/etc/group` stubs).
- **Network namespace**: Only loopback (`127.0.0.1`) exists for input-addressed derivations.
- **Deterministic environment**: `HOME=/homeless-shelter`, `TZ=UTC`, `SOURCE_DATE_EPOCH=315532800` (1980-01-01), and controlled `NIX_BUILD_CORES`.

```bash
# Verify a build is reproducible by rebuilding locally and comparing output hashes
nix build nixpkgs#hello --check --rebuild
```

## Common failure modes

- **Missing undeclared dependencies**: A build script calls `curl` or reads `/etc/ssl/certs` without declaring it in `nativeBuildInputs` or `buildInputs`. It fails in the sandbox with `command not found` or `No such file or directory`.
- **Fixed-output hash mismatch**: Upstream re-tagged a release or a GitHub archive changed compression metadata. Update `hash` only after verifying the diff against the previous artifact.
- **Broken shebangs at runtime**: A script starts with `#!/usr/bin/env python3`, which fails when executed outside an interactive shell if `python3` is not on `PATH`—or fails `fixupPhase` if `python3` is not in `buildInputs`.
- **Nondeterministic build outputs**: Embedding `__DATE__`, build hostnames, or unsorted `readdir` order causes `--check` to fail with `output differs from previous build`.

## Related chapters

- [Store and closures](02-store-and-closures.md)
- [Laziness, imports, and lib](05-laziness-imports-lib.md)
- [Modern Nix CLI](07-modern-cli.md)

## How a derivation becomes a store output

A derivation is a declared build action with inputs, environment, builder, and expected outputs. Nix evaluates expressions to derivations, realizes those derivations locally or on a remote builder, and records the resulting store paths. The dependency graph is the useful unit of reasoning: a changed input can invalidate dependent outputs, while unchanged derivations can be reused from a local or binary cache. Build scripts run in a controlled environment, but sandboxing and reproducibility still depend on declared inputs and build behavior. A bottom-up explanation is available in [how Nix builds work](https://jvns.ca/blog/2023/03/03/how-do-nix-builds-work-/) and [Nix from the bottom up](http://www.chriswarbo.net/projects/nixos/bottom_up.html).

## Inspecting derivations below the package helper layer

Most users should write packages through `stdenv.mkDerivation` or language-specific builders, but inspecting the low-level derivation clarifies what Nix will actually execute: builder path, arguments, environment, input derivations, and outputs. The newer `nix derivation` interface can expose or accept structured derivation data, while the store still records derivations in its internal representation. Use low-level construction as a learning or debugging tool, not as a shortcut around established builders. Reference: [writing a derivation by hand](https://fzakaria.com/2025/03/23/nix-derivations-by-hand).
