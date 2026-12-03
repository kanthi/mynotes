---
title: Debugging and Troubleshooting Production Issues
---

# Debugging and Troubleshooting Production Issues

Production failures in NixOS systems fall into four distinct layers: **evaluation** (attribute resolution and module merging), **realization** (sandboxed derivation builds), **activation** (`switch-to-configuration` and systemd unit transitions), and **store integrity** (corrupted paths or SQLite lock contention). Isolating which layer failed determines the exact diagnostic toolset to use.

## Evaluation Debugging

Evaluation errors happen before any compiler runs or any file is downloaded. Common culprits include infinite recursion in NixOS modules, missing attributes after a `flake.lock` update, and unexpected type mismatches.

### Tracing and Interactive REPL Debugger

Run failing evaluations with `--show-trace` to inspect the full call stack, or pass `--debugger` to drop directly into the Nix REPL at the exact frame where an assertion or `throw` fired:

```bash
# Inspect stack trace on an evaluation failure
nix eval .#nixosConfigurations.prod-01.config.system.build.toplevel.drvPath --show-trace

# Drop into an interactive debugger at the point of failure
nix build .#nixosConfigurations.prod-01.config.system.build.toplevel --debugger
```

Inside the `--debugger` prompt, use `:st` to print the stack trace, `:env` to list variables bound in the current lexical scope, and `:p <expr>` to force-print lazy attribute sets.

When debugging lazy Nix expressions without halting execution, insert `lib.traceValSeqN` (or `builtins.trace`) temporarily:

```nix
let
  resolvedPorts = lib.traceValSeqN 2 config.networking.firewall.allowedTCPPorts;
in
  resolvedPorts
```

`lib.traceValSeqN 2` evaluates the value two levels deep before printing it to `stderr`, preventing `<thunk>` placeholders that obscure nested attribute sets.

### Pinpointing Unexpected Rebuilds and Closure Bloat

When a minor configuration tweak triggers a massive rebuild of `glibc` or `systemd`, compare the old and new `.drv` files with `nix-diff` (from `nixpkgs#nix-diff`):

```bash
nix-diff \
  /nix/store/aaaa...-nixos-system.drv \
  /nix/store/bbbb...-nixos-system.drv
```

To understand why a production system closure unexpectedly pulls in a heavy runtime dependency (such as `gcc` or `python3`), trace the reference chain with `nix why-depends`:

```bash
nix why-depends /run/current-system /nix/store/...-gcc-14.2.0
```

`nix why-depends` prints the exact sequence of store paths and files containing the store hash reference—often revealing an unstripped debug symbol or a wrapper script that embedded a build-time tool.

## Build and Sandbox Failures

When a derivation fails inside its isolated sandbox, Nix discards the temporary build directory unless told otherwise.

### Preserving and Re-Entering Failed Build Sandboxes

Pass `--keep-failed` (`-K`) to retain the sandbox directory on disk, and inspect logs with `nix log`:

```bash
# View the full build log of a failed derivation or store path
nix log .#packages.x86_64-linux.auth-api

# Rebuild while preserving the build directory on failure
nix build .#packages.x86_64-linux.auth-api --keep-failed
```

Nix prints the preserved directory path (for example, `/tmp/nix-build-auth-api-1.0.drv-0`). Inside that directory, `env-vars` captures every environment variable exported into the builder. To reproduce the failure interactively with the exact build inputs:

```bash
# Enter a clean shell matching the derivation's buildInputs and nativeBuildInputs
nix develop .#packages.x86_64-linux.auth-api

# Or inspect the preserved failed build directory with captured environment variables
mkdir -p /tmp/repro && cp -r /tmp/nix-build-auth-api-1.0.drv-0/* /tmp/repro/
env -i bash -c 'cd /tmp/repro && source env-vars && unpackPhase && buildPhase'
```

> [!TIP]
> If a build fails with `hash mismatch in fixed-output derivation`, an upstream tarball or Go/Cargo dependency changed silently or your `vendorHash` is stale. Never copy the reported `got: sha256-...` hash blindly without verifying why the upstream artifact changed.

## Activation and Systemd Diagnostics

A NixOS configuration can evaluate and build cleanly yet fail during `nixos-rebuild switch` when `switch-to-configuration` activates new systemd units or runs activation scripts.

### Dry-Running Activation Changes

Before applying a risky upgrade to a live host, preview which units will be stopped, restarted, or reloaded:

```bash
nixos-rebuild dry-activate --flake .#prod-01
```

If `switch` fails mid-transition, inspect the activation logs and failed units immediately:

```bash
# Check failed systemd units and recent activation journal entries
systemctl --failed
journalctl -b -u "nixos-rebuild*" -u systemd-sysusers -n 100 --no-pager

# Verify unit file syntax and dependency cycles statically
systemd-analyze verify /etc/systemd/system/auth-api.service
```

If a new generation leaves the host degraded (for example, a broken firewall rule or failing database migration), roll back immediately to the previous working generation without rebuilding:

```bash
# List available system generations
nixos-rebuild list-generations

# Switch back to the previous generation immediately
sudo /nix/var/nix/profiles/system-42-link/bin/switch-to-configuration switch
```

## Store Corruption and Daemon Recovery

Sudden power loss, full disks, or buggy filesystem drivers can corrupt files in `/nix/store` or leave stale locks in the Nix SQLite database (`/nix/var/nix/db/db.sqlite`).

### Verifying and Repairing Store Paths

Run `nix-store --verify` to cross-check every path's NAR hash on disk against the Nix database:

```bash
# Read-only integrity check of the entire store
sudo nix-store --verify --check-contents

# Repair a corrupted path by re-fetching from configured substituters
sudo nix-store --repair-path /nix/store/xxxx...-openssl-3.0.14

# Full repair pass across all store paths (slow on large stores)
sudo nix-store --verify --check-contents --repair
```

> [!WARNING]
> If a corrupted store path is a locally built derivation not present in any binary cache, `--repair-path` cannot download it and will fail. In that case, delete the path's GC root, run `nix store delete <path>`, and rebuild it from source.

### Resolving SQLite Lock Contention

Under heavy concurrent builds or abrupt `nix-daemon` kills, clients may report `database is locked` or `cannot open SQLite database`. Check for hung `nix-daemon` worker processes holding file descriptors on `/nix/var/nix/db/db.sqlite`:

```bash
sudo fuser -v /nix/var/nix/db/db.sqlite
sudo systemctl restart nix-daemon
```

## Common Failure Modes

- **Infinite recursion in `imports` or `mkIf`**: Writing `imports = lib.optionals config.services.foo.enable [ ./foo.nix ];` causes infinite recursion because Nix must evaluate `imports` to know all options before evaluating `config`. Always place `imports` unconditionally and guard module behavior inside `config = lib.mkIf cfg.enable { ... };`.
- **Impure environment leakage in `nix develop`**: Developers testing fixes inside `nix develop` (which inherits `$HOME`, `$PATH`, and local `~/.config`) may see tests pass locally that fail in `nix build` due to sandbox isolation. Always validate fixes with `nix build --rebuild` or `nix develop --ignore-environment`.
- **Silent unit restarts skipped due to `X-RestartIfChanged`**: Systemd units configured with `restartIfChanged = false` (common for `postgresql` or `docker` to avoid downtime) will keep running old binaries after `nixos-rebuild switch` until manually restarted or rebooted. Check `systemctl show <unit> -p FragmentPath,ExecMainStartTimestamp` to confirm whether a service is running the new generation's binary.
