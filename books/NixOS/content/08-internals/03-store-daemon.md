---
title: Store and daemon
---

# Store and daemon

Every Nix build, profile switch, and garbage collection run converges on two components: the **Nix store** (`/nix/store` plus its SQLite metadata database) and **`nix-daemon`**, the privileged worker process that arbitrates mutations to that store. Separating unprivileged evaluation from privileged store operations is what allows multiple users and CI runners to share a single machine without corrupting build outputs or escaping the sandbox.

## Store layout and the SQLite metadata database

On disk, `/nix/store` holds immutable files and directories (mode `0444`/`0555`, owned by `root` in multi-user installs). Because filesystem metadata alone cannot track build provenance, cryptographic signatures, or dependency edges efficiently, `nix-daemon` maintains `/nix/var/nix/db/db.sqlite`:

- **`ValidPaths`**: Records every registered store path (`path`, `hash` as `sha256:...` of its NAR serialization, `registrationTime`, `deriver`, `narSize`, `ultimate`, `sigs`, and `ca` for content-addressed paths).
- **`Refs`**: Directed edges (`referrer`, `reference`) recording which store paths contain references to which other store paths. Garbage collection traverses this table—not the filesystem—to compute closures.
- **`DerivationOutputs`**: Maps `(drv, id) -> path` for quick lookup of built outputs.

> [!CAUTION]
> Never write to `/nix/store` or `/nix/var/nix/db/db.sqlite` directly with shell tools (`cp`, `rm`, `sqlite3` writes). A file placed in `/nix/store` without a `ValidPaths` entry is invisible to Nix and will be overwritten or deleted; deleting a path manually leaves dangling `ValidPaths` rows that break builds until `nix-store --verify --check-contents --repair` is run.

You can safely inspect the store database using Nix's CLI or read-only SQLite queries:

```bash
# Inspect store configuration and health
nix store info --store daemon

# Query full metadata for a store path (NAR hash, size, signatures, references)
nix path-info --json --sigs --closure-size "$(which bash)" | jq .

# Read-only SQLite inspection of the 5 largest registered store paths
sqlite3 -readonly /nix/var/nix/db/db.sqlite \
  "SELECT path, narSize FROM ValidPaths ORDER BY narSize DESC LIMIT 5;"
```

## `nix-daemon` and the worker protocol

In a multi-user installation (all NixOS hosts and standard Linux multi-user installs), unprivileged clients never touch `/nix/store` or `db.sqlite` directly. Instead, `NIX_REMOTE=daemon` (the default when `/nix/var/nix/daemon-socket/socket` exists and is writable) routes all store operations over a Unix domain socket.

When a client connects:
1. **Handshake**: Client and daemon exchange magic bytes (`0x6e697863` / `0x6478696f`), protocol version (e.g., `1.37`), CPU/OS features, and client `trusted` status.
2. **RPC opcodes**: The client issues integer worker operations (`wop*`):
   - `wopIsValidPath` / `wopQueryPathInfo`: Check whether a path exists in `ValidPaths` and retrieve its NAR hash, references, and signatures.
   - `wopAddToStore` / `wopAddToStoreNar`: Stream local source trees or NARs into `/nix/store`.
   - `wopBuildDerivation` / `wopBuildPathsWithResults`: Ask the daemon to spawn a sandboxed builder for a `.drv`.
   - `wopCollectGarbage`: Run mark-and-sweep GC against GC roots in `/nix/var/nix/gcroots/`.
3. **Log streaming**: During builds, the daemon multiplexes builder stdout/stderr back to the client using `STDERR_NEXT` and `STDERR_READ` frames until `STDERR_LAST` signals completion.

## The trust boundary: `allowed-users` vs `trusted-users`

Nix's multi-user security model hinges on two settings in `/etc/nix/nix.conf`:

- **`allowed-users`**: Users permitted to connect to `nix-daemon` at all. They can evaluate expressions, trigger sandboxed builds of pure derivations, and fetch **signed** paths from configured `substituters`. They **cannot** disable the sandbox, add arbitrary unsigned binary caches, or import unsigned NARs.
- **`trusted-users`**: Users whom `nix-daemon` trusts unconditionally.

