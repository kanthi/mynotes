---
title: 'Nix without /nix: chroot stores, --store, and why paths bake in /nix/store'
---

# Nix without `/nix`: chroot stores, `--store`, and why paths bake in `/nix/store`

On shared HPC clusters, locked-down corporate workstations, or container images without root access, creating `/nix` at the filesystem root is often impossible. Nix can still run completely unprivileged using a **chroot store**, which stores files in a user-owned directory while presenting `/nix/store` inside a Linux user and mount namespace.

## Why Nix bakes `/nix/store` into every binary

Every Nix derivation hardcodes its store directory into build outputs at compile time:

- **ELF dynamic linker (`PT_INTERP`)**: binaries point to `/nix/store/<hash>-glibc-.../lib/ld-linux-x86-64.so.2`.
- **Shared library search paths (`DT_RUNPATH`)**: binaries embed `/nix/store/<hash>-<dep>/lib` so they never rely on `/usr/lib64` or `LD_LIBRARY_PATH`.
- **Data paths and shebangs**: `--prefix=/nix/store/...` bakes configuration, locale, and interpreter paths directly into executables and scripts.

Because Nix's output hashes and `cache.nixos.org` signatures are computed over the exact `/nix/store/...` paths, changing the logical store directory to `/home/user/.nix/store` invalidates every binary cache entry. A non-`/nix/store` logical prefix forces Nix to bootstrap and compile `gcc`, `glibc`, and every dependency from source.

## How chroot stores decouple physical storage from `/nix/store`

A chroot store (`local?root=/path/to/dir`, or simply `--store /path/to/dir`) keeps the **logical** path `/nix/store` unchanged while redirecting **physical** storage to any directory you own:

![Chroot stores map a logical /nix/store path inside a user namespace to any writable physical directory](../../images/diagram-nix-chroot-store.svg)

When Nix executes a build or `nix run` against a chroot store, it uses Linux unprivileged user namespaces (`CLONE_NEWUSER`) and mount namespaces (`CLONE_NEWNS`) to bind-mount `<root>/nix/store` over `/nix/store` inside the child process's mount table. Every binary inside that namespace resolves `/nix/store/...` normally, so `cache.nixos.org` binary substitution works with zero recompilation.

> [!IMPORTANT]
> Passing `--store /some/dir` uses a **chroot store** (`local?root=/some/dir`), which preserves `/nix/store` inside the namespace and uses binary caches. Passing `--store local?store=/some/dir` changes the logical store prefix itself and triggers a full from-source rebuild.

## Running Nix with `--store` without root

Assuming a static `nix` binary is available on the host (for example, downloaded to `~/.local/bin/nix`), you can initialize and use an unprivileged store in your home directory:

```bash
# Point Nix to a user-owned physical root
export NIX_STORE_ROOT="$HOME/.local/share/nix-root"
mkdir -p "$NIX_STORE_ROOT"

# Run a package from nixpkgs using binary cache substitution
nix --extra-experimental-features 'nix-command flakes' \
    --store "$NIX_STORE_ROOT" \
    run nixpkgs#ripgrep -- --version
```

Nix automatically initializes `$NIX_STORE_ROOT/nix/store` and `$NIX_STORE_ROOT/nix/var/nix/db/db.sqlite`, fetches the prebuilt closure from `cache.nixos.org`, and executes `rg` inside the mount namespace.

### Persisting the store URI and running interactive shells

To avoid repeating `--store` on every command, export `NIX_REMOTE`:

```bash
export NIX_REMOTE="local?root=$HOME/.local/share/nix-root"
nix --extra-experimental-features 'nix-command flakes' shell nixpkgs#jq nixpkgs#fd
```

Inside `nix shell` or `nix develop`, `/nix/store` is mounted in the shell's namespace, so every tool in the closure runs normally.

### Using `nix-user-chroot` for tools outside `nix run`

If you need to launch an editor or an arbitrary host binary that expects `/nix/store` to exist before Nix starts, wrap the session with `nix-user-chroot` (or `bwrap --bind`):

```bash
# Enter a shell where $HOME/.local/share/nix-root/nix is mounted at /nix
nix-user-chroot "$HOME/.local/share/nix-root/nix" bash -l
```

## Copying closures between a chroot store and `/nix`

Because chroot stores speak the standard Nix store protocol, you can populate an offline or rootless store from a machine that has a normal `/nix/store`:

```bash
# Copy a closure from the local daemon store into a directory-backed chroot store
nix copy --to "local?root=$HOME/.local/share/nix-root" nixpkgs#ripgrep
```

This is useful when staging toolchains onto air-gapped hosts or container build stages where only a user-writable directory is available.

## Failure modes and kernel constraints

### `error: creating a user namespace: Operation not permitted`

Chroot stores require unprivileged user namespaces (`CLONE_NEWUSER`) and mount namespaces (`CLONE_NEWNS`). Check the host kernel and security policy if namespace creation fails:

```bash
# Must be > 0
sysctl user.max_user_namespaces

# On Ubuntu 24.04+ / Debian derivatives, AppArmor may restrict unprivileged userns
sysctl kernel.apparmor_restrict_unprivileged_userns 2>/dev/null || true
```

Inside unprivileged Docker or Podman containers, nested user/mount namespaces are often blocked by the container's default seccomp profile unless `--security-opt seccomp=unconfined` (or a custom profile permitting `unshare`/`clone`) is configured.

### Broken `./result` symlinks on the host

Running `nix --store "$NIX_STORE_ROOT" build nixpkgs#hello` creates `./result -> /nix/store/...-hello-...`. From the host's root mount namespace, `/nix/store` does not exist, so `ls -l ./result/` appears dangling. Inspect or execute the build output through Nix or resolve its physical path under `$NIX_STORE_ROOT`:

```bash
# Execute via the chroot store
nix --store "$NIX_STORE_ROOT" run .#hello

# Or inspect the physical directory directly
ls -la "$NIX_STORE_ROOT$(readlink ./result)"
```

### SQLite lock contention without `nix-daemon`

A chroot store uses the `local` store backend directly rather than `nix-daemon`. Do not run parallel `nix build` processes in separate terminals against the same `local?root=...` directory at the same time; concurrent writers contend on `db.sqlite` locks and lack the build-user isolation that `nix-daemon` provides.
