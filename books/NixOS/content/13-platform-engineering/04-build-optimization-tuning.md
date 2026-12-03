---
title: Build Optimization and Performance Tuning
---

# Build Optimization and Performance Tuning

Nix build latency breaks down into three distinct phases: **evaluation** (turning `.nix` expressions into `.drv` files), **scheduling and substitution** (checking caches and dispatching builds), and **realization** (compiling inside sandboxes and hashing outputs). Optimizing only compiler flags misses bottlenecks in evaluator memory, daemon lock contention, and synchronous cache uploads.

## Evaluation Performance

The Nix evaluator is single-threaded per invocation and lazy, but instantiating `nixpkgs` repeatedly or scanning large directories can dominate total wall-clock time.

### Avoid Repeated `nixpkgs` Instantiation

Calling `import inputs.nixpkgs { inherit system; }` inside every package or sub-module forces Nix to re-evaluate the entire Nixpkgs attribute tree multiple times. Instantiate `pkgs` once per system and pass it down, or read `inputs.nixpkgs.legacyPackages.${system}` when no custom `config` or `overlays` are required:

```nix
# Fast: legacyPackages reuses a single evaluated Nixpkgs instance per system
let
  pkgs = inputs.nixpkgs.legacyPackages.${system};
in
  pkgs.hello
```

When overlays are mandatory, apply them in one central place (for example, `_module.args.pkgs` in `flake-parts`) rather than per-derivation `pkgs.extend`.

### Parallel Evaluation with `nix-eval-jobs`

Standard `nix flake check` evaluates every output sequentially in one process, which can exhaust RAM or stall on a single slow evaluation. `nix-eval-jobs` spawns isolated worker processes with explicit memory caps:

```bash
nix-eval-jobs \
  --flake .#checks.x86_64-linux \
  --workers 8 \
  --max-memory-size 4096 \
  --gc-roots-dir /tmp/eval-gc-roots
```

If a worker exceeds `--max-memory-size` (4096 MB here), `nix-eval-jobs` recycles it cleanly without crashing the entire CI evaluation job.

### Evaluation Caching

Nix caches pure flake evaluation results in `~/.cache/nix/eval-cache-v*`. Ensure `eval-cache = true` (the default) is not disabled in CI environments, and persist `~/.cache/nix` across ephemeral runner invocations if you evaluate large NixOS fleets repeatedly.

## Parallelism and Resource Allocation

