---
title: Nix performance
---

# Nix performance

Slow Nix workflows stem from three distinct phases: **evaluation** (turning `.nix` expressions into `.drv` files), **store and daemon I/O** (querying binary caches, hashing inputs, and copying closures), and **derivation builds** (compiling and linking inside the sandbox). Optimizing the wrong phase wastes effort: throwing more CPU cores at `nix build` does nothing if a single-threaded evaluator spends 40 seconds copying attribute sets or blocking on Import From Derivation (IFD).

## Measuring where time goes

Before changing expressions or `nix.conf`, isolate whether the bottleneck is evaluation, substitution, or local compilation.

```bash
# 1. Measure pure evaluation time and heap statistics without building anything
NIX_SHOW_STATS=1 nix eval --raw .#nixosConfigurations.edge01.config.system.build.toplevel.drvPath

# 2. Measure evaluation with call-site profiling
NIX_SHOW_STATS=1 NIX_COUNT_CALLS=1 nix eval --raw .#packages.x86_64-linux.default.drvPath 2>&1 | head -n 40

# 3. Time evaluation vs build separately
time nix build --dry-run .#nixosConfigurations.edge01.config.system.build.toplevel
time nix build .#nixosConfigurations.edge01.config.system.build.toplevel
```

`NIX_SHOW_STATS=1` prints total evaluation time, GC cycles, heap allocations, number of thunks created/evaluated, and attribute lookups. If `time nix eval` dominates, the problem is Nix language code, excessive `import` calls, or IFD. If `nix build --dry-run` is fast but `nix build` stalls before compiling, the bottleneck is `narinfo` lookups or binary cache substitution (covered in [Eval and daemon traffic](03b-eval-daemon-traffic.md)).

> [!TIP]
> In CI or on large monorepos, pass `--eval-cache` (enabled by default for flakes) and inspect `~/.cache/nix/eval-cache-v*` if repeated `nix flake check` or `nix eval` calls seem uncached. Pure flake outputs are cached by input lock hash, whereas `--impure` disables the eval cache completely.

## Evaluator bottlenecks and fixes

The Nix evaluator (see [Evaluator internals](01-evaluator.md)) is a lazy, single-threaded interpreter using Boehm GC. Several common idioms defeat laziness or trigger quadratic allocation.

### Repeated `import <nixpkgs>` and `pkgs` re-instantiation

Calling `import inputs.nixpkgs { inherit system; }` inside every submodule, overlay, or helper file forces Nix to evaluate the entire Nixpkgs fixed point multiple times, multiplying memory usage by the number of imports.

```nix
# Slow: each host or module re-instantiates nixpkgs independently
{
  nixosConfigurations.web01 = nixpkgs.lib.nixosSystem {
    modules = [
      { nixpkgs.pkgs = import nixpkgs { system = "x86_64-linux"; overlays = [ myOverlay ]; }; }
    ];
  };
}
```

Instantiate `pkgs` once per `system` and pass it down, or configure `nixpkgs.overlays` at a single top-level module so `nixosSystem` constructs `pkgs` once. For `nixosTest` suites, sharing `node.pkgs = pkgs;` prevents each virtual machine node from re-evaluating Nixpkgs.

### Quadratic attribute set updates (`//`) and list concatenation (`++`)

In Nix, `a // b` copies the entire attribute map of `a` into a new allocation, and `listA ++ listB` allocates a new list of length `|listA| + |listB|`. Using either inside `builtins.foldl'` or recursive functions turns $O(N)$ transformations into $O(N^2)$ heap churn.

```nix
# Slow: O(N^2) attrset copying
let
  badMap = builtins.foldl' (acc: name: acc // { ${name} = mkEntry name; }) {} names;
in
# Fast: O(N log N) single listToAttrs allocation
let
  goodMap = builtins.listToAttrs (map (name: { inherit name; value = mkEntry name; }) names);
in
  goodMap
```

Similarly, replace recursive `++` accumulation with `builtins.concatLists` (or `lib.concatMap`), which computes the total length once and copies elements in a single pass.

### Import From Derivation (IFD)

IFD occurs when evaluation reads a file produced by a derivation—for example, `builtins.fromJSON (builtins.readFile (pkgs.runCommand ...))`. Because the evaluator cannot continue until the derivation builds, IFD serializes evaluation and build phases, breaks `nix eval` in restricted/sandboxed CI environments, and prevents `nix-eval-jobs` from fanning out across workers.

> [!WARNING]
> Avoid IFD in flake outputs, NixOS modules, and `nixpkgs` overlays. Generate lockfile-derived Nix or JSON artifacts ahead of time (for example, `Cargo.lock` parsed directly with `builtins.fromTOML`, or checked-in generated files verified in CI) instead of running converters at evaluation time.

### Source filtering with `lib.fileset`

