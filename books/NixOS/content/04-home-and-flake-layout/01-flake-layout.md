---
title: Flake repository layout
---

# Flake repository layout

When a NixOS flake grows past one machine, dumping host definitions, reusable profiles, and user dotfiles into `flake.nix` creates evaluation bottlenecks and merge conflicts. A production flake repository treats `flake.nix` strictly as a composition root that wires pinned inputs to three distinct layers: `hosts/`, `modules/`, and `homes/`.

![Flake repository layout showing flake.nix and flake.lock fanning out into hosts, reusable NixOS modules, and Home Manager user profiles](../../images/nix-flake-layout.svg)

## Dependency direction and change-surface control

Enforcing a one-way dependency graph prevents a change on one laptop from forcing rebuilds across production servers:

- **`flake.nix` + `flake.lock`**: Declares external inputs and exports `nixosConfigurations`, `homeConfigurations`, `devShells`, and `checks`. Contains zero host-specific package lists or hardware IDs.
- **`hosts/<hostname>/`**: Entry points for each physical or virtual machine (`default.nix` + `hardware-configuration.nix`). A host imports shared profiles from `modules/` and binds user profiles from `homes/`.
- **`modules/`**: Reusable NixOS (and optionally Home Manager) modules grouped by capability (`core/`, `workstation/`, `server/`, `virtualisation/`). Modules expose typed `options` so hosts opt into behavior declaratively.
- **`homes/`**: Per-user Home Manager configurations (`users/<user>@<host>.nix` or shared `common/` fragments).

```text
nix-config/
├── flake.nix
├── flake.lock
├── hosts/
│   ├── workstation/
│   │   ├── default.nix
│   │   └── hardware-configuration.nix
│   └── edge-01/
│       ├── default.nix
│       ├── disko.nix
│       └── hardware-configuration.nix
├── modules/
│   ├── core/
│   │   ├── nix.nix
│   │   └── ssh.nix
│   └── workstation/
│       └── wayland.nix
├── homes/
│   ├── common/
│   │   └── git.nix
│   └── alice@workstation.nix
└── pkgs/
    └── default.nix
```

## Thin flake.nix composition root

Keep `flake.nix` declarative by factoring host construction into a small helper (`mkHost`) that passes `inputs` and `outputs` via `specialArgs`. Never pass `pkgs` inside `specialArgs`; let the NixOS module system construct `pkgs` from `nixpkgs.hostPlatform` and `nixpkgs.overlays` to avoid infinite recursion.

```nix
# flake.nix
{
  description = "Multi-host NixOS and Home Manager fleet";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    home-manager = {
      url = "github:nix-community/home-manager/release-25.11";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, home-manager, ... }@inputs:
    let
      inherit (self) outputs;
      mkHost = hostname: nixpkgs.lib.nixosSystem {
        specialArgs = { inherit inputs outputs; };
        modules = [
          ./hosts/${hostname}
          home-manager.nixosModules.home-manager
          {
            home-manager.useGlobalPkgs = true;
            home-manager.useUserPackages = true;
            home-manager.extraSpecialArgs = { inherit inputs outputs; };
          }
        ];
      };
    in
    {
      nixosConfigurations = {
        workstation = mkHost "workstation";
        edge-01 = mkHost "edge-01";
      };
    };
}
```

Each host directory imports only the modules it needs and wires its local users:

```nix
# hosts/workstation/default.nix
{ ... }:
{
  imports = [
    ./hardware-configuration.nix
    ../../modules/core/nix.nix
    ../../modules/core/ssh.nix
    ../../modules/workstation/wayland.nix
  ];

  networking.hostName = "workstation";
  nixpkgs.hostPlatform = "x86_64-linux";

  home-manager.users.alice = import ../../homes/alice@workstation.nix;

  system.stateVersion = "25.11";
}
```

> [!TIP]
> Set `nixpkgs.hostPlatform` inside `hosts/<hostname>/default.nix` instead of passing `system` to `nixosSystem`. In modern Nixpkgs, `nixpkgs.hostPlatform` is the canonical option and keeps host architecture co-located with `hardware-configuration.nix`.

## Untracked files and pure evaluation

When a flake resides in a Git repository, Nix copies only **Git-tracked** files into `/nix/store` before evaluation. Creating a new file such as `hosts/edge-02/default.nix` without staging it produces a misleading `path '/nix/store/...-source/hosts/edge-02' does not exist` error.

```bash
# Register new files in the Git index without committing them yet
git add --intent-to-add hosts/edge-02/
nixos-rebuild build --flake .#edge-02
```

> [!CAUTION]
> Never use `--impure` to work around untracked files or hardcoded `/etc/nixos` paths in production flakes. Impure evaluation breaks hermeticity and prevents remote builders or CI runners from reproducing your build.

## Failure modes and refactoring rules

| Anti-pattern | Consequence | Remedy |
| :--- | :--- | :--- |
| Passing `pkgs` via `specialArgs` | Infinite recursion when modules set `nixpkgs.overlays` or `config.allowUnfree` | Let `nixosSystem` instantiate `pkgs`; pass only `inputs` and `outputs` |
| Importing `hosts/other-host` from a shared module | Tight coupling; changing one host breaks unrelated builds | Extract shared logic into `modules/` with explicit `options` |
| Hardcoding `users.users.alice` in `modules/core/` | Every server gets workstation user accounts | Define users per-host or gate behind a module option (`myOrg.users.admins`) |
| Forgetting `git add -N` on new `.nix` files | Evaluation fails with missing store path despite file existing on disk | Stage new files with `git add -N` before running `nix` or `nixos-rebuild` |

Once the directory layout is in place, lock input versions consistently as covered in [Lock file discipline](02-lock-discipline.md), or scale `flake.nix` with [flake-parts](07-flake-parts.md) when adding custom packages and `devShells`.

## Migrating an existing project to flakes

Move incrementally: declare the package source as an input, replace implicit `<nixpkgs>` lookups with an explicit `nixpkgs` argument, export the package or development shell under a named output, and commit the generated lock file. Keep compatibility wrappers only when an existing consumer still needs them. A flake boundary makes dependencies visible and pins revisions, but it can require `git add` before new source files participate in evaluation; use the Git index as part of the local development loop. The migration is easier to review when each output is checked before old entry points are removed. Reference: [converting an existing project to flakes](https://garnix.io/blog/converting-to-flakes).

For a detailed inventory of standard and ecosystem-specific flake outputs—including `packages`, `apps`, `checks`, `devShells`, `nixosConfigurations`, and module outputs—see this [guided flake anatomy](https://vtimofeenko.com/posts/practical-nix-flake-anatomy-a-guided-tour-of-flake.nix/). Use output names expected by their consumers instead of inventing parallel conventions.
