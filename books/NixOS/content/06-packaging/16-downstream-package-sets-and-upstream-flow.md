---
title: Downstream Package Sets and Upstream Flow
---

# Downstream Package Sets and Upstream Flow

Organizations running NixOS in production inevitably accumulate packages and fixes that do not yet exist in upstream `nixpkgs`: proprietary internal services, hardware vendor board-support packages, pre-release language toolchains, and emergency bugfix patches. Treating those additions as a permanent fork of `nixpkgs` creates crushing merge conflicts and forfeits upstream binary cache hits. Treating them as a structured downstream package set with a disciplined **carry → upstream → retire** loop keeps your `flake.lock` clean and your binary cache hit rate high.

## Structuring a Downstream Package Set

A maintainable downstream repository separates **new packages** from **modifications to upstream packages**:

```text
company-pkgs/
├── flake.nix
├── flake.lock
├── pkgs/
│   └── by-name/
│       ├── ac/
│       │   └── acme-agent/
│       │       └── package.nix
│       └── op/
│           └── ops-cli/
│               └── package.nix
├── overlays/
│   ├── fixes.nix          # Temporary upstream workarounds (tracked for retirement)
│   └── default.nix        # Combines pkgs/by-name + fixes
└── checks/
    └── stale-overrides.nix
```

Nixpkgs 26.05 provides `lib.packagesFromDirectoryRecursive`, which mirrors `nixpkgs/pkgs/by-name` without maintaining a manual `all-packages.nix` index:

```nix
# overlays/default.nix
{ lib }:
final: prev:
let
  localPackages = lib.packagesFromDirectoryRecursive {
    callPackage = final.callPackage;
    directory = ../pkgs/by-name;
  };
  fixes = import ./fixes.nix final prev;
in
localPackages // fixes
```

When exposing your package set in `flake.nix`, distinguish between `packages` and `legacyPackages`:

- **`packages.<system>`** must be a flat attribute set whose values are strictly derivations (`nix flake check` enforces this). Expose your primary internal deliverables here.
- **`legacyPackages.<system>`** accepts nested attribute sets (such as `python3Packages` or `pkgsCross`) and non-derivation helpers without failing `nix flake check`.
- **`overlays.default`** exposes the composable overlay for downstream NixOS host flakes and developer shells ([Fixing Packages with Overlays](14-overlays-fix-everything.md)).

```nix
{
  description = "Downstream package set";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = nixpkgs.lib.genAttrs systems;
    in
    {
      overlays.default = import ./overlays/default.nix { inherit (nixpkgs) lib; };

      legacyPackages = forAllSystems (system:
        import nixpkgs {
          inherit system;
          overlays = [ self.overlays.default ];
        }
      );

      packages = forAllSystems (system: {
        inherit (self.legacyPackages.${system}) acme-agent ops-cli;
      });
    };
}
```

> [!TIP]
> In consumer flakes (such as fleet NixOS configurations or application repos), always declare `inputs.company-pkgs.inputs.nixpkgs.follows = "nixpkgs";` so your hosts and downstream package set evaluate against a single pinned `nixpkgs` revision rather than evaluating two copies of `nixpkgs`.

## Upstream Branches, Channels, and Staging Cadence

Knowing where your `flake.lock` pin sits in Nixpkgs' branch topology prevents wasted work and surprise mass rebuilds:

| Branch / Channel | Purpose | Rebuild Characteristics | When to Track Downstream |
| :--- | :--- | :--- | :--- |
| **`nixos-26.05`** | Stable release branch; receives bugfixes and security backports | Low churn; high binary cache stability | Production servers, appliances, long-lived hosts |
| **`nixos-unstable`** | Rolling branch gated by Hydra `tested` jobset (NixOS VM tests pass) | Moderate churn; advances every few days | Developer workstations, CI tooling, fast-moving services |
| **`nixpkgs-unstable`** | Rolling branch gated only by package builds (no NixOS VM tests) | Higher churn; packages may land before NixOS module fixes | Standalone CLI/library packaging on macOS or non-NixOS Linux |
| **`staging` / `staging-next`** | Batching branch for mass-rebuild PRs (`stdenv`, `openssl`, `glibc`, `llvm`) | Massive rebuilds; not cached until merged to `master` | Never pin in production; target PRs here when modifying `stdenv` |

