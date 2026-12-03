---
title: What evaluation sends to the daemon
---

# What evaluation sends to the daemon

Evaluation is often described as "pure," which can leave the impression that `nix eval` runs entirely in memory without touching `nix-daemon`. In reality, evaluating any non-trivial Nix expression or flake generates continuous RPC traffic over `/nix/var/nix/daemon-socket/socket`—copying local source trees, writing `.drv` files, querying path validity, and even triggering full builds when Import From Derivation (IFD) is encountered.

Mapping which Nix language constructs emit daemon RPCs explains why a seemingly small `nix eval` can stall for minutes or fill `/nix/store` with gigabytes of untracked sources.

## The eval-to-daemon RPC map

Every time the evaluator crosses from in-memory Nix values into store-backed artifacts, it issues one or more worker protocol operations to `nix-daemon`:

| Nix construct | Daemon RPC | What crosses the socket |
| :--- | :--- | :--- |
| Path literal (`./src`, `${./file}`) | `wopAddToStore` / `wopAddMultipleToStore` | Recursively streams directory/file NAR bytes into `/nix/store` |
| `builtins.path { path = ./.; filter = ...; }` | `wopAddToStore` | Streams filtered NAR bytes into `/nix/store` |
| `builtins.toFile "name" "text"` | `wopAddTextToStore` | Sends raw text content + references to write a store file |
| `derivation { ... }` (when `.drvPath` / `.outPath` is forced) | `wopAddTextToStore` (or `wopAddToStore`) | Serializes ATerm `.drv` file and writes it to `/nix/store` |
| `builtins.fetchTarball` / `fetchGit` / `fetchTree` | `wopIsValidPath`, `wopQueryPathInfo`, `wopAddToStore` | Checks cache; if missing, fetches and imports NAR into `/nix/store` |
| Flake evaluation (`nix eval .#...`) | `wopAddToStore` (without `lazy-trees`) | Copies the entire flake directory (tracked files or worktree) into `/nix/store` |
| Import From Derivation (`import "${drv}/file.nix"`) | `wopBuildPathsWithResults` | **Blocks evaluation** until `nix-daemon` builds `drv` and returns its output |

> [!NOTE]
> Pure arithmetic, string manipulation, attribute-set merging, and `lib.evalModules` on pure Nix files emit **zero** daemon RPCs until a path literal, `builtins.toFile`, or derivation output path is forced into a string.

## When `derivation` actually writes a `.drv`

Evaluating `pkgs.hello` does not write `/nix/store/...-hello.drv` unless an attribute that depends on the derivation's store path—such as `.drvPath`, `.outPath`, or `"${pkgs.hello}"`—is forced:

```nix
# Force nothing store-related: zero .drv files written
let pkgs = import <nixpkgs> {}; in pkgs.hello.meta.description

# Force .outPath: evaluator must hash inputs and write hello.drv + all input .drvs
let pkgs = import <nixpkgs> {}; in "${pkgs.hello}"
```

Because a derivation's output path (`outPath`) is computed from the hash modulo of its `.drv` ATerm (see [store path computation](03d-store-path-computation.md)), forcing `"${pkgs.hello}"` forces the evaluator to instantiate `hello.drv` and transitively instantiate every dependency `.drv` in `buildInputs` and `nativeBuildInputs`, streaming each `.drv` text to `nix-daemon` via `wopAddTextToStore`.

## Flakes and the eager-copying problem (`lazy-trees`)

In upstream CppNix without `lazy-trees`, evaluating **any** attribute of a dirty Git flake—even `nix eval .#lib.version`—copies the entire Git-tracked tree (or working directory for `path:`) into `/nix/store` via `wopAddToStore` before evaluation begins.

If your repository contains large test fixtures, un-ignored assets, or `docs/` alongside Nix code:
1. Every single edit to `README.md` or a Nix file changes the top-level source NAR hash.
2. `nix-daemon` writes a brand-new multi-hundred-megabyte copy of the repo into `/nix/store`.
3. `nix eval` pays the I/O and hashing cost on every invocation.

In 2025–2026, **lazy trees** (pioneered in Determinate Nix and upstreamed incrementally in Nix 2.26+/2.30+ under experimental/feature flags) resolves paths lazily from the working tree or flake input without copying the entire repository into `/nix/store` unless a derivation or `builtins.path` actually references a subtree. Even with lazy trees, explicit `lib.fileset` filtering on derivation `src` attributes remains essential so builds only depend on relevant files.

## Observing eval-daemon traffic live

You can measure exactly what an evaluation sends to `nix-daemon` using `strace` on the Unix socket or by pointing `--eval-store` at a separate local store:

```bash
# Count socket writes and inspect paths sent during flake evaluation
strace -e trace=connect,sendto -s 120 -f \
  nix eval --raw .#nixosConfigurations.myhost.config.networking.hostName \
  2>&1 | grep -E "daemon-socket|\\.drv|wop" | head -n 40
```

To test whether an expression is truly free of store mutations or IFD, run evaluation with `--read-only`:

```bash
# Fails immediately if evaluation attempts to write a .drv, copy a path, or build IFD
nix eval --read-only .#nixosConfigurations.myhost.config.networking.hostName
```

> [!TIP]
> Running `nix eval --read-only` (or using `--eval-store dummy` in CI lint steps) is a fast smoke test for unintended path copying or Import From Derivation in pure library evaluations.

## Failure modes and production mitigations

- **Eval-time disk exhaustion**: Unfiltered `./.` path literals in monorepos copy `node_modules/`, `target/`, or `.git/` into `/nix/store` on every evaluation. Always wrap `src` in `lib.fileset.toSource` or `builtins.path` with a strict filter.
- **IFD serialization bottleneck**: Evaluators like `hydra-eval-jobs` or `nix-eval-jobs` evaluate attributes across worker processes, but any `import (pkgs.runCommand ...)` stalls the worker on `wopBuildPathsWithResults`. Keep `allow-import-from-derivation = false` in CI checks where fast eval is required, and pre-generate lockfile/codegen artifacts into Git instead.
- **Permission denied on `daemon-socket` in containers**: Inside rootless containers or restricted sandboxes where `nix-daemon` is not running, `NIX_REMOTE=daemon` fails at `connect()`. Pass `--store local` (single-user) or mount the host daemon socket intentionally with `allowed-users` scoping.

See [store and daemon](03-store-daemon.md) for the daemon's trust and sandbox model, [builtins.readFile eval cost](03c-builtins-readfile-eval-cost.md) for memory costs of reading files during eval, and [Nix performance](04-nix-performance.md) for profiling large evaluations.
