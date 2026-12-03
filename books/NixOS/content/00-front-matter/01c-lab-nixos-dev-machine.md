---
title: Lab 0B — NixOS development machine
---
# Lab 0B — NixOS development machine

A dedicated NixOS development workstation serves as both the primary authoring environment for flakes and the local evaluation/test engine for `nixos-rebuild build-vm` and `nix flake check`. Tuning Nix daemon settings, garbage collection, and developer tooling keeps iteration loops sub-second.

## Baseline workstation Nix settings

Enable flakes, store deduplication, and non-root trusted users cleanly in the host's `configuration.nix` (or `modules/nix.nix` inside a flake):

```nix
{ pkgs, ... }:
{
  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    auto-optimise-store = true;
    builders-use-substitutes = true;
    warn-dirty = false; # Optional during rapid local WIP; keep true in CI
    trusted-users = [ "root" "@wheel" ];
    max-jobs = "auto";
    cores = 0; # 0 lets each build job use available cores
  };

  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 14d";
  };

  nix.optimise = {
    automatic = true;
    dates = [ "weekly" ];
  };
}
```

> [!WARNING]
> Adding `@wheel` to `nix.settings.trusted-users` grants every wheel user equivalent-to-root capabilities via custom substituters and sandbox overrides. Restrict `trusted-users` to named operators on multi-tenant machines.

## Essential developer tooling

Install core inspection, diffing, and environment-switching tools at the system or user profile level:

```nix
{ pkgs, ... }:
{
  environment.systemPackages = with pkgs; [
    git
    vim
    tmux
    age
    sops
    ssh-to-age
    nix-output-monitor # nom: readable build dependency trees
    nix-tree           # interactive store closure size explorer
    nix-diff           # derivation-level diff between two .drv paths
    nvd                # human-readable package version diff
    deploy-rs
  ];

  programs.direnv = {
    enable = true;
    nix-direnv.enable = true;
  };
}
```

With `nix-direnv` enabled, entering any repository containing `.envrc` with `use flake` caches the `devShell` evaluation result in `.direnv/`, avoiding repeated multi-second `nix develop` evaluations.

## Fast local verification workflow

Before pushing commits or deploying to remote lab targets, run the local verification sequence:

```bash
# 1. Format and lint Nix expressions
nix fmt

# 2. Evaluate all flake outputs and run VM/unit checks
nix flake check

# 3. Build a configuration closure with live dependency tree output
nom build .#nixosConfigurations.nix-target-01.config.system.build.toplevel

# 4. Compare package changes against the currently running system
nvd diff /run/current-system ./result
```

To boot and test a host configuration locally without modifying your workstation disk:

```bash
nixos-rebuild build-vm --flake .#nix-target-01
./result/bin/run-nix-target-01-vm -nographic
```

## SSH agent and secret hygiene

Flake evaluation copies every git-tracked file in the repository into `/nix/store`, making them world-readable. Follow strict separation on the development machine:

1. **SSH keys**: Store operator keys in `~/.ssh/` (outside the flake repo) and load them into `ssh-agent` or a FIDO2 hardware token (`ssh-keygen -t ed25519-sk`).
2. **Age keys for `sops-nix`**: Keep your operator decryption key at `~/.config/sops/age/keys.txt` (`chmod 600`) and reference only the public `age1...` recipient string in `.sops.yaml`.
3. **Never `git add` unencrypted secrets**: Even if a secret is excluded in Nix code, tracking it in git causes `nix build` to copy it into `/nix/store`.

> [!TIP]
> Run `nix flake metadata --json | jq -r '.path'` to see the exact `/nix/store/...-source` directory created from your repository, and verify no sensitive files were copied into it.

## Failure-mode analysis

| Failure mode | Root cause | Resolution |
| :--- | :--- | :--- |
| `nix-daemon` OOM-killed during `nix flake check` | Parallel evaluation + large `nixpkgs` tree exceeds RAM | Enable `zramSwap.enable = true` and `systemd.oomd.enable = true`; reduce `max-jobs` if RAM < 16 GB |
| `/boot` runs out of space on `nixos-rebuild switch` | Default EFI partition (512 MB) fills with old kernels/initrds | Set `boot.loader.systemd-boot.configurationLimit = 10` and run `sudo nix-collect-garbage -d` |
| `direnv` re-evaluates flake on every `cd` | Missing `nix-direnv` integration | Ensure `programs.direnv.nix-direnv.enable = true` in NixOS or Home Manager |
| `error: path '...' is not tracked by Git` | New `.nix` file created but not staged | Run `git add <file>` before evaluating; flakes ignore untracked files |