If you maintain a downstream team ([Running a Nixpkgs Team](13-running-a-nixpkgs-team.md)), avoid tracking `master` directly in production `flake.lock` files. Commits on `master` have not yet cleared Hydra's channel jobsets, meaning `nix build` will fall back to compiling packages locally until Hydra finishes caching them.

## The Carry → Upstream → Retire Lifecycle

Every temporary fix in `overlays/fixes.nix` is technical debt. Without a retirement mechanism, downstream overlays accumulate dead patches that silently shadow newer upstream versions for years.

### 1. Carry with Explicit Metadata

Every entry in `overlays/fixes.nix` must document *why* it exists, the *upstream PR or issue*, and the *exact condition* under which it can be deleted:

```nix
# overlays/fixes.nix
final: prev: {
  # Upstream PR: https://github.com/NixOS/nixpkgs/pull/391042
  # Reason: Backport fix for systemd socket activation race in 2.4.1
  # Retire when: prev.example-daemon.version >= "2.4.2"
  example-daemon =
    assert final.lib.assertMsg
      (final.lib.versionOlder prev.example-daemon.version "2.4.2")
      "Retire example-daemon overlay: upstream is now ${prev.example-daemon.version}";
    prev.example-daemon.overrideAttrs (old: {
      patches = (old.patches or [ ]) ++ [
        ../patches/example-daemon-socket-race.patch
      ];
    });
}
```

The `lib.assertMsg` guard turns silent staleness into a loud evaluation error the moment `nix flake update` pulls in `example-daemon >= 2.4.2`. Instead of accidentally pinning old patches over a new release, CI fails immediately with a clear message telling the engineer to delete the override.

### 2. Upstream to Nixpkgs Standards

When a package or fix is not proprietary, upstreaming it eliminates your maintenance cost permanently:

1. Place new packages under `pkgs/by-name/<two-letter-prefix>/<pname>/package.nix` ([Navigating Nixpkgs](08-nixpkgs-layout.md)).
2. Populate `meta` completely (`description`, `homepage`, `license`, `maintainers`, `mainProgram`, `platforms`).
3. Include `passthru.updateScript` (such as `nix-update-script { }`) and `passthru.tests` (smoke tests or `testers.testVersion`) so upstream bots can keep the package current.
4. Run `nixpkgs-review rev HEAD` locally to verify all reverse dependencies build before opening the PR.

### 3. Retire on Channel Advancement

Once the upstream PR lands and reaches your tracked channel (`nixos-26.05` or `nixos-unstable`), your `nix flake update` pipeline triggers the `assertMsg` check, you delete the overlay stanza and patch file in the same PR that updates `flake.lock`, and your hosts switch seamlessly to upstream binary caches.

## When Overlays Are Not Enough: `applyPatches` on `nixpkgs`

Overlays can modify `pkgs` attributes, `lib`, and even swap packages used by NixOS modules, but they **cannot** patch NixOS module definitions (`nixos/modules/...`) or `pkgs/top-level/stage.nix` before `nixpkgs` is imported.

When an urgent NixOS module bug blocks a release before the upstream PR merges, avoid maintaining a long-lived Git fork of `nixpkgs`. Instead, apply the upstream `.patch` dynamically to the `nixpkgs` flake input using `pkgs.applyPatches` in a bootstrap wrapper, or use `disabledModules` + an imported fixed module file in your NixOS configuration:

```nix
# Preferred for NixOS module fixes: disable the buggy upstream module and import the patched copy
{ modulesPath, ... }:
{
  disabledModules = [ "services/monitoring/prometheus/exporters/node.nix" ];
  imports = [ ./modules/fixed-node-exporter.nix ];
}
```

Using `disabledModules` keeps `flake.lock` pointing at pristine upstream `nixpkgs`, preserves 100% of upstream binary cache hits, and makes retiring the workaround a two-line deletion once `flake.lock` advances.

> [!WARNING]
> Avoid `builtins.fetchGit` or `builtins.fetchTarball` inside `overlays/` to pull unpinned branches. Unpinned fetchers break pure flake evaluation (`--pure-eval`), defeat `flake.lock` auditing, and cause non-deterministic CI failures when upstream force-pushes.
