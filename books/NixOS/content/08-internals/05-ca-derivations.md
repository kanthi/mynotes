---
title: Content-addressed derivations (awareness)
---

# Content-addressed derivations (awareness)

Standard Nix derivations are **input-addressed (IA)**: the output store path `/nix/store/<hash>-name` is computed before the build runs by hashing the `.drv` file—its builder, environment variables, and all transitive input hashes (see [Store path computation](03d-store-path-computation.md)). If a comment changes in `gcc` or `glibc`, its `.drv` hash changes, forcing every downstream package in the dependency graph to rebuild even when the compiled binary output is byte-for-byte identical.

**Content-addressed (CA) derivations** invert this relationship: the output store path is derived from the cryptographic hash of the *produced output itself*, not the inputs that built it.

## How content-addressed derivations work

In a CA derivation (`__contentAddressed = true`), Nix does not know the final `/nix/store/...` path until the builder finishes. Execution follows a four-step pipeline:

1. **Placeholder paths during build**: Before launching the sandbox, Nix generates deterministic placeholder paths (for example, `/1rz4g4znpzjwh1xymhjpm42vipw9059zg5939hw66g...`) for `$out` and any CA dependencies.
2. **Build and hash**: The builder writes artifacts to `$out`. Once it exits, Nix hashes the output (using NAR serialization for `recursive` mode) and computes the true content-addressed store path.
3. **Self-reference rewriting**: Nix scans the output for placeholder strings and rewrites them in place to the final store path, then registers the path in `/nix/store`.
4. **Realisation mapping**: Because future evaluations still start from input-addressed `.drv` graphs, Nix records a **realisation**—a signed mapping `(drvHash, outputName) -> contentAddressedStorePath`—in the local SQLite database (`/nix/var/nix/db/db.sqlite`) and publishes it to binary caches alongside `.narinfo` files.

### Early cutoff in practice

Suppose package `libfoo` is patched so a comment changes in `foo.c`, but the compiled `libfoo.so` is identical.

- **Input-addressed**: `libfoo` gets a new `/nix/store/` hash. Downstream `app` sees a changed input hash, gets a new `.drv` hash, and must recompile and relink.
- **Content-addressed**: `libfoo` rebuilds, produces the exact same `libfoo.so`, and resolves to the *existing* content-addressed store path. When Nix evaluates `app`, it resolves `libfoo` to that same store path, finds the matching realisation already present, and skips rebuilding `app` entirely.

## Enabling and testing CA derivations

CA derivations remain an experimental feature in Nix (`ca-derivations`) in 2025–2026. You can enable them locally to test early cutoff on self-contained builds without converting an entire NixOS host.

```nix
# flake.nix — minimal runnable CA derivation test
{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { nixpkgs, ... }: let
    system = "x86_64-linux";
    pkgs = nixpkgs.legacyPackages.${system};
  in {
    packages.${system}.ca-demo = pkgs.stdenv.mkDerivation {
      pname = "ca-demo";
      version = "1.0.0";
      __contentAddressed = true;
      outputHashMode = "recursive";
      outputHashAlgo = "sha256";
      dontUnpack = true;

      # Changing COMMENT does not alter the installed binary/text output
      COMMENT = "rebuild-trigger-v1";

      installPhase = ''
        mkdir -p $out/bin
        cat > $out/bin/hello <<'EOF'
        #!/bin/sh
        echo "identical output"
        EOF
        chmod +x $out/bin/hello
      '';
    };
  };
}
```

Build and inspect the resulting realisation:

```bash
# Enable experimental feature for this invocation
nix --extra-experimental-features "nix-command flakes ca-derivations" build .#ca-demo
readlink -f result

# Query the stored realisation mapping
nix --extra-experimental-features "nix-command flakes ca-derivations" \
  realisation info .#ca-demo
```

If you change `COMMENT = "rebuild-trigger-v2"` and rebuild, `ca-demo` will re-run `installPhase`, produce the identical NAR hash, and resolve to the exact same `/nix/store/...-ca-demo-1.0.0` path printed by `readlink -f result`.

> [!NOTE]
> Content-addressed derivations are distinct from **fixed-output derivations (FODs)** used by `fetchurl` or `fetchFromGitHub`. An FOD requires you to declare the exact expected `hash` up front before building; a CA derivation declares only the hashing *algorithm* (`sha256`) and discovers the hash after the build completes.

## Why CA derivations are not the universal default

Despite the theoretical appeal of early cutoff and trustless binary caches, production NixOS deployments in 2025–2026 largely stay on input-addressed derivations for several practical reasons:

- **Non-deterministic builds break the promise**: Compilers and linkers frequently embed timestamps, build IDs, random LTO/PGO symbols, or `__FILE__` paths into binaries. If a build is non-deterministic, two builds of the same source produce *different* CA paths, defeating early cutoff and causing realisation churn.
- **Incomplete `nixpkgs` determinism**: While `nixpkgs` has made major strides toward bit-for-bit reproducibility, thousands of packages still exhibit minor non-determinism across CPU microarchitectures, parallelism levels (`$NIX_BUILD_CORES`), or embedded store paths.
- **Binary cache and Hydra ecosystem gaps**: Standard binary caches and many third-party cache servers (and tools like `nix-eval-jobs` or older `cachix`/`attic` versions) assume IA `.narinfo` lookups. Serving CA realisations requires `/realisations/` endpoint support and signing of realisation records, not just NARs.
- **Mixed IA/CA graphs**: Mixing IA and CA derivations can still force rebuilds at the boundary when an IA package depends on a CA output whose placeholder or drv-path changes.
- **Storage and DB complexity**: Realisations add another layer of indirection in the store database (see [The store and daemon](03-store-daemon.md)), complicating garbage collection and remote store copying.

> [!IMPORTANT]
> Treat CA derivations as an **awareness topic and targeted optimization** rather than a production baseline for `nixosConfigurations`. Avoid flipping `ca-derivations` globally on production fleets or shared caches unless every derivation in your closure is verified deterministic and your binary cache explicitly supports CA realisations.

## Failure-mode analysis

| Failure mode | Cause | Mitigation |
| :--- | :--- | :--- |
| Cache miss / unexpected rebuild on identical inputs | Non-deterministic build output (timestamps, `SOURCE_DATE_EPOCH` unset, parallel race) | Audit with `diffoscope` or `nix build --check` to locate non-deterministic artifacts |
| `error: experimental Nix feature 'ca-derivations' is disabled` | Client or remote builder `nix-daemon` lacks `ca-derivations` in `experimental-features` | Ensure both local `nix.conf` and every remote builder's `nix.settings.experimental-features` enable `ca-derivations` |
| Binary cache fails to substitute CA output | Substituter does not serve `/realisations/<drv-output>.doi` metadata | Verify cache server version supports CA realisations before relying on it in CI |
| Broken binary after placeholder rewrite | Tool compressed or encoded `$out` path (e.g., inside a ZIP/gzip or binary without fixed-length string) | Ensure build outputs do not compress or obfuscate `$out` references; placeholder rewriting only replaces plain-text occurrences |

## Content-addressed derivations in context

Content-addressed (CA) derivations aim to identify outputs by their realized content rather than only by an input-derived path. This can improve substitution and sharing when distinct derivations produce identical outputs, but it changes assumptions in path computation, dependency references, and trust. Treat CA support as an evolving Nix feature: check the implementation and experimental status of the Nix version in use, and do not assume every ecosystem tool or cache handles it identically. Background: [demystifying Nix's intensional model](https://fzakaria.com/2025/03/08/demystifying-nix-s-intensional-model).
