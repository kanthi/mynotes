---
title: "nh: Unified NixOS CLI, Diffs, and Layered Cleanup"
---

# `nh`: Unified NixOS CLI, Diffs, and Layered Cleanup

Stock NixOS tooling splits everyday host operations across several unrelated commands: `nixos-rebuild` for system switches, `home-manager` for user environments, `nvd` or `nix store diff-closures` for closure diffs, `nix-collect-garbage` for pruning, and `nix search` for package lookups. **`nh`** (Nix Helper, `nix-community/nh`) consolidates those workflows into a single Rust CLI with structured build-tree logs, automatic pre-activation package diffs, flake path autodiscovery, and a safer generation and GC-root cleaner.

## What `nh` Replaces and Enhances

Rather than shelling out to `nixos-rebuild` as a thin alias wrapper, `nh` reimplements the orchestration logic directly in Rust while integrating two focused visualizers under the hood:

- **`rom`**: Streams build progress as a collapsible dependency tree when stdout is an interactive terminal, replacing older `nix-output-monitor` (`nom`) pipelines. In non-TTY contexts (CI logs, pipes, scripts), `rom` stays silent automatically unless forced with `NH_ROM=1`.
- **`dix`**: Computes package and closure deltas between the active generation and the newly built closure immediately before activation, surfacing kernel, `systemd`, and service version changes without a separate `nvd diff` command.

| Task | Stock Nix / NixOS Command | `nh` Equivalent | Key Difference |
| :--- | :--- | :--- | :--- |
| **Switch system** | `sudo nixos-rebuild switch --flake .#host` | `nh os switch` | Uses `NH_FLAKE` and local hostname automatically; previews `dix` diff |
| **Test without boot entry** | `sudo nixos-rebuild test --flake .#host` | `nh os test` | Streams `rom` build tree and elevates only when needed |
| **Stage for next reboot** | `sudo nixos-rebuild boot --flake .#host` | `nh os boot` | Registers bootloader entry and prompts/diffs cleanly |
| **Preview unit changes** | `sudo nixos-rebuild dry-activate --flake .#host` | `nh os dry-activate` | Builds closure and prints activation delta without switching |
| **Home Manager switch** | `home-manager switch --flake .#user@host` | `nh home switch` | Shares `NH_FLAKE` / `NH_HOME_FLAKE` and `dix` diffing |
| **Search packages & options** | `nix search nixpkgs <term>` | `nh search <term>` | Queries `search.nixos.org` Elasticsearch API or offline SPAM DBs |
| **Prune store & generations** | `sudo nix-collect-garbage --delete-older-than 14d` | `nh clean all --keep-since 14d --keep 5` | Combines age + count floors and cleans indirect `gcroots` |

## Daily Workflows: `nh os`, `nh home`, and `nh search`

### Rebuilding and Inspecting Systems with `nh os`

Once `NH_FLAKE` (or `NH_OS_FLAKE`) points to your flake directory, `nh os` resolves the current hostname against `nixosConfigurations.<hostname>` automatically:

```bash
# Build, show dix package diff, and switch the local host
nh os switch

# Override the target flake path or host explicitly
nh os switch ~/dotfiles -H edge-01

# Ask for interactive confirmation after reviewing the dix diff
nh os switch --ask

# Stage a kernel or initrd update for the next boot without live activation
nh os boot

# Inspect running vs boot-default generations (machine-readable JSON available)
nh os info
nh os info --json

# Roll back to the previous system generation
nh os rollback
```

`nh os` also supports `build`, `dry-activate`, `repl`, `build-vm`, and `build-image`, as well as remote deployments (`--target-host` / `--build-host`).

> [!TIP]
> If your host uses NixOS **specialisations**, `nh os` needs to know which specialisation is currently active so it invokes the right activation script. Write the active specialisation name into `/etc/specialisation` inside each `specialisation.<name>.configuration` block (and `~/.local/share/home-manager/specialisation` via `xdg.dataFile` for Home Manager specialisations).

### Fast Package, Option, and PR Lookups with `nh search`