Passing `./.` directly to `src` in a flake or derivation copies the entire repository—including `.git`, `target/`, `node_modules/`, and build artifacts—into `/nix/store` on every evaluation, invalidating the derivation hash whenever an unrelated file changes.

```nix
{ lib, stdenv }:
stdenv.mkDerivation {
  pname = "api-server";
  version = "1.4.0";
  # Only files tracked in this fileset enter /nix/store
  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      ./src
      ./Cargo.toml
      ./Cargo.lock
    ];
  };
}
```

`lib.fileset` evaluates lazily in pure Nix without invoking external filters per file, keeps store copies small, and eliminates spurious cache misses when `README.md` or CI workflows change. For the exact cost model of `builtins.readFile` and path hashing, see [Builtins and readFile evaluation cost](03c-builtins-readfile-eval-cost.md).

## Scaling evaluation and memory

On large NixOS fleets (dozens of hosts or thousands of packages), a single `nix` process can hit 8–16 GB of RSS because Boehm GC rarely returns freed pages to the OS and retains thunk graphs across attributes.

### Tuning Boehm GC and evaluator settings

```bash
# Pre-allocate a larger initial heap to cut GC stop-the-world frequency during big evals
GC_INITIAL_HEAP_SIZE=1G nix build .#nixosConfigurations.prod-gw.config.system.build.toplevel
```

If evaluation runs out of memory on constrained builders, `GC_INITIAL_HEAP_SIZE` should not be set too high; instead, split evaluation across processes.

### Parallel evaluation with `nix-eval-jobs`

`nix flake check` evaluates every output sequentially in one process. In production CI, use `nix-eval-jobs` to spawn isolated worker processes, cap memory per worker, and emit `.drv` paths as a JSON stream for `nix-fast-build` or remote builders.

```bash
# Evaluate all flake checks in parallel with 4 workers and a 4 GB memory cap per worker
nix-eval-jobs \
  --flake .#checks.x86_64-linux \
  --workers 4 \
  --max-memory-size 4096 \
  --gc-roots-dir /tmp/eval-gc-roots
```

Each worker evaluates a subset of attributes in its own address space and exits cleanly, preventing memory accumulation across unrelated hosts or packages.

## Store, daemon, and binary cache tuning

Once `.drv` paths are computed, `nix-daemon` checks local store paths and queries configured `substituters` (see [The store and daemon](03-store-daemon.md)).

### Daemon settings in `/etc/nix/nix.conf`

On NixOS, configure these under `nix.settings`:

```nix
{
  nix.settings = {
    # Parallelism: match physical cores; set max-jobs = "auto"
    max-jobs = "auto";
    cores = 0; # 0 means use all available cores per build

    # Binary cache throughput
    http-connections = 50;
    max-substitution-jobs = 16;

    # Cache negative narinfo lookups briefly so transient cache outages do not stick
    narinfo-cache-negative-ttl = 60;
    narinfo-cache-positive-ttl = 3600;

    # Keep build dependencies and outputs only on dedicated CI/dev boxes
    keep-outputs = true;
    keep-derivations = true;
  };
}
```

### Store deduplication: `auto-optimise-store` vs periodic `nix store optimise`

Enabling `nix.settings.auto-optimise-store = true` instructs the daemon to hardlink identical files into `/nix/store/.links` on every store write. On high-IOPS NVMe drives this is usually cheap, but on slower storage, ZFS with deduplication/compression, or heavy CI builders unpacking thousands of small files (such as `node_modules` or Python wheels), per-file hardlinking adds measurable latency. On those hosts, disable `auto-optimise-store` and run `nix.optimise.automatic = true` on a nightly systemd timer instead.

## Failure-mode analysis

| Symptom | Root cause | Diagnostic & fix |
| :--- | :--- | :--- |
| `nix eval` hits OOM (exit 137) | Single process evaluating many NixOS hosts or huge `pkgs` overlays | Split evaluation with `nix-eval-jobs --workers N --max-memory-size 4096`; eliminate duplicate `import nixpkgs` |
| `nix build` hangs for minutes before output | `narinfo` queries timing out against an unreachable substituter | Check `substituters` order and `connect-timeout`; test with `--option substituters https://cache.nixos.org` |
| Cache misses despite unchanged source | `src = ./.` hashing untracked or generated files (`.git`, logs) | Switch to `lib.fileset.toSource` to whitelist build inputs explicitly |
| Missing cache hit after transient 503 | Default `narinfo-cache-negative-ttl` (3600s) cached a 404/503 from a mirror | Lower `narinfo-cache-negative-ttl = 60` or pass `--refresh` for a one-off bypass |
| CI build serializes on one core | IFD inside module or package expression | Remove `builtins.readFile` on derivation outputs; check in or parse lockfiles directly |
