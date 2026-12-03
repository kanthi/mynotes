---
title: The evaluator
---

# The evaluator

Every `nix build`, `nix eval`, and `nixos-rebuild` begins in the Nix evaluator: a purely functional, lazily evaluated interpreter that transforms `.nix` source trees into attribute sets and `.drv` derivation files without executing build scripts. When evaluation slows to a crawl, consumes gigabytes of RAM, or fails with an obscure infinite recursion error, the root cause lies in how thunks, string contexts, and store imports interact inside the evaluator.

## From source text to AST and thunks

The evaluator processes Nix expressions in two distinct phases:

1. **Parsing and static binding**: The parser (Bison/Flex in C++ Nix and Lix) converts `.nix` files into an Abstract Syntax Tree (`Expr`). Lexical variables (`let ... in`, function arguments, `inherit`) are resolved to stack/environment offsets at parse time. Dynamic `with` scopes cannot be resolved statically and require runtime attribute lookups along the `with` chain.
2. **Lazy thunk evaluation**: Expressions are not computed until a strict operation demands their value (such as printing JSON, writing a `.drv` file, or branching on an `if` condition). Unevaluated expressions are stored as **thunks**—heap-allocated closures pairing an AST pointer with its lexical environment.

When a thunk is forced, it overwrites itself in place with its evaluated result (call-by-need memoization). While a thunk is actively being evaluated, it is marked as a **blackhole**. If evaluation re-enters the same blackholed thunk—for example, `let x = x + 1; in x`—the evaluator aborts immediately with `error: infinite recursion encountered`.

```nix
# Only the `a` branch is forced; `b` remains an unevaluated thunk
let
  x = {
    a = 1 + 2;
    b = throw "never evaluated";
  };
in
x.a
```

> [!NOTE]
> Attribute set keys are strict, while attribute values are lazy. In `{ ${keyExpr} = valExpr; }`, `keyExpr` is forced immediately when the attribute set is constructed, whereas `valExpr` remains a thunk until accessed.

## Forcing evaluation with seq and deepSeq

Because Nix is lazy, errors inside unused attributes stay hidden. When testing or debugging, you can force evaluation explicitly:

- `builtins.seq a b`: Evaluates `a` to **Weak Head Normal Form (WHNF)**—meaning `a` is evaluated just enough to know its top-level type (e.g., an attrset or list), without evaluating its elements—and then returns `b`.
- `builtins.deepSeq a b`: Recursively forces every attribute and list element inside `a` before returning `b`.

```bash
# Force full evaluation of a NixOS host's systemd service names
nix eval .#nixosConfigurations.web-01.config.systemd.services \
  --apply 's: builtins.attrNames s'
```

## String contexts and dependency tracking

Nix strings are not plain byte arrays. Every string carries an optional **string context** (`NixStringContext`): a set of store paths and derivation outputs that must exist before the string's contents are valid at runtime.

When you interpolate a derivation into a string:

```nix
let
  pkgs = import <nixpkgs> {};
in
"#!/bin/sh\nexec ${pkgs.hello}/bin/hello \"$@\"\n"
```

1. The evaluator forces `pkgs.hello` to produce its `.drv` file in `/nix/store`.
2. It records `!<out>!/nix/store/...-hello.drv` in the resulting string's context.
3. When another derivation consumes this string (for example via `writeShellScript`), the evaluator automatically adds `hello.drv` to `inputDrvs` of the consuming derivation.

Inspect or strip string contexts using built-in primitives:

```nix
# View the hidden dependency context attached to a string
builtins.getContext "${pkgs.hello}/bin/hello"

# Strip context (rarely safe; breaks build-time dependency tracking)
builtins.unsafeDiscardStringContext "${pkgs.hello}/bin/hello"
```

> [!CAUTION]
> Using `builtins.unsafeDiscardStringContext` on a path that will be referenced at build or runtime breaks closure completeness: Nix will not build the referenced derivation or copy it to remote hosts. Use it only for pure metadata or display strings that never touch `/nix/store` at runtime.

## Import From Derivation (IFD)

**Import From Derivation (IFD)** occurs when the evaluator calls `builtins.readFile`, `builtins.readDir`, or `import` on a path backed by a derivation string context:

```nix
let
  generated = pkgs.runCommand "gen.nix" {} ''
    echo '{ greeting = "hello"; }' > "$out"
  '';
in
import generated
```

To continue evaluating the Nix expression, the evaluator must pause, call `nix-daemon` to build `generated.drv`, and read the resulting `/nix/store/...-gen.nix` file.

IFD introduces severe operational drawbacks:

- **Serializes evaluation**: The evaluator blocks on `nix-daemon` builds mid-evaluation, destroying parallelism across `nix build` and CI matrix jobs.
- **Breaks `nix flake check` / pure tooling**: `nix flake show` and evaluation-only CI runners often run with `--no-allow-import-from-derivation` (`allow-import-from-derivation = false`) and fail immediately on IFD.
- **Triggers unintended builds during `nix eval`**: Even inspecting an attribute triggers a full build of the IFD dependency.

Prefer pure Nix transformations (`lib.importJSON`, `lib.importTOML`, `pkgs.formats`) or pre-generated checked-in lock/manifest files over IFD in NixOS configurations.

## Pure evaluation and the eval cache

Flake commands (`nix build .#...`, `nix eval .#...`) enable **pure evaluation** (`--pure-eval`) by default:

- Environment variables (`builtins.getEnv`), current wall-clock time (`builtins.currentTime`), and `<nixpkgs>` lookup paths (`NIX_PATH`) are disabled or return empty values.
- Only inputs declared in `flake.nix` and locked in `flake.lock`—copied into `/nix/store` as immutable trees—can be read.
- **Eval cache**: Nix caches the result of pure flake attribute evaluations in `~/.cache/nix/eval-cache-v6/` keyed by the input fingerprint. Re-running `nix build .#nixosConfigurations.web-01.config.system.build.toplevel` skips re-evaluating unchanged NixOS modules until a file in the flake tree or `flake.lock` changes.

When debugging dynamic local paths or testing temporary overrides, pass `--impure` explicitly rather than embedding impure lookups in production modules.

## Profiling evaluation bottlenecks

When evaluation stalls or consumes excessive memory, measure before guessing:

```bash
# Print heap, thunk, and attrset allocation statistics
NIX_SHOW_STATS=1 nix eval .#nixosConfigurations.web-01.config.system.build.toplevel.drvPath

# Generate a folded stack flamegraph of Nix function calls (Nix 2.20+ / Lix)
nix eval .#nixosConfigurations.web-01.config.system.build.toplevel.drvPath \
  --option eval-profiler flamegraph \
  --option eval-profile-file /tmp/nix-eval.folded
```

Three common evaluator anti-patterns appear immediately in `NIX_SHOW_STATS=1` and flamegraphs:

1. **Re-importing `nixpkgs` inside modules or overlays**: Calling `import nixpkgs { inherit system; }` per host or per package instantiates a fresh `nixpkgs` fixpoint every time, multiplying RAM usage. Pass `pkgs` from a single top-level instantiation or `nixpkgs.legacyPackages.${system}`.
2. **Unfiltered `src = ./.` in derivations**: Referencing `./.` inside a NixOS module copies the entire Git repository (including `.git/` and `result` symlinks) into `/nix/store` on every evaluation. Always filter sources with `lib.fileset.toSource` or `lib.cleanSource`.
3. **Deeply nested `//` updates in loops**: Chaining `acc // { ... }` inside `builtins.foldl'` allocates `O(n^2)` intermediate attribute sets. Use `builtins.listToAttrs` (`O(n)`) instead.