`nh search` avoids slow local Nixpkgs evaluation by querying the `search.nixos.org` API, local offline [SPAM](https://github.com/feel-co/SPAM) databases, or GitHub Nixpkgs pull requests and issues:

```bash
# Search Nixpkgs packages (default mode)
nh search ripgrep

# Search NixOS, Home Manager, or nix-darwin options
nh search options --scope nixos "systemd-boot"
nh search options --scope home-manager "programs.git"

# Track whether a Nixpkgs PR has reached nixos-unstable or stable channels
nh search prs --days 30 "nh"

# Search offline against a pre-built SPAM database
nh search offline --db ./spam.db "lanzaboote"
```

## Deep Dive: How `nh clean` Manages Profiles and `gcroots`

`nh clean` replaces `nix-collect-garbage` with a structured preview (`OK` for kept paths, `DEL` for targets to remove) and safer retention rules across three targets:

- `nh clean all`: Elevates privileges if needed and scans `/nix/var/nix/profiles/`, `/nix/var/nix/profiles/per-user/*`, and per-user XDG profiles under `~/.local/state/nix/profiles`, plus `/nix/var/nix/gcroots`.
- `nh clean user`: Cleans only the invoking user's XDG and `per-user` profiles without root elevation.
- `nh clean profile <path>`: Targets a single explicit profile path and skips global `gcroots` scanning.

### Union Retention: Why `--keep` Plus `--keep-since` Matters

With raw `nix-collect-garbage --delete-older-than 14d`, a server or laptop left untouched for 15 days and then rebuilt once loses **every** earlier fallback generation, leaving only the brand-new generation.

`nh clean` evaluates `--keep-since` and `--keep` as a **union**:

1. The currently active profile symlink target is always protected (unless `--delete-current` is passed).
2. Any generation modified within `--keep-since` (for example, `14d` or `2w`) is kept.
3. The newest `--keep` generations are **also** kept, regardless of age.

```bash
# Dry-run: preview what would be deleted across all profiles and gcroots
nh clean all --keep-since 14d --keep 5 --dry

# Prune, run nix store gc, and hard-link duplicate store files afterward
nh clean all --keep-since 14d --keep 5 --optimise --ask
```

### Indirect GC Roots and `.direnv` Protection

By default, `nh clean all` walks `/nix/var/nix/gcroots` and flags two kinds of clutter:

- **Orphaned roots**: Symlinks whose destination path no longer exists.
- **Ephemeral build and shell roots**: Auto-roots under `/nix/var/nix/gcroots/auto/` pointing to `result` / `result-*` build symlinks or `.direnv/` project environments older than `--keep-since` (system roots such as `current-system` and `current-home` are left untouched).

Because wiping `.direnv/` roots forces you to re-fetch or rebuild project `devShell` closures the next time you enter a repository, `nh clean` provides targeted opt-outs:

| Flag | Effect | When to Use |
| :--- | :--- | :--- |
| `--no-gcroots` | Skip all indirect `gcroots` cleanup | When `./result` links or custom roots must never expire automatically |
| `--no-direnv` | Keep all `.direnv` roots while still cleaning `result*` links | Developer workstations with many active flake projects |
| `--keep-one` | Retain at least one active root per `.direnv` project | Balance disk hygiene with instant `direnv` shell entry |
| `--optimise` | Run `nix-store --optimise` after GC | Hosts on `ext4`/`xfs` where hard-linking saves 15–30% store space |
| `--no-gc` | Delete old profile generations without running `nix store gc` | When you only want to unlink generations quickly |
| `--max <bytes>` | Forward `--max` to `nix store gc` | Bounded emergency cleanup on nearly full disks |

## Declarative NixOS Module (`programs.nh`)

Nixpkgs ships a built-in NixOS module at `programs.nh` that installs `nh`, exports `NH_FLAKE` globally, and wires `nh clean all` into a persistent systemd timer (`nh-clean.service` and `nh-clean.timer` with `Persistent = true`):

```nix
{
  programs.nh = {
    enable = true;
    flake = "/home/ops/nixos-config"; # Must be a directory, not a .nix file

    clean = {
      enable = true;
      dates = "weekly"; # systemd.time(7) calendar expression
      extraArgs = "--keep-since 14d --keep 5 --optimise";
    };
  };

  # Keep native nix.gc disabled when programs.nh.clean.enable = true
  nix.gc.automatic = false;
}
```

Two module constraints are enforced directly in Nixpkgs:

1. **`programs.nh.flake` must be a directory**: Passing a path ending in `.nix` fails a NixOS evaluation assertion. If a single host needs a different flake path for one command family, override `NH_OS_FLAKE`, `NH_HOME_FLAKE`, or `NH_DARWIN_FLAKE` in the environment.
2. **Never enable both `programs.nh.clean.enable` and `nix.gc.automatic`**: Nixpkgs checks `!(cfg.clean.enable -> !config.nix.gc.automatic)` and emits a warning if both schedulers are active, because running `nh-clean.timer` and `nix-gc.timer` independently creates redundant store passes and lock contention.
3. **`extraArgs` is a single-line string**: Pass flags as one string (`"--keep-since 2w --keep 10"`), not as a Nix list.

## Layered Multi-Host Configuration Pattern

In multi-host flake repositories (a pattern seen in production dotfiles such as [Malix-Labs/dotfiles](https://github.com/Malix-Labs/dotfiles)), `programs.nh` works best when split into a shared baseline module and host-specific overrides using `lib.mkDefault`:

```nix
# modules/base.nix — imported by every host in the fleet
{ lib, ... }:
{
  programs.nh = {
    enable = lib.mkDefault true;
    clean.enable = lib.mkDefault true;
  };
}
```

Individual hosts then tune retention and bootloader limits to match their disk budget and boot architecture without duplicating the base setup:

```nix
# hosts/workstation/configuration.nix — daily driver with NVMe storage & Secure Boot
{ config, username, ... }:
{
  # Bound /boot ESP + measured-boot PCR slots on Lanzaboote
  boot.lanzaboote.configurationLimit = 4;

  programs.nh = {
    flake = "${config.users.users.${username}.home}/dotfiles";
    clean = {
      dates = "daily";
      extraArgs = "--keep-since 2w --keep 10 --optimise";
    };
  };
}
```

```nix
# hosts/usb-rescue/configuration.nix — portable USB recovery host with tight flash space
{
  boot.loader.systemd-boot = {
    enable = true;
    configurationLimit = 2;
  };

  programs.nh.clean = {
    dates = "weekly";
    extraArgs = "--keep 3";
  };
}
```

This separation ensures every machine inherits automated cleanup by default, while high-churn developer workstations keep two weeks of deduplicated history and small USB or VPS hosts cap generations aggressively before storage runs short.

## Failure Modes and Caveats

- **`nh clean` does not immediately shrink `/boot` by itself**: Deleting old system generations in `/nix/var/nix/profiles/system` prevents future growth, but `systemd-boot` or Lanzaboote only removes unreferenced `.efi` kernels and initrds from the EFI System Partition when the bootloader installer runs (`nh os switch`, `nh os boot`, or `sudo /run/current-system/bin/switch-to-configuration boot`). Always pair `programs.nh.clean` with `boot.loader.systemd-boot.configurationLimit` (or `boot.lanzaboote.configurationLimit`) so `/boot` never fills between cleanups. See [Boot partition full](../03-nixos-host/19-boot-partition-full.md).
- **Both `nix.gc.automatic` and `programs.nh.clean.enable` set to `true`**: Triggers an evaluation warning and schedules two competing GC timers. Pick `programs.nh.clean` on hosts using `nh` and leave `nix.gc.automatic = false`.
- **Unexpected `.direnv` cache eviction**: Scheduled `nh clean all` prunes indirect `direnv` roots older than `--keep-since` (which defaults to `0h` if omitted!). Always include `--keep-since` or pass `--no-direnv` / `--keep-one` on developer laptops.
- **Passing `--keep` without `--keep-since` on an active dev box**: `--keep 3` alone keeps 3 profile generations, but indirect `./result` and `.direnv` roots default to `keep_since = 0h` and get swept immediately unless `--keep-since` or `--no-gcroots` is specified.

## Related Chapters

- [GC and store hygiene](11-gc-hygiene.md) — GC roots, `nix.gc`, `nix.optimise`, and recovering a 100% full `/` filesystem.
- [`/boot` Is Full](../03-nixos-host/19-boot-partition-full.md) — How `systemd-boot` fills the ESP, why `nix.gc` is off by default, and safe ESP recovery.
- [Rebuild modes and generations](../03-nixos-host/03-rebuild-and-generations.md) — Core `nixos-rebuild` subcommands and rollback mechanics.
- [Diffing NixOS configurations between revisions](15c-nix-diff-between-revisions.md) — Deep closure and derivation diffing with `nvd` and `nix-diff`.
- [Secure Boot and TPM](12-secure-boot-tpm.md) — Lanzaboote UKI management and `configurationLimit` considerations.
