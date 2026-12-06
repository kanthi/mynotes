# NixCon 2026: Nix core, builds and stores

Standard Nix derivations are **input-addressed**: a package's `/nix/store` path is derived solely from the hashes of its inputs, build script, and environment variables. If an upstream header comment changes or a compiler flag is reordered without changing the compiled binary, every downstream package in the dependency graph still gets a new store path and must be rebuilt. Nix core work across 2025–2026 focuses on eliminating those cascading rebuilds with content-addressed derivations, removing Import-From-Derivation with dynamic derivations, and hardening remote binary caches.

## Input-addressed vs content-addressed derivations

In an input-addressed build, `nix-instantiate` computes each output path before the builder ever runs:

```text
outPath = hash("output:out:" + sha256(drv_with_input_paths) + ":/nix/store:" + name)
```

Because `outPath` depends on the hash of the `.drv` file, any upstream change—even one that produces a byte-for-byte identical library—propagates a different `outPath` to every dependent `.drv`, forcing a full world rebuild.

With **content-addressed (CA) derivations** (`experimental-features = ca-derivations`), a derivation's output path is computed *after* the build finishes from the hash of its actual output NAR (and its runtime references):

![Comparison of input-addressed derivations propagating output-hash changes downstream versus content-addressed derivations stopping rebuilds when outputs are byte-identical](../../images/diagram-nixos-ca-derivations.svg)

### How CA derivations achieve early cutoff

1. **Placeholder paths during build**: Because the final output hash is unknown before the build runs, Nix substitutes deterministic placeholder strings (`/1rz4g4znpzjwh1xymhjpm42vipw92pr73vdgl6xs1hyrcnss0l3a`) in environment variables (`$out`) and `.drv` references.
2. **Self-reference rewriting**: Once the builder finishes, Nix hashes the output tree, computes the content-addressed store path, rewrites any occurrences of the placeholder inside the output files to the final store path, and moves the result into `/nix/store`.
3. **Realisations database**: Nix records a mapping `(drvOutputHash, outputName) -> finalOutPath` in the local SQLite `Realisations` table (and optionally signs and uploads it to a binary cache).
4. **Early cutoff**: When an upstream dependency rebuilds and produces the same `finalOutPath` as before, downstream derivations resolve to the *exact same* input store paths and hit the local store or binary cache immediately instead of rebuilding.

To opt a derivation into content-addressing in NixOS or a flake:

```nix
{ pkgs ? import <nixpkgs> {} }:
pkgs.stdenv.mkDerivation {
  pname = "ca-example";
  version = "1.0.0";
  __contentAddressed = true;
  outputHashMode = "recursive";
  outputHashAlgo = "sha256";

  dontUnpack = true;
  buildPhase = ''
    mkdir -p $out/bin
    cat > $out/bin/hello <<'EOF'
    #!/bin/sh
    echo "hello from content-addressed store"
    EOF
    chmod +x $out/bin/hello
  '';
}
```

Enable CA derivations on a host or builder with:

```nix
{
  nix.settings.experimental-features = [ "nix-command" "flakes" "ca-derivations" ];
}
```

See [content-addressed derivations](../08-internals/05-ca-derivations.md) and [store path computation](../08-internals/03d-store-path-computation.md) for the exact hash formulas.

## Dynamic derivations

Language ecosystems such as Rust (`Cargo.lock`), Haskell, and Bazel already compute fine-grained build graphs, but translating those graphs into Nix traditionally required either code-generation tools (`crate2nix`) or Import-From-Derivation (IFD), which blocks evaluation.

**Dynamic derivations** (`experimental-features = dynamic-derivations ca-derivations`) allow a derivation to output a `.drv` file itself. A downstream consumer can depend on an output of that generated derivation without the Nix evaluator ever running the first stage during evaluation:

```nix
{ pkgs }:
let
  # Stage 1: produces a .drv file inside $out
  planDrv = pkgs.runCommand "plan.drv" {
    __contentAddressed = true;
    outputHashMode = "text";
    outputHashAlgo = "sha256";
  } ''
    # Build-time generator writes a valid ATerm .drv to $out
    ...
  '';
in
# Stage 2: builtins.outputOf resolves the generated derivation at build time
builtins.outputOf planDrv "out"
```

