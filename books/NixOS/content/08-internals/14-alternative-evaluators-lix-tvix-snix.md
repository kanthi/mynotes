---
title: "Alternative Nix implementations: Lix, Tvix/Snix, and Determinate Nix"
---

# Alternative Nix implementations: Lix, Tvix/Snix, and Determinate Nix

**Goal:** Understand the architectural differences between **CppNix**, **Lix**, **Determinate Nix**, and **Tvix/Snix**—how their evaluators, store models, and daemon wire protocols differ—and migrate or pin an alternative implementation cleanly on a **NixOS 26.05** host without breaking downstream tools or rollback paths.

> [!NOTE]
> Language-level conformance (`eval-okay` / `eval-fail` differences, `numtide/nix-conformance`, and portable expression rules) is covered in [One language, several evaluators](01b-nix-implementations-conformance.md). This chapter focuses on **system architecture, store and daemon protocols, and day-2 migration**.

![Architecture and store protocol boundaries across CppNix, Lix, Determinate Nix, and Tvix/Snix](../../images/diagram-nix-alternative-implementations.svg)

## Why multiple implementations exist

For nearly two decades, "Nix" meant one C++ codebase (`NixOS/nix`, often called **CppNix**). As NixOS adoption scaled across build farms, platform teams, and developer workstations, four distinct pressures split the implementation landscape:

1. **Governance and regression velocity:** Maintainers who wanted faster deprecation of legacy footguns, stricter review discipline, and incremental replacement of C++ subsystems in Rust forked CppNix into **Lix**.
2. **Commercial product surface and enterprise ergonomics:** Teams wanting turnkey multi-user installation, FlakeHub integration, parallel evaluation tuning, and extended flake primitives packaged **Determinate Nix** on top of upstream CppNix.
3. **Clean-slate modular architecture:** Contributors building large-scale remote execution, content-addressed CAS storage, and embeddable Rust evaluators rejected `libnixstore` coupling entirely in **Tvix**, whose active Rust workspace evolved into **Snix**.
4. **Upstream hardening:** Meanwhile, **CppNix 2.35 and 2.36** stabilized `--stdio` worker spawning, libstore fuzzing, build cgroup delegation, and adopted the Rust-based `NixOS/nix-installer` (see [Nix 2.36 and the official installer](../16-misc/13-nix-2-36-release-and-installer.md)).

## Architecture comparison

| Dimension | CppNix (`2.35` / `2.36`) | Lix (`2.94`–`2.96`) | Determinate Nix (`3.x`) | Tvix / Snix |
|-----------|--------------------------|---------------------|-------------------------|-------------|
| **Codebase & build** | C++20 with Meson; Rust `nix-installer` alongside | C++ forked from 2.18 era + growing Rust crates (Meson + Cargo) | Upstream CppNix base + `determinate-nixd` & custom patches | Pure Rust workspace (`snix-eval`, `snix-castore`, `snix-store`) |
| **Evaluator runtime** | Tree-walking AST evaluator + Boehm GC | Tree-walking AST evaluator + Boehm GC; modernized async I/O | Upstream evaluator + parallel/lazy-tree tuning + `builtins.wasm` | Stack-based bytecode VM (`snix-eval`) |
| **Store backend** | `libstore`: `/nix/store` + SQLite `db.sqlite` | `libnixstore`: `/nix/store` + SQLite `db.sqlite` | `libstore`: `/nix/store` + SQLite `db.sqlite` | `snix-castore`: Merkle `Directory` + `Blob` DAG over gRPC/object store |
| **Daemon protocol** | `nix-daemon` Unix socket (`--stdio` workers in 2.36) | Compatible `nix-daemon` Unix socket wire protocol | Compatible `nix-daemon` + `determinate-nixd` control plane | Trait-based gRPC services; `nar-bridge` translates NAR/HTTP |
| **NixOS 26.05 readiness** | Default (`nixVersions.nix_2_35`, stock `2.34.9`) | Production-ready via `pkgs.lixPackageSets` | Supported via upstream Determinate flake module | Experimental / library embedders; **not** a drop-in host `nix.package` |

