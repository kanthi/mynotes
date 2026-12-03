---
title: 'Read an Update Before You Switch: diff-closures, path-info and why-depends'
---

# Read an Update Before You Switch: diff-closures, path-info and why-depends

Running `nixos-rebuild switch` blindly after `nix flake update` combines building and activating into one irreversible-feeling step: if a kernel bump, a `systemd` unit rewrite, or an unexpected 2 GiB dependency slips in, you discover it while services are already restarting. Because Nix builds the entire target system inside `/nix/store` before touching `/run/current-system`, you can inspect the exact closure, package deltas, disk footprint, and dependency chains before activating anything.

![Workflow for reading a NixOS update before switching: build the new system closure, diff closures against the current system, trace unexpected derivations with why-depends, and decide whether to switch](../../images/diagram-nixos-read-an-update.svg)

## Step 1: Build Without Activating

`nixos-rebuild build` evaluates your flake, fetches or builds all required store paths, and drops a `./result` symlink in the current directory without modifying `/run/current-system` or `/boot`:

```bash
nixos-rebuild build --flake .#myhost
```

If you prefer visual build progress, `nom` (`nix-output-monitor`) builds the exact same `toplevel` attribute:

```bash
nom build .#nixosConfigurations.myhost.config.system.build.toplevel
```

At this point, nothing on the running host has changed. `./result` is a complete, bootable NixOS system closure sitting in `/nix/store`.

## Step 2: Diff Closures Against the Running System

Compare `/run/current-system` against `./result` with Nix's built-in `nix store diff-closures` (or `nvd` for colorized package-grouped output):

```bash
nix store diff-closures /run/current-system ./result
```

Example output:

```text
linux: 6.12.15 -> 6.12.18, +104.2 KiB
openssl: 3.3.2 -> 3.4.0, +412.8 KiB
postgresql: 16.6 -> 16.8
systemd: 256.10 -> 257.2, +1.4 MiB
python3.12-requests: ∅ -> 2.32.3, +318.0 KiB
```

### Reading the Diff for Operational Impact

- **Kernel (`linux`, `linux-firmware`, `zfs`)**: `nixos-rebuild switch` cannot swap the running kernel. Plan a `nixos-rebuild boot` followed by a scheduled reboot.
- **`glibc`, `systemd`, `dbus`, `openssl`**: Core runtime bumps trigger widespread daemon restarts during `switch`. Expect brief connection drops on SSH, reverse proxies, or databases.
- **New `∅ -> <version>` entries**: Something newly entered the closure. Verify whether you added it intentionally or whether an upstream package pulled in a surprise dependency.
- **Multiple versions of the same package**: Seeing `python3: 3.12.8 -> 3.12.9, 3.13.1` indicates two different Python interpreters are now in your runtime closure (for example, one service pinned to 3.12 and another upgraded to 3.13).

> [!TIP]
> Install `pkgs.nvd` (`nix run nixpkgs#nvd -- diff /run/current-system ./result`) for cleaner grouping when `nixpkgs` updates touch hundreds of libraries at once.

## Step 3: Measure Closure Size and Find Bloat

Before switching on a space-constrained VPS or edge node, check how much disk space `./result` requires and which derivations dominate it:

```bash
# Total closure size of the new system
nix path-info -Sh ./result

# Largest 15 paths in the new closure sorted by narSize / closureSize
nix path-info -Shr ./result | sort -h | tail -n 15
```

Example output:

```text
 89.4M  /nix/store/...-systemd-257.2
142.1M  /nix/store/...-linux-6.12.18-modules
318.7M  /nix/store/...-llvm-19.1.6-lib
512.0M  /nix/store/...-linux-firmware-20250211
```

Seeing `llvm-19.1.6-lib` or `mesa` on a headless server is a red flag: an application or service option likely pulled in a graphics or compiler dependency unnecessarily.

## Step 4: Trace Unexpected Dependencies with `why-depends`

When `diff-closures` or `path-info` reveals an unexpected store path, `nix why-depends` prints the exact reference chain from `./result` down to that path:

```bash
nix why-depends ./result /nix/store/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx-llvm-19.1.6-lib
```

Example output:

```text
/nix/store/...-nixos-system-myhost-25.05
└───/nix/store/...-etc
    └───/nix/store/...-system-units
        └───/nix/store/...-unit-caddy.service
            └───/nix/store/...-caddy-2.9.1
```

Add `--all` to list **every** path referencing the target (not just the shortest chain), or `--precise` to print the exact files and byte offsets inside the store paths that contain the reference:

```bash
nix why-depends --precise ./result /nix/store/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx-llvm-19.1.6-lib
```

Once you know which module or package introduced the dependency, you can disable an unused feature flag, override an input, or remove the offending package before ever activating the generation.

## Step 5: Preview Unit Activation and Decide

Before committing to `switch`, run `dry-activate` to see which systemd units NixOS will stop, start, reload, or restart:

```bash
sudo nixos-rebuild dry-activate --flake .#myhost
```

Based on the combined output of `diff-closures`, `path-info`, `why-depends`, and `dry-activate`, choose one of three actions:

1. **Userspace-only, expected diff**: Run `sudo nixos-rebuild switch --flake .#myhost` (or `nixos-rebuild test --flake .#myhost` first so a reboot recovers the old generation if networking drops).
2. **Kernel, `glibc`, or `systemd` major bump**: Run `sudo nixos-rebuild boot --flake .#myhost` and reboot during your maintenance window.
3. **Unexpected bloat or risky service restart**: Abort, fix the module or pin the input, and remove `./result` so `nix store gc` reclaims the staged build.

## Failure Modes and Pitfalls

- **Comparing against an unbuilt or dirty working tree**: Flakes ignore untracked files and warn on dirty trees (`warning: Git tree '...' is dirty`). Stage new `.nix` files with `git add` before `nixos-rebuild build` so `./result` reflects your actual changes.
- **Confusing build-time and runtime dependencies**: `nix store diff-closures` and `nix why-depends ./result ...` inspect **runtime** closures (`out` paths). If you want to inspect why a **build-time** dependency (like `gcc` or `rustc`) is being compiled during CI, pass `--derivation` to `nix why-depends`:
  ```bash
  nix why-depends --derivation \
    .#nixosConfigurations.myhost.config.system.build.toplevel \
    nixpkgs#rustc
  ```
- **Forgetting to clean up `./result`**: Leaving `./result` in your working directory creates an auto GC root that pins the entire unactivated system closure in `/nix/store` until you delete the symlink (see [GC and store hygiene](11-gc-hygiene.md)).