Because `builtins.outputOf` defers resolution until the build phase, `nix eval` completes without invoking `nix-daemon` builds, preserving pure, parallel evaluation.

> [!NOTE]
> Dynamic derivations require `ca-derivations` because the `.drv` generated at build time does not exist when `nix-instantiate` computes input addresses.

## Store daemon, binary caches, and signing

The `nix-daemon` process is the sole writer to `/nix/store` and `/nix/var/nix/db/db.sqlite`. Clients communicate over `/nix/var/nix/daemon-socket/socket` using a binary RPC protocol (see [the store daemon](../08-internals/03-store-daemon.md)).

### Signing and serving binary caches

Every binary cache entry consists of a `.narinfo` metadata file and a compressed `.nar` archive (zstd or xz). Unprivileged clients can only fetch store paths from a substituter if the `.narinfo` carries a valid Ed25519 signature matching `nix.settings.trusted-public-keys`.

Generate a signing keypair and sign a closure locally:

```bash
# Generate secret and public keys (store secret-key with 0400 permissions)
nix key generate-secret --key-name cache.example.org-1 > cache-priv-key.pem
nix key convert-secret-to-public < cache-priv-key.pem > cache-pub-key.pem

# Sign all paths in a built closure
nix store sign --recursive --key-file ./cache-priv-key.pem ./result
```

Configure NixOS hosts to trust and query the cache:

```nix
{
  nix.settings = {
    substituters = [
      "https://cache.nixos.org"
      "https://cache.example.org"
    ];
    trusted-public-keys = [
      "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
      "cache.example.org-1:YOUR_BASE64_PUBLIC_KEY_HERE="
    ];
    # Avoid long stale negative lookups when CI pushes fresh builds
    narinfo-cache-negative-ttl = 60;
  };
}
```

> [!TIP]
> The default `narinfo-cache-negative-ttl` is `3600` seconds (1 hour). If a developer runs `nix build` seconds before CI finishes uploading to your cache, Nix caches the 404 for an hour and rebuilds locally. Lowering it to `30`–`60` seconds eliminates stale cache misses in fast CI loops.

### Modern store backends

- **Harmonia / Attic / Nix-serve-ng**: Rust-based binary cache servers that stream NARs directly from `/nix/store` (Harmonia) or deduplicate chunks into S3-compatible object storage (Attic), replacing the legacy Perl `nix-serve`.
- **`local-overlay-store`**: Mounts an upper read-write layer over a read-only base `/nix/store` (useful for ephemeral CI workers and container builds that share a pre-warmed base store without copying gigabytes).

## Failure modes in builds and stores

- **Non-deterministic builds breaking CA early cutoff**: If a CA derivation embeds `__DATE__`, `uname -r`, or random UUIDs into its output, every build produces a different `narHash`. Early cutoff never triggers, and rebuilding the derivation twice with `nix build --rebuild` fails with a content mismatch. Strip timestamps (`SOURCE_DATE_EPOCH`) and normalize metadata.
- **Missing realisation signatures on CA caches**: Fetching a CA derivation from a remote cache requires both the NAR and the signed `.doi` (realisation) record. If a cache server only proxies `.narinfo` files without forwarding realisations, clients fall back to local builds.
- **SQLite lock contention on shared builders**: Dozens of concurrent `nix-daemon` worker connections hammering `db.sqlite` on slow spinning disks cause `database is locked` stalls. Place `/nix/var/nix/db` on NVMe storage and tune `max-jobs` and `cores` so CPU saturation does not starve daemon I/O.
- **Orphaned `.lock` files or full `/nix/store`**: Interrupted builds or uncollected GC roots (`/nix/var/nix/gcroots/auto`) fill disk space silently. Schedule `nix.gc.automatic = true;` and `nix.optimise.automatic = true;` (hardlinking identical files in `/nix/store`).