## Deep dive: how each architecture works

### CppNix (`NixOS/nix` 2.35 and 2.36)

CppNix remains the reference behavior for `nixpkgs` evaluation and `nixos-rebuild`. As detailed in [Store and daemon](03-store-daemon.md) and [What evaluation sends to the daemon](03b-eval-daemon-traffic.md), the client (`nix` or `nix-instantiate`) evaluates Nix expressions in-process while talking to `nix-daemon` over `/nix/var/nix/daemon-socket/socket` whenever evaluation reads or writes store paths (such as `builtins.path` or `fetchTarball`).

Two architectural changes in **2.35 / 2.36** matter most for operators:

- **Lazy flake source copying (2.35):** Unreferenced files in a flake repository are not copied into `/nix/store` during evaluation, shrinking eval-time daemon traffic.
- **`--stdio` daemon workers (2.36):** Instead of a bare `fork()` from the listening daemon—which risked mutex and state corruption on macOS and multi-threaded paths—each client connection spawns a fresh worker process (`nix-daemon.worker-<peer pid>`). Per-build cgroups (`nix-build@<drv-hash>-<uid>`) expose `memory.peak` and `io.stat` when `use-cgroups` is enabled.

### Lix (`2.94`–`2.96`)

Lix forked from CppNix 2.18 and deliberately diverges on **internal cleanup** rather than changing the Nix language incompatibly:

- **Incremental Rust migration:** Components such as parts of the CLI, parsing/serialization, and async machinery are being rewritten or wrapped in Rust while preserving the `libnixstore` and `nix-daemon` contract.
- **Package-set integration in nixpkgs:** Tools like `nix-direnv`, `nix-output-monitor`, `attic-client`, and `hydra` link directly against C++ `libnixstore` headers or wrap Nix CLI flags. In nixpkgs, `pkgs.lixPackageSets.lix_2_95` (or `lix_2_96` on newer branches) provides not only `lix` itself, but also an overridden `pkgs` overlay (`nix-direnv`, `nix-eval-jobs`, `colmena`, etc.) compiled against Lix's headers.
- **Compatibility surface:** Lix intentionally removes or declines certain CppNix experimental extensions (for example, `http3` or Determinate-only flake schemas), and names its pipe-operator experimental flag `pipe-operator` (singular) rather than CppNix's `pipe-operators`.

### Determinate Nix

Determinate Nix distributes a patched CppNix core paired with a companion management daemon (`determinate-nixd`):

- **Product extensions:** Ships **flake schemas** (typed flake output structures beyond `packages`/`nixosConfigurations`), `builtins.wasm` for WebAssembly plugins during evaluation, and native FlakeHub binary cache/auth integration.
- **Always-on flakes:** Treats flakes and `nix-command` as first-class without manual `nix.conf` boilerplate on fresh installs.
- **Lock-in trade-off:** Any flake relying on `builtins.wasm` or custom Determinate schemas will fail evaluation on stock CppNix and Lix. Keep shared infrastructure flakes inside the standard schema surface if contributors use CppNix or Lix.

### Tvix and Snix (the Rust clean-slate rewrite)

Originally launched by TVL as **Tvix** (covered in [NixCon 2024 highlights](../16-misc/12-nixcon-2024-highlights.md)) and continued by the community as **Snix**, this architecture decomposes Nix into independent Rust crates instead of one monolithic `libnixstore`:

1. **`snix-eval`:** A bytecode compiler and stack-based virtual machine written in pure Rust. Unlike CppNix's recursive tree-walker with Boehm conservative GC, bytecode compilation cleanly separates parsing, scope resolution, thunk forcing, and value representation, making `snix-eval` embeddable in third-party tools.
2. **`snix-castore`:** Instead of hashing and storing every build artifact solely as a flat **NAR** (Nix Archive) blob, `castore` models filesystem trees as a **content-addressed Merkle DAG** of `Directory` protobufs and chunked `Blob`s (using BLAKE3/FastCDC). Identical files shared across two package versions are deduplicated at the chunk level before any NAR is synthesized.
3. **`snix-store` & `nar-bridge`:** Translates between `castore` trees and traditional Nix HTTP binary caches (`narinfo` + `.nar` streams) on demand, allowing Snix to read from `cache.nixos.org` or serve NARs to standard Nix clients without rewriting every upstream binary cache.
4. **Current operational boundary:** `snix-eval` already evaluates large subsets of pure Nix, and `snix-castore` / `snix-store` excel in custom remote-build or FUSE-mounted lazy-store experiments. However, full string-context parity, `fetchTree`/flake lock resolution, and Linux sandbox `nixos-rebuild` integration are still incomplete—so Snix belongs in **devShells, custom build runners, and evaluation experiments**, not as your host's `nix.package`.

