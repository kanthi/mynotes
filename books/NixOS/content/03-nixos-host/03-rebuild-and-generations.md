---
title: Rebuild modes and generations
---

# Rebuild modes and generations

`nixos-rebuild` compiles a NixOS configuration into a store derivation (`/nix/store/<hash>-nixos-system-<host>-<version>`) and optionally updates the boot loader and running systemd state. Every successful activation creates an immutable **generation** under `/nix/var/nix/profiles/system`, turning OS upgrades into atomic pointer swaps with deterministic rollback.

## The five `nixos-rebuild` subcommands

Each `nixos-rebuild` subcommand stops at a different stage of the build-and-activate pipeline:

| Subcommand | Builds Closure | Updates Boot Menu | Activates Now | Survives Reboot |
| :--- | :--- | :--- | :--- | :--- |
| `build` | Yes (`./result`) | No | No | No |
| `dry-activate` | Yes | No | Prints diff only | No |
| `test` | Yes | No | Yes | No |
| `boot` | Yes | Yes | No (next boot) | Yes |
| `switch` | Yes | Yes | Yes | Yes |

### `build` and `dry-activate`

`build` evaluates and builds the system closure without touching root-owned state or `/nix/var/nix/profiles`. It leaves a `./result` symlink in the working directory for inspection:

```bash
nixos-rebuild build --flake .#edge-01
# Inspect the generated systemd units or /etc files before touching the live host
ls -l ./result/etc/systemd/system/
```

`dry-activate` builds the closure and runs the activation dry-run to report which systemd units would be stopped, started, reloaded, or restarted:

```bash
sudo nixos-rebuild dry-activate --flake .#edge-01
```

### `test` vs `boot` vs `switch`

- **`test`**: Activates the new configuration immediately (runs activation scripts, reloads/restarts changed systemd units) without adding a boot entry or updating `/nix/var/nix/profiles/system`. If a firewall rule, SSH change, or display manager edit locks you out, a power cycle restores the previous working system.
- **`boot`**: Builds the closure, registers a new generation, and installs the boot loader entry, but leaves the running kernel, services, and `/run/current-system` untouched. Use `boot` for kernel upgrades, initrd changes, major glibc/systemd transitions, or desktop environment swaps where restarting units live would crash an active session.
- **`switch`**: Performs both `boot` and `test`—registers the generation, updates the boot loader, and runs `bin/switch-to-configuration switch` immediately.

> [!IMPORTANT]
> `nixos-rebuild test` does not protect against a bad edit if you have no out-of-band power cycle or console access. On remote servers, combine `nixos-rebuild test` with a scheduled rollback timer (`systemd-run --on-active=5m /nix/var/nix/profiles/system/bin/switch-to-configuration switch`) or use a deployment tool with magic rollback.

## Inspecting diffs before activation

Never apply an opaque system upgrade blindly. Compare the current system closure against the newly built `./result` closure with `nvd` (Nix Version Diff) or `nix store diff-closures`:

```bash
# Build without activating
nixos-rebuild build --flake .#edge-01

# Built-in closure diff (available in Nix 2.4+)
nix store diff-closures /run/current-system ./result

# Human-readable package version summary with nvd
nix run nixpkgs#nvd -- diff /run/current-system ./result
```

`nix store diff-closures` prints exact version deltas (`systemd: 256.7 -> 257.3, +1.2 MiB`) and newly added or removed derivations, making unintended dependency bloat or unexpected service version bumps immediately visible.

## `nixos-rebuild-ng` and remote builds

In NixOS 25.05+, `nixos-rebuild-ng` (written in Python) is available alongside the classic Bash `nixos-rebuild` (and can be enabled as the default via `system.rebuild.enableNg = true;`). It provides cleaner error reporting, stricter argument handling, and more reliable remote deployment over SSH:

```bash
# Build locally and deploy to a remote host over SSH
nixos-rebuild switch \
  --flake .#edge-01 \
  --target-host ops@edge-01.example.internal \
  --sudo

# Build on a dedicated fast builder instead of the target
nixos-rebuild switch \
  --flake .#edge-01 \
  --build-host builder@build-01.example.internal \
  --target-host ops@edge-01.example.internal \
  --sudo
```