> [!WARNING]
> Granting a user `trusted-users` access is **equivalent to granting passwordless `root`**. A trusted user can instruct `nix-daemon` to bind-mount host paths into a build sandbox (`extra-sandbox-paths`), disable sandboxing (`--option sandbox false`), or import a trojanized NAR into `/nix/store` that another user or systemd unit later executes.

Keep `trusted-users = [ "root" "@wheel" ]` tightly scoped—never add CI service accounts or unprivileged web runners to `trusted-users` unless you intend them to have full host control. For remote deployment tools (`deploy-rs`, `colmena`, `nixos-rebuild --target-host`), prefer signed binary caches or a dedicated minimal SSH user with `trusted-users` only when strictly required for unsigned local pushes.

## Linux build sandbox mechanics

When `sandbox = true` (the NixOS default), `nix-daemon` isolates every derivation build inside Linux namespaces before executing `builder`:

1. **User & UID isolation**: The builder runs as an unprivileged build user (`nixbld1`–`nixbld32`, or dynamic UIDs with `auto-allocate-uids = true`).
2. **Mount namespace**: A private rootfs is assembled with only `/nix/store` paths declared in `inputDrvs` / `inputSrcs` bind-mounted read-only, a fresh `/build` working directory, minimal `/dev` and `/proc`, and a deterministic `/etc/passwd` + `/etc/group`.
3. **Network namespace**: A private loopback-only network namespace blocks all outbound and inbound network traffic—except for **fixed-output derivations (FODs)** (which declare `outputHash` + `outputHashAlgo`), where network access is permitted because the output is verified cryptographically against `outputHash`.
4. **PID & IPC namespaces**: The builder sees only its own process tree and cannot signal or inspect host processes.

## Store transports in 2025–2026

The same store abstraction supports multiple URI schemes via `--store` or `--eval-store`:

| URI scheme | Transport | Typical use |
| :--- | :--- | :--- |
| `daemon` | Unix socket `/nix/var/nix/daemon-socket/socket` | Default multi-user host operations |
| `local` | Direct filesystem + SQLite (single-user / root) | Container builds or recovery when daemon is down |
| `ssh-ng://host` | Multiplexed worker protocol over SSH | Remote builders (`nix.buildMachines`) and `nix copy` |
| `https://cache.example` | HTTP binary cache (`narinfo` + `.nar.zst`/.xz) | Substituters (Cachix, Attic, Harmonia, `cache.nixos.org`) |
| `s3://bucket` | AWS S3 / S3-compatible object store | Self-hosted binary caches (`nix copy --to s3://...`) |

## Operational failure modes

- **SQLite `database is locked`**: Occurs when a long-running `nix store gc` holds a write lock while concurrent builds or `nix copy` processes attempt to register paths. Avoid running aggressive cron GC simultaneously with CI builds; prefer `gc.automatic` with `min-free` / `max-free` thresholds or schedule GC during quiet windows.
- **Orphaned `.lock` files or corrupt store paths**: If `nix-daemon` is `SIGKILL`ed mid-build or the host loses power, a store path may exist on disk without a valid `ValidPaths` entry or with truncated files. Run `sudo nix store verify --all` (or `nix-store --verify --check-contents --repair`) to detect and repair corrupted paths from substituters.
- **User-namespace exhaustion**: High `max-jobs` values on hosts with strict `user.max_user_namespaces` sysctl limits fail with `clone: No space left on device`. Raise `user.max_user_namespaces` in `boot.kernel.sysctl` on busy build servers.

See [eval-daemon traffic](03b-eval-daemon-traffic.md) for what evaluation sends over the socket before any build starts, [store path computation](03d-store-path-computation.md) for how paths are hashed, and [store profiles and GC](../02-nix-on-linux/03-store-profiles-and-gc.md) for day-to-day garbage collection.
