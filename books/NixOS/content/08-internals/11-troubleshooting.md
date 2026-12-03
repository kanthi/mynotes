---
title: Troubleshooting drills
---

# Troubleshooting drills

Effective NixOS troubleshooting isolates which phase failed: **evaluation** (turning `.nix` expressions into `.drv` files), **build** (executing the sandboxed builder), **store/daemon** (persisting and verifying `/nix/store` paths), or **activation/runtime** (switching `/run/current-system` and running systemd units). Treating a build failure like an evaluation bug—or vice versa—wastes hours.

## Drill 1: Evaluation failures and infinite recursion

Evaluation errors occur before any build starts. Common culprits include `infinite recursion encountered`, missing attributes, flake purity violations, and type mismatches in the NixOS module system.

### Tracing infinite recursion

Infinite recursion usually happens when a module's `imports` or `mkIf` condition depends on `config` in a circular way (for example, gating an import on `config.services.foo.enable`), or when an overlay references `final` where `prev` is required.

Re-run evaluation with `--show-trace` to print the thunk evaluation stack:

```bash
nix eval .#nixosConfigurations.prod-web-01.config.system.build.toplevel.drvPath --show-trace
```

When `--show-trace` is still too noisy, inject `builtins.trace` or `lib.debug.traceValSeqN` into the suspect expression, or inspect individual option definitions with `nix repl`:

```bash
nix repl --expr 'builtins.getFlake (toString ./.)'
```

Inside `nix repl`, inspect where an option was defined and its priority without evaluating the entire `toplevel`:

```nix
nix-repl> nixosConfigurations.prod-web-01.options.services.nginx.enable.definitionsWithLocations
```

### Flake purity errors

In flake mode, Nix copies only tracked files in the Git working tree into `/nix/store` before evaluating. If you create a new `.nix` file and see `error: getting status of '/nix/store/.../new-module.nix': No such file or directory`, stage the file in Git:

```bash
git add new-module.nix
```

> [!NOTE]
> Staging with `git add` (even without committing) is sufficient for `nix` to include the file in the flake source tree. Avoid `--impure` in production builds; reserve it for temporary local diagnostics.

## Drill 2: Build and sandbox failures

When evaluation succeeds and a `.drv` fails during execution, determine whether the failure is a deterministic upstream bug, a sandbox restriction, or a fixed-output derivation (FOD) hash mismatch.

### Inspecting failed build directories

Run the failing build with `--keep-failed` and `-L` (print build logs live):

```bash
nix build .#packages.x86_64-linux.custom-app --keep-failed -L
```

When the build aborts, Nix prints the preserved build directory path (typically `/tmp/nix-build-<name>.drv-0`). Enter that directory and load the exact build environment variables:

```bash
cd /tmp/nix-build-custom-app.drv-0
source env-vars
ls -la
```

Inside this directory you can run individual `stdenv` phases (`unpackPhase`, `configurePhase`, `buildPhase`) interactively to reproduce compiler or linker errors without waiting for a full clean build.

### Fixed-output derivation hash mismatches

FODs (such as `fetchFromGitHub`, `buildGoModule`'s `vendorHash`, or `rustPlatform.buildRustPackage`'s `cargoHash`) are permitted network access because their output hash is declared up front. If upstream tarballs change or a dependency hash is stale, Nix aborts with:

```text
error: hash mismatch in fixed-output derivation '/nix/store/...-source.drv':
         specified: sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
            got:    sha256-9xK3...=
```

Never copy hashes from unverified sources; if you are updating a pinned source intentionally, set `hash = lib.fakeHash;` (or `vendorHash = lib.fakeHash;`), run `nix build`, and inspect the diff before adopting the reported `got:` SRI hash.

## Drill 3: Store, daemon, and cache failures

Store corruption, full disks, or unreachable binary caches surface as `nix-daemon` errors rather than compiler errors.

### Verifying and repairing store integrity

If a build or activation fails with `NAR hash mismatch` or `path '/nix/store/...' is corrupted`, verify the store's SQLite database against actual files on disk and repair any damaged paths from configured binary caches:

```bash
sudo nix-store --verify --check-contents --repair
```

To repair a single broken path without scanning the entire store:

```bash
sudo nix-store --repair-path /nix/store/<hash>-<name>
```

### Diagnosing why garbage collection will not free space

When `nix store gc` (or `nix-collect-garbage -d`) frees almost nothing on a full disk, an active GC root is pinning old closures. List every active root outside `/nix/var/nix/profiles`:

```bash
nix-store --gc --print-roots | grep -v '/proc/' | grep -v '/nix/var/nix/profiles/'
```

Common culprits are forgotten `./result` symlinks in home or CI workspaces, old `nix-direnv` `.direnv/` caches, and stale `nix-shell` / `nix develop` profile roots under `/nix/var/nix/gcroots/auto/`. Removing the symlink releases the closure on the next GC pass.

## Drill 4: Activation, systemd, and boot recovery

### Debugging failed `switch-to-configuration` runs

When `nixos-rebuild switch` exits non-zero during activation, check which systemd unit failed to start or reload:

```bash
systemctl --failed
journalctl -xeu <failed-unit>.service --since "10 minutes ago"
```

If an activation script (`system.activationScripts.*`) exited non-zero, inspect the `nixos-rebuild` output or journal for the script name, fix the configuration, and re-run `nixos-rebuild switch`.

### Rolling back a broken generation

If the system is still reachable over SSH or local console, roll back to the previous generation immediately:

```bash
sudo nixos-rebuild switch --rollback
```

To jump to a specific known-good generation number (for example generation `142`):

```bash
sudo nix-env -p /nix/var/nix/profiles/system --list-generations
sudo /nix/var/nix/profiles/system-142-link/bin/switch-to-configuration switch
```

### Stage-1 initrd boot failures

If a host fails before stage-2 systemd starts (for example, LUKS unlock failure or missing root filesystem module), select an earlier generation in the systemd-boot or GRUB menu at boot time. When diagnosing why the latest initrd failed, append `rd.systemd.debug_shell` (for systemd stage-1) or `boot.shell_on_fail` (for scripted stage-1) to the kernel command line in the bootloader menu to drop into an emergency shell and inspect `journalctl -b` or `/dev/mapper/`.