## Store protocols and daemon boundaries

Understanding why **CppNix**, **Lix**, and **Determinate Nix** can share `/nix/store` on one machine—while **Snix** uses a bridge—comes down to the **daemon wire protocol** and **binary cache boundary**:

```text
Client CLI (nix build / nixos-rebuild)
   │  Unix socket: /nix/var/nix/daemon-socket/socket
   │  Handshake: magic + protocol version (e.g. 1.37)
   │  Ops: wopIsValidPath, wopQueryPathInfo, wopAddToStoreNar, wopBuildDerivation
   ▼
nix-daemon (runs as root, spawns unprivileged nixbld* / dynamic build UIDs)
   │  SQLite: /nix/var/nix/db/db.sqlite (ValidPaths, Refs, DerivationOutputs)
   │  Filesystem: /nix/store/<hash>-<name> (read-only bind mounts in build sandbox)
   ▼
Substituters (HTTPS narinfo + NAR)  <── Ed25519 signature check ──>  Remote Builders (ssh-ng://)
```

Three protocol rules govern interoperability:

1. **Client vs. daemon version skew:** Both sides negotiate the minimum supported protocol version during the socket handshake. An older client can usually talk to a newer `nix-daemon`, provided it does not rely on removed CLI flags or unknown `nix.conf` keys.
2. **Database schema stability:** CppNix 2.35/2.36 and Lix 2.94–2.96 share the core SQLite `ValidPaths` schema, allowing clean switching between them on NixOS. Experimental features that alter on-disk metadata (such as content-addressed derivation realizations) can introduce schema migrations that prevent trivial downgrades—another reason to keep production hosts on input-addressed store semantics ([CA derivations](05-ca-derivations.md)).
3. **The HTTP NAR boundary is universal:** Regardless of whether a host runs CppNix, Lix, Determinate Nix, or Snix (`nar-bridge`), every binary cache (`cache.nixos.org`, Attic, Harmonia) speaks the same `.narinfo` metadata and signed `.nar` stream.

## Practical migration on NixOS 26.05

### Migrating a NixOS 26.05 host to Lix

On NixOS 26.05, use the **numbered** `lixPackageSets` attribute so your lock pins an exact Lix release series (for example `lix_2_95`, or `lix_2_96` when tracking unstable/backports), and use `pkgs.lixPackageSets` helpers or overlay so store-linked tools stay ABI-compatible:

```nix
# modules/nix/lix.nix
{ pkgs, ... }:
let
  lixSet = pkgs.lixPackageSets.lix_2_95;
in
{
  nix.package = lixSet.lix;

  # Recompile Nix-linked tools against Lix headers to avoid libnixstore ABI mismatches
  nixpkgs.overlays = [
    (final: prev: {
      inherit (lixSet)
        nix-direnv
        nix-eval-jobs
        nix-fast-build
        colmena;
    })
  ];

  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    # Avoid CppNix-only or Determinate-only settings here
  };
}
```

Test before committing to boot:

```bash
# 1. Build the system closure without switching yet
nixos-rebuild build --flake .#lab

# 2. Diff the closure to verify only nix and Lix-linked tools changed
nix store diff-closures /run/current-system ./result

# 3. Switch and verify daemon + CLI alignment
sudo nixos-rebuild switch --flake .#lab
nix --version
systemctl status nix-daemon.service
```