Nix exposes two primary concurrency knobs: `max-jobs` (how many independent derivations run simultaneously) and `cores` (how many threads each derivation's build system may spawn via `NIX_BUILD_CORES`).

Setting both to maximum values causes severe **N × M thread explosion**: on a 16-core builder, `max-jobs = 16` paired with `cores = 16` allows up to 256 concurrent `cc1plus` or `rustc` processes, triggering OOM kills and context-switch thrashing.

Configure `nix.settings` based on workload profile:

```nix
# Balanced configuration for a 16-core / 64 GB RAM shared builder
{
  nix.settings = {
    # Run up to 4 derivations concurrently, each using up to 4 cores (max 16 threads)
    max-jobs = 4;
    cores = 4;

    # Trigger garbage collection automatically when free disk drops below 10 GB
    min-free = 10 * 1024 * 1024 * 1024;
    max-free = 30 * 1024 * 1024 * 1024;
  };
}
```

> [!IMPORTANT]
> When `max-jobs` is `"auto"`, Nix sets it to the number of logical CPUs. Always pair `max-jobs = "auto"` with a bounded `cores` value (such as `2` or `4`), or set `max-jobs = 2` with `cores = 0` (all cores) for workloads dominated by single massive C++/Rust builds.

### Build Directory Placement (`tmpfs` vs. NVMe)

Nix unpacks sources and writes intermediate object files inside `/tmp/nix-build-*` (or `build-dir` if configured). On machines with abundant RAM (128 GB+), mounting `/tmp` on `tmpfs` eliminates disk I/O for thousands of small compiler temporaries. On memory-constrained machines (16–32 GB), a `tmpfs` `/tmp` can be exhausted by a single Rust or kernel build, crashing the derivation with `No space left on device`.

For NVMe-backed builders, keep `build-dir` on a dedicated fast filesystem rather than `tmpfs`, and use `zramSwap.enable = true` to absorb transient memory spikes.

## Incremental Language Builds Without Impurity

Because Nix sandboxes discard `/tmp` after each build, naive `buildRustPackage` or `buildGoModule` derivations recompile every dependency from scratch whenever one line of application code changes. Breaking builds into **dependency-only** and **workspace** derivations restores incremental speed while preserving full sandbox purity:

- **Rust**: Use `crane` (`craneLib.buildDepsOnly`) to compile all `Cargo.lock` crates into a cached artifact, then pass `cargoArtifacts` into `craneLib.buildPackage`. Editing `src/main.rs` only recompiles your crate.
- **Go**: `buildGoModule` separates `vendorHash` (fetching `go.mod` dependencies into a fixed-output derivation) from the main build; keep `proxyVendor = true` when vendor tarballs grow large.
- **Node.js / TypeScript**: Tools like `buildNpmPackage` or `pnpm.fetchDeps` cache `node_modules` in a fixed-output derivation keyed by `package-lock.json` or `pnpm-lock.yaml`.

> [!CAUTION]
> Enabling `ccache` inside Nix via `impure` sandbox exceptions breaks bit-for-bit reproducibility and can poison shared binary caches with host-specific compiler artifacts. Prefer language-level dependency splitting (`crane`, `buildGoModule`) over shared mutable `ccache` directories.

## Remote Builders and Cache Pipelines

Offloading builds to a dedicated build farm requires careful tuning so network latency and synchronous uploads do not erase builder speedups.

### Remote Builder Configuration

Define remote builders in `nix.buildMachines` with explicit `speedFactor`, `maxJobs`, and `supportedFeatures`:

```nix
{
  nix.distributedBuilds = true;
  nix.buildMachines = [
    {
      hostName = "builder-01.internal";
      sshUser = "nix-builder";
      sshKey = "/etc/nix/builder_ed25519";
      systems = [ "x86_64-linux" "aarch64-linux" ];
      protocol = "ssh-ng";
      maxJobs = 8;
      speedFactor = 4;
      supportedFeatures = [ "nixos-test" "benchmark" "big-parallel" "kvm" ];
    }
  ];

  # Let remote builders fetch inputs directly from cache.nixos.org
  # instead of uploading everything from the client over SSH
  nix.extraOptions = ''
    builders-use-substitutes = true
  '';
}
```

Setting `builders-use-substitutes = true` is critical: without it, your laptop must download every build dependency and upload it over SSH to the remote builder before compilation even starts.

### Asynchronous Cache Uploads with `post-build-hook`

Uploading build outputs to S3 or an HTTP cache synchronously inside a CI step blocks the pipeline until every NAR is compressed and transferred. Instead, configure `post-build-hook` on builders to enqueue store paths into a background uploader, or run a daemon like Harmonia that serves directly from the builder's `/nix/store`:

```nix
{
  nix.settings.post-build-hook = "/etc/nix/upload-to-cache.sh";
}
```

```bash
#!/usr/bin/env bash
set -euo pipefail
# Enqueue paths for an asynchronous uploader service rather than blocking nix-daemon
if [ -n "${OUT_PATHS:-}" ]; then
  printf '%s\n' $OUT_PATHS >> /var/lib/nix-upload-queue/pending.txt
fi
```

### Store Deduplication

`/nix/store` accumulates identical files across slightly different derivations (for example, duplicate headers or license files across two `glibc` minor versions). Enable `nix.settings.auto-optimise-store = true` to hardlink identical files automatically on registration, or run `nix store optimise` periodically during maintenance windows.

## Common Failure Modes

- **Synchronous `post-build-hook` timeouts**: Running `nix copy --to s3://...` directly inside `post-build-hook` holds the `nix-daemon` build slot open until the network upload finishes. If S3 throttles or stalls, every subsequent derivation queues behind it. Always decouple the upload via a local queue or serve directly from the store with Harmonia.
- **Negative narinfo cache poisoning**: Nix caches HTTP 404 responses from substituters for `narinfo-cache-negative-ttl` seconds (default 3600). If a developer checks a store path before CI finishes uploading it, their machine will not re-check the cache for an hour unless `narinfo-cache-negative-ttl` is lowered (for example, to `60`) or `--refresh` is passed.
- **Btrfs / ZFS + `auto-optimise-store` lock contention**: On filesystems with slow metadata transactions, `auto-optimise-store = true` can stall parallel `nix-daemon` workers during mass unpacking. Disable `auto-optimise-store` during heavy CI runs and schedule `nix store optimise` via a systemd timer instead.
