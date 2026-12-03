---
title: Monorepo Strategies with Nix
---

# Monorepo Strategies with Nix

A Nix monorepo combines application source code, infrastructure modules, development shells, and deployment targets inside a single version-controlled tree. At small scale, a single `flake.nix` at the repository root is straightforward. Once a repository grows past a dozen services, multiple target architectures, and dozens of contributors, naive monorepo layouts hit severe bottlenecks: full-tree copies into `/nix/store` on every evaluation, lockfile merge conflicts, and CI pipelines that rebuild unaffected services.

Effective Nix monorepo architecture isolates evaluation boundaries, narrows source-tree inputs with filesets, and computes affected derivations from the build graph rather than brittle file-path globs.

## Why Naive Monorepos Stall

By default, evaluating a flake copies the entire Git-tracked working tree into `/nix/store` before Nix reads a single attribute. In a 2 GB monorepo containing documentation, frontend assets, and twenty backend services, editing one line in `docs/architecture.md` forces Nix to re-hash and copy the entire repository, invalidating the input path of every derivation that references `self`.

Three distinct costs compound as the repository grows:

1. **Source copying overhead**: `builtins.fetchGit` (implicit for flake roots) creates a new store path whenever any tracked file changes.
2. **Evaluation memory and time**: Importing `nixpkgs` repeatedly per package or per system multiplies evaluator heap usage.
3. **CI over-building**: Without derivation-graph diffing, CI either runs `nix flake check` across the entire matrix or relies on hand-maintained path filters that miss transitive Nix module dependencies.

## Structuring the Flake with flake-parts

Splitting a monolithic `flake.nix` into domain-owned modules prevents merge conflicts and keeps each service team's outputs self-contained. The `flake-parts` framework models a flake using the same NixOS module system (`imports`, `options`, `config`) that manages system configurations.

```nix
# flake.nix
{
  description = "Platform monorepo";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    flake-parts.url = "github:hercules-ci/flake-parts";
  };

  outputs = inputs@{ flake-parts, ... }:
    flake-parts.lib.mkFlake { inherit inputs; } {
      systems = [ "x86_64-linux" "aarch64-linux" "aarch64-darwin" ];

      imports = [
        ./nix/nixpkgs.nix
        ./services/auth/flake-module.nix
        ./services/billing/flake-module.nix
        ./infra/nixos/flake-module.nix
      ];
    };
}
```

Each service owns a `flake-module.nix` next to its source code. Inside that module, `perSystem` exposes `pkgs` once per target architecture, while top-level `flake` attributes declare host configurations or shared NixOS modules:

```nix
# services/auth/flake-module.nix
{ ... }:
{
  perSystem = { pkgs, self', ... }: {
    packages.auth-api = pkgs.callPackage ./package.nix { };

    checks.auth-api-lint = pkgs.runCommand "auth-api-lint" {
      nativeBuildInputs = [ pkgs.golangci-lint ];
    } ''
      cp -r ${./src} src
      cd src
      golangci-lint run
      touch $out
    '';

    devShells.auth = pkgs.mkShell {
      inputsFrom = [ self'.packages.auth-api ];
      packages = [ pkgs.sqlc pkgs.goose ];
    };
  };
}
```

> [!TIP]
> Configure `pkgs` once in a shared module using `perSystem = { system, ... }: { _module.args.pkgs = import inputs.nixpkgs { inherit system; overlays = [ ... ]; }; };`. Avoid calling `import nixpkgs { ... }` inside individual service modules, which instantiates separate copies of Nixpkgs and multiplies evaluation RAM.

### Partitioning Development and Production Inputs

In large repositories, developer tooling (formatters, linters, documentation generators, heavy test harnesses) adds inputs to `flake.lock` that production servers and release builds never need. `flake-parts` supports `partitionedAttrs` via `flake-parts.flakeModules.partitions`, allowing a `dev/` sub-flake to hold `devShells` and `checks` while the root `flake.nix` stays minimal:

```nix
# flake.nix (partitioned)
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    flake-parts.url = "github:hercules-ci/flake-parts";
  };

  outputs = inputs@{ flake-parts, ... }:
    flake-parts.lib.mkFlake { inherit inputs; } {
      imports = [ flake-parts.flakeModules.partitions ];
      systems = [ "x86_64-linux" "aarch64-linux" ];

      partitionedAttrs = {
        checks = "dev";
        devShells = "dev";
      };

      partitions.dev = {
        extraInputsFlake = ./nix/dev;
        module = { ... }: {
          imports = [ ./nix/dev/checks.nix ];
        };
      };
    };
}
```

Production deployments evaluating `nixosConfigurations` never fetch `nix/dev/flake.lock` inputs.

## Narrowing Sources with `lib.fileset`

Even when a service lives in `services/auth/`, referencing `src = ./.;` inside `package.nix` still invalidates the derivation if `services/auth/README.md` or `services/auth/flake-module.nix` changes. Worse, if the derivation sits at the root or uses `self`, any commit anywhere in the repo triggers a rebuild.

Modern Nixpkgs provides `lib.fileset`, which constructs a precise store source from explicit paths and set operations before copying anything to `/nix/store`:

```nix
# services/auth/package.nix
{ lib, buildGoModule }:

let
  fs = lib.fileset;
  sourceFiles = fs.unions [
    ./go.mod
    ./go.sum
    ./cmd
    ./internal
    (fs.fileFilter (file: file.hasExt "sql") ./migrations)
  ];
in
buildGoModule {
  pname = "auth-api";
  version = "0.4.2";

  src = fs.toSource {
    root = ./.;
    fileset = sourceFiles;
  };

  vendorHash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
}
```

`fs.toSource` guarantees two properties:

1. **Minimal store closures**: Only `go.mod`, `go.sum`, `cmd/`, `internal/`, and `.sql` files under `migrations/` are copied.
2. **Fail-fast missing-path errors**: If `./cmd` is renamed or deleted, `lib.fileset` fails at evaluation time with an explicit path error rather than silently building an empty directory.

> [!WARNING]
> `lib.fileset` only sees files tracked by Git when evaluated inside a Git-backed flake. If you create a new source file and forget `git add`, `fs.toSource` omits it without warning. Always stage new files before running `nix build`.

## Single Lockfile vs. Sub-Flakes

Monorepos choose between a single root `flake.lock` and multiple independent sub-flakes (`services/auth/flake.nix`, invoked via `nix build ./services/auth` or `?dir=services/auth`).

| Dimension | Single Root `flake.lock` | Sub-Flakes (`?dir=...`) |
| :--- | :--- | :--- |
| Dependency alignment | Guaranteed single `nixpkgs` across all services | Independent pins; risk of version skew |
| Lockfile contention | Frequent rebase conflicts on `flake.lock` | Isolated per-directory lockfiles |
| Source copying | Copies entire root repo unless using `path:` or lazy-trees | Copies only the sub-flake directory (unless referencing `../`) |
| Cross-service imports | Native Nix attribute references | Requires `inputs.auth.url = "path:../auth"` |

For teams deploying cohesive NixOS fleets and shared libraries, a single root `flake.lock` with `follows` deduplication is strongly preferred. To eliminate duplicate transitive `nixpkgs` inputs from third-party flakes, bind them explicitly:

```nix
inputs = {
  nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  home-manager = {
    url = "github:nix-community/home-manager/release-25.11";
    inputs.nixpkgs.follows = "nixpkgs";
  };
  sops-nix = {
    url = "github:Mic92/sops-nix";
    inputs.nixpkgs.follows = "nixpkgs";
  };
};
```

## Selective CI via Derivation Graph Diffing

Path-based CI triggers (for example, running `auth-api` builds only when `services/auth/**` changes) break in Nix monorepos because a shared overlay, a `nixpkgs` bump in `flake.lock`, or a shared library in `lib/` can alter `auth-api` without touching `services/auth/`.

Instead of guessing affected targets from filenames, evaluate all flake outputs on both the base commit and the PR head, then compare their `.drv` paths with `nix-eval-jobs`:

```bash
#!/usr/bin/env bash
set -euo pipefail

BASE_REF="${1:-origin/main}"

# Evaluate head outputs without building
nix-eval-jobs --flake .#checks.x86_64-linux --workers 4 > head-jobs.jsonl

# Evaluate base outputs in a temporary worktree
WORKTREE="$(mktemp -d)"
trap 'git worktree remove --force "$WORKTREE"' EXIT
git worktree add --detach "$WORKTREE" "$BASE_REF"
nix-eval-jobs --flake "${WORKTREE}#checks.x86_64-linux" --workers 4 > base-jobs.jsonl

# Build only derivations whose drvPath changed or are newly added
python3 - <<'EOF'
import json, subprocess

with open("base-jobs.jsonl") as f:
    base = {j["attr"]: j["drvPath"] for j in map(json.loads, f) if "drvPath" in j}

changed = []
with open("head-jobs.jsonl") as f:
    for job in map(json.loads, f):
        if "error" in job:
            raise SystemExit(f"Eval error in {job['attr']}: {job['error']}")
        attr = job["attr"]
        if base.get(attr) != job["drvPath"]:
            changed.append(job["drvPath"] + "^*")

if changed:
    subprocess.run(["nix", "build", "--no-link", *changed], check=True)
else:
    print("No derivation changes detected.")
EOF
```

Because Nix hashes every input—source filesets, compiler flags, `nixpkgs` revision, and transitive modules—into the `.drv` path, comparing `drvPath` sets is both sound and complete: zero false negatives and zero wasted builds on documentation-only commits.

## Common Failure Modes

- **Diamond `follows` mismatches**: Forcing `inputs.nixpkgs.follows = "nixpkgs"` on a third-party flake that relies on a patched or older API in its own `nixpkgs` pin causes obscure evaluation errors (`attribute 'foo' missing`). Override `follows` selectively and verify with `nix flake check` after every lockfile update.
- **Unbounded `self` references in modules**: Passing `self` into a NixOS module and referencing `${self}/assets/logo.png` couples the entire NixOS closure to the root repository hash. Wrap shared assets in a dedicated `lib.fileset.toSource` derivation so unrelated commits do not trigger host rebuilds.
- **Directory auto-discovery hiding dead modules**: Tools that automatically import every `.nix` file under a directory can silently evaluate half-written experiments. Keep explicit `imports` lists or require a naming convention such as `flake-module.nix` paired with CI evaluation checks.