> [!WARNING]
> **Watch `nix.settings` after switching:** If your configuration sets CppNix 2.35/2.36-specific keys (like `http3 = true` or `daemon-trust-override` flags) or experimental features renamed in Lix, `nix-daemon` will emit warnings or fail configuration parsing on restart. Always run `nixos-rebuild test` or check `journalctl -u nix-daemon` immediately after switching.

### Using Determinate Nix on NixOS or workstations

If an organization standardizes on Determinate Nix (for FlakeHub caching or `determinate-nixd`), import the upstream `determinate` flake input rather than hand-patching `nix.package`:

```nix
# flake.nix (excerpt for Determinate Nix on NixOS)
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    determinate.url = "https://flakehub.com/f/DeterminateSystems/determinate/3";
  };

  outputs = { nixpkgs, determinate, ... }: {
    nixosConfigurations.workstation = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        determinate.nixosModules.default
        ./hosts/workstation/configuration.nix
      ];
    };
  };
}
```

Keep portable CI checks running against stock CppNix 2.35/2.36 if downstream contributors do not run Determinate Nix.

### Evaluating Snix safely in a devShell

Because Snix is a library-first Rust reimplementation rather than a host `nix-daemon` replacement, run it inside a dedicated shell or isolated cache directory without touching `/nix/var/nix/db`:

```bash
# Evaluate a pure expression or inspect bytecode with Snix in a disposable shell
nix shell nixpkgs#snix -c snix --expr 'builtins.foldl'\'' builtins.add 0 [ 1 2 3 4 ]'
```

Use `numtide/nix-conformance` (described in [One language, several evaluators](01b-nix-implementations-conformance.md)) with a `--known` failures list whenever you test Snix against real project expressions.

## Rollback and mixed-fleet traps

| Trap | What happens | Boring fix |
|------|--------------|------------|
| **Overriding only `nix.package` to Lix** | `nix-direnv`, `hydra`, or `nix-eval-jobs` link against CppNix `libnixstore` and fail or segfault | Override store-linked tools from the matching `pkgs.lixPackageSets.*` set |
| **Unpinned `lixPackageSets.latest`** | Channel updates jump major Lix versions unexpectedly | Pin the numbered attribute (`lixPackageSets.lix_2_95` or `lix_2_96`) |
| **Mixed `nix.settings` across CppNix and Lix** | Unknown daemon keys (`http3`, renamed experimental feature IDs) break `nix-daemon` startup | Guard implementation-specific `nix.settings` with `lib.mkIf` or stick to common keys |
| **Using `builtins.wasm` in shared flakes** | Determinate Nix evaluates cleanly; CppNix and Lix throw undefined builtin errors | Restrict `builtins.wasm` and custom flake schemas to internal Determinate-only flakes |
| **Reaching for Snix as `nix.package`** | Missing `nixos-rebuild` / sandbox / flake-lock parity blocks host activation | Use Snix for embedded Rust evaluation, `castore` caching, and conformance experiments |

## Checklist

- [ ] Recorded which Nix implementation and exact version each host and CI runner pins (`nix --version`)
- [ ] Confirmed any Lix migration overrides `libnixstore`-dependent tools via `pkgs.lixPackageSets`
- [ ] Verified `nix.settings` contains no implementation-specific keys unless guarded
- [ ] Tested `nixos-rebuild build` and inspected `nix store diff-closures` before switching `nix-daemon`
- [ ] Confirmed a rollback generation exists in the boot menu in case `nix-daemon` fails to start

## Sources

- [One language, several evaluators](01b-nix-implementations-conformance.md) — conformance suite and language-level differences
- [Store and daemon](03-store-daemon.md) — `nix-daemon`, trust boundaries, and sandbox basics
- [Nix 2.36 and the official installer](../16-misc/13-nix-2-36-release-and-installer.md) — `--stdio` worker model and cgroups
- [Lix documentation & release notes](https://lix.systems/) — `lixPackageSets`, Meson/Cargo architecture, and security advisories
- [Snix documentation](https://snix.dev/) — `snix-eval`, `snix-castore`, and `nar-bridge` architecture
- [Determinate Nix manual](https://docs.determinate.systems/) — `determinate.nixosModules.default`, flake schemas, and `determinate-nixd`
