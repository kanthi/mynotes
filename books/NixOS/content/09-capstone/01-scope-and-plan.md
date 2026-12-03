---
title: 'Capstone: scope and plan'
---

# Capstone: scope and plan

Closing structural P0 gaps turns an experimental repository into a deterministic host definition that builds cleanly from a single locked flake. Before wiring secrets, reverse proxies, or remote deployment, the host skeleton must evaluate without impure path leaks, define explicit user and service identities, and separate hardware-specific state from reusable role modules.

## Defining the Capstone A boundary

A production-grade NixOS repository separates **host identity** (disk layout, network interfaces, hardware modules) from **role behavior** (web front door, database, observability) and **user environment** (operator shells, SSH keys, Home Manager). Attempting to build a multi-region cluster before a single host role rebuilds cleanly multiplies evaluation time and obscures root causes when activations fail.

| Scope tier | Included in Capstone A | Explicitly deferred |
| :--- | :--- | :--- |
| Host count | One primary target (`nix-target-01`, `10.77.0.20`) | Multi-node mesh, HA quorum, secondary regions |
| Flake inputs | Pinned `nixpkgs` (`nixos-26.05`), `disko`, `sops-nix`, `deploy-rs` | Experimental content-addressed store, custom overlays |
| Identity | Explicit operator user + dedicated service users | External LDAP/OIDC federation |
| Secrets | Encrypted `sops-nix` YAML/JSON with `age` host key | Dynamic Vault PKI or HSM auto-unsealing |
| Verification | `nix flake check` + at least one `nixosTest` VM check | Cross-architecture (`aarch64-linux`) build farm |

> [!IMPORTANT]
> Record every deferred item in `docs/GAPS.md` with a clear waiver reason instead of leaving half-wired modules in `flake.nix`. Dead imports inflate evaluation memory and mask broken assertions.

## Initializing the dossier and branch

Keep all Capstone work on a dedicated branch (`capstone-a`) and maintain a living dossier under `docs/`. Every checkbox in `docs/CAPSTONE-A.md` requires a recorded verification command and output path—never mark a requirement complete from memory.

```bash
git checkout -b capstone-a
mkdir -p docs/playbooks
mkdir -p ~/lab/nixos/capstone/{scope,implement,harden,prove,freeze,dr,rollback,retro}
```

Seed `docs/CAPSTONE-A.md` and `docs/GAPS.md` with the baseline contract:

```markdown
# CAPSTONE-A.md
- [ ] Host role rebuilds from locked flake (`nix build .#nixosConfigurations.nix-target-01.config.system.build.toplevel`)
- [ ] Operator user and service users defined declaratively
- [ ] `sops-nix` or `agenix` decrypts secrets into `/run/secrets` at activation
- [ ] Reverse proxy front door serves health endpoint over TLS or documented lab HTTP
- [ ] Remote deploy (`deploy-rs` or `colmena`) succeeds from operator workstation
- [ ] `nixosTest` catches an intentional module regression
- [ ] CI builds `toplevel` and `checks`, pushing to binary cache
- [ ] `docs/ARCHITECTURE.md` and `docs/RUNBOOK.md` reflect current topology
- [ ] Annotated freeze tag created prior to destructive DR drill
- [ ] Timed wipe and rebuild completed from flake and offline keys
- [ ] Generation rollback verified with full check suite green
```

## Structuring the flake and host skeleton

A clean [flake layout](../04-home-and-flake-layout/01-flake-layout.md) isolates host entrypoints under `hosts/`, reusable system profiles under `modules/nixos/`, and shared library helpers under `lib/`. Using `nixpkgs` `nixos-26.05` as the single source of truth avoids duplicate `nixpkgs` evaluations across inputs by binding `.inputs.nixpkgs.follows = "nixpkgs"`.

```nix
# flake.nix
{
  description = "Capstone A single-host production baseline";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    sops-nix = {
      url = "github:Mic92/sops-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    home-manager = {
      url = "github:nix-community/home-manager/release-26.05";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    deploy-rs = {
      url = "github:serokell/deploy-rs";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, disko, sops-nix, home-manager, deploy-rs, ... }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
    in
    {
      nixosConfigurations.nix-target-01 = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = { inherit self; };
        modules = [
          disko.nixosModules.disko
          sops-nix.nixosModules.sops
          home-manager.nixosModules.home-manager
          ./hosts/nix-target-01/default.nix
          ./modules/nixos/base.nix
          ./modules/nixos/users.nix
        ];
      };

      checks.${system}.eval-target =
        self.nixosConfigurations.nix-target-01.config.system.build.toplevel;
    };
}
```

### Resolving host hardware and state version

Every host directory (`hosts/nix-target-01/`) holds `default.nix`, `hardware-configuration.nix`, and `disko.nix`. Pin `system.stateVersion` once at initial installation and never bump it during routine `nixpkgs` updates; changing `stateVersion` alters default database schemas and user UIDs on existing persistent volumes.

```nix
# hosts/nix-target-01/default.nix
{ pkgs, ... }:
{
  imports = [
    ./hardware-configuration.nix
    ./disko.nix
  ];

  networking = {
    hostName = "nix-target-01";
    useDHCP = false;
    interfaces.enp1s0.ipv4.addresses = [
      {
        address = "10.77.0.20";
        prefixLength = 24;
      }
    ];
    defaultGateway = "10.77.0.1";
    nameservers = [ "10.77.0.1" ];
  };

  time.timeZone = "UTC";
  system.stateVersion = "26.05";
}
```

## Declarative users and module hygiene

Disable mutable user management (`users.mutableUsers = false`) so `/etc/passwd` and `/etc/shadow` reflect only declared accounts. Without this setting, `useradd` or `passwd` edits persist across rebuilds and cause configuration drift between the running host and git.

```nix
# modules/nixos/users.nix
{ config, ... }:
{
  users.mutableUsers = false;

  users.users.ops = {
    isNormalUser = true;
    extraGroups = [ "wheel" "systemd-journal" ];
    openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleOperatorPublicKey ops@workstation"
    ];
  };

  security.sudo.wheelNeedsPassword = false;

  home-manager = {
    useGlobalPkgs = true;
    useUserPackages = true;
    users.ops = {
      home.stateVersion = "26.05";
      programs.git.enable = true;
      programs.bash.enable = true;
    };
  };
}
```

> [!WARNING]
> Setting `security.sudo.wheelNeedsPassword = false` is convenient for automated `deploy-rs` activations over SSH, but requires strict key custody on operator workstations and hardware-backed SSH keys where possible. If passworded `sudo` is required by policy, configure `deploy-rs` with `interactiveSudo = true` or run activation as a dedicated restricted deploy user.

### Enforcing module boundaries

Custom role modules under `modules/nixos/` must expose typed `options` with `lib.mkOption` and guard activation under `lib.mkIf cfg.enable`. Avoid hardcoding hostnames or IP addresses inside shared modules; pass them as option values from `hosts/<name>/default.nix`. See [custom modules](../03-nixos-host/09-custom-modules.md) for option type patterns and `mkMerge` composition.

## Verifying the skeleton build

Before adding services, prove that the locked flake evaluates cleanly in pure mode and produces a valid system closure:

```bash
nix flake lock
nix flake check --print-build-logs
nix build .#nixosConfigurations.nix-target-01.config.system.build.toplevel \
  -o ~/lab/nixos/capstone/scope/toplevel
```

Record the resulting store path and closure size in `~/lab/nixos/capstone/scope/closure-baseline.txt`:

```bash
nix path-info -Sh ~/lab/nixos/capstone/scope/toplevel \
  | tee ~/lab/nixos/capstone/scope/closure-baseline.txt
```

## Common scope and build failure modes

| Failure symptom | Underlying cause | Fix |
| :--- | :--- | :--- |
| `error: getting status of '.../hardware-configuration.nix': No such file` | File exists on disk but is untracked in `git` | Stage new files with `git add` before running `nix build` or `nix flake check` |
| Duplicate `nixpkgs` instances in `flake.lock` | Sub-input (`sops-nix`, `disko`) lacks `inputs.nixpkgs.follows` | Add `inputs.nixpkgs.follows = "nixpkgs";` and run `nix flake lock` |
| `error: The option 'users.users.ops.hashedPassword' is not set` with `mutableUsers = false` | Account has no password and no SSH key or `hashedPasswordFile` | Supply `openssh.authorizedKeys.keys` or `sops.secrets` `hashedPasswordFile` |
| `nix flake check` evaluates `x86_64-linux` on `aarch64-darwin` and fails | Missing remote builder or host system mismatch | Run `nix flake show` or build on `nix-dev` (`10.77.0.10`) via `--builders` |

With the host skeleton building cleanly and user boundaries locked down, proceed to [Implement](02-implement.md) to wire encrypted secrets and the reverse-proxy front door.