When `--target-host` is non-root, `--sudo` (or `--use-remote-sudo` on older `nixos-rebuild`) prompts for sudo on the target only for profile registration and `switch-to-configuration`.

## Generations, `/run/current-system`, and rollbacks

Every `boot` and `switch` appends a numbered symlink in `/nix/var/nix/profiles/`:

```text
/nix/var/nix/profiles/
├── system -> system-42-link
├── system-40-link -> /nix/store/...-nixos-system-edge-01-25.05...
├── system-41-link -> /nix/store/...-nixos-system-edge-01-25.05...
└── system-42-link -> /nix/store/...-nixos-system-edge-01-25.05...
```

At runtime, `/run/current-system` points to the active generation's store path, while `/run/booted-system` points to the generation that booted the kernel. When `boot` is used or when a kernel update is staged with `switch` (which cannot replace a running kernel without `kexec` or reboot), `/run/current-system` and `/run/booted-system` diverge until the next reboot.

```bash
# List all system generations with timestamps and kernel versions
sudo nix-env --list-generations --profile /nix/var/nix/profiles/system

# Roll back live to the previous generation immediately
sudo nixos-rebuild switch --rollback

# Activate a specific historical generation directly
sudo /nix/var/nix/profiles/system-40-link/bin/switch-to-configuration switch
```

> [!WARNING]
> Rolling back a NixOS generation reverts `/nix/store` binaries, `/etc` configuration, and systemd units, but it does **not** roll back mutable state in `/var/lib` (such as PostgreSQL data directories or migrated database schemas). Always snapshot stateful data before major service version upgrades.

On [NixOS 26.11](https://www.fosslinux.com/165035/nixos-26-11-zokor.htm) and later, you can also automate boot-level recovery: enabling `boot.loader.systemd-boot.bootCounting.enable = true` lets `systemd-boot` count failed boot attempts before automatically moving to a generation that worked (see [Automatic boot counting with systemd-boot](10b-systemd-boot-boot-counting.md)).

## Garbage collection and `/boot` capacity

Old generations keep their entire closure alive in `/nix/store` and their kernel/initrd pairs alive on `/boot` (the EFI System Partition). Unbounded generations eventually exhaust either `/` or `/boot`:

```bash
# Delete generations older than 14 days and collect unreferenced store paths
sudo nix-collect-garbage --delete-older-than 14d

# Verify /boot usage after pruning (kernels + initrds accumulate here)
df -h /boot
```

Automate pruning declaratively rather than relying on manual cleanup:

```nix
{
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 14d";
  };
  # Limit systemd-boot / GRUB entries retained in /boot
  boot.loader.systemd-boot.configurationLimit = 10;
}
```

> [!CAUTION]
> `nix-collect-garbage -d` deletes **every** generation except the current one. Never run `-d` immediately after a risky upgrade before verifying that networking, storage mounts, and critical services survive a reboot—otherwise you destroy your fallback boot entry.

Because `nix.gc.automatic` defaults to `false` and `configurationLimit` defaults to unlimited (`null`), leaving both unset lets old generations pile up until `/boot` runs out of space. See [boot partition recovery](19-boot-partition-full.md) if `/boot` is already full, [GC and store hygiene](../07-ops-and-fleet/11-gc-hygiene.md) for store-pruning trade-offs, and [`nh`](../07-ops-and-fleet/18-nh-nix-helper.md) if you prefer `nh os switch` and `programs.nh.clean` over `nixos-rebuild` and `nix.gc`.

## Failure modes and diagnostics

- **Activation hangs or drops SSH mid-`switch`**: Restarting `systemd-journald`, `dbus`, `NetworkManager`, or `sshd` during `switch` can interrupt active sessions. Run `nixos-rebuild` inside `tmux` or `systemd-run`, or use `boot` followed by a controlled reboot when core plumbing changes.
- **Disk full during `nixos-rebuild`**: A build fails with `No space left on device` in `/nix/store` or `/boot`. Free space with `sudo nix-collect-garbage --delete-older-than 7d` (keeping at least the booted generation) and re-run `nixos-rebuild boot` to prune `/boot` entries.
- **`/run/current-system` != `/run/booted-system`**: Normal after `nixos-rebuild boot` or a kernel upgrade via `switch`. Compare `readlink /run/booted-system /run/current-system` to verify whether a reboot is pending.
