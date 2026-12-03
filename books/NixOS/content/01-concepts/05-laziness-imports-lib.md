---
title: Laziness, imports, and lib
---

# Laziness, imports, and lib

The Nix evaluator uses call-by-need (lazy) evaluation: expressions are parsed into thunks and evaluated only when their values are demanded by a strict consumer such as derivation serialization, string interpolation, or JSON export. This single property explains why importing `nixpkgs`—an attribute set containing tens of thousands of packages—takes milliseconds instead of hours, and why subtle mistakes in strictness or self-reference trigger infinite recursion errors.

## Call-by-need evaluation

When Nix evaluates an attribute set, it does not evaluate the attribute values immediately. It builds a map of attribute names to unevaluated thunks and stops at Weak Head Normal Form (WHNF).

```nix
let
  set = {
    healthy = 1 + 2;
    broken = builtins.throw "boom";
  };
in
set.healthy
```

Evaluating this expression returns `3` without triggering `set.broken`. Because nothing forces `set.broken`, its thunk is never entered.

### WHNF, `seq`, and `deepSeq`

Nix forces expressions only as deeply as the consumer requires:

- **Attribute selection (`set.a`)** forces `set` to WHNF (enough to know it is an attribute set and locate `a`), then forces `a` only if the outer expression needs `a`'s value.
- **`builtins.attrNames set`** forces `set` to WHNF to enumerate keys, leaving every attribute value as an unevaluated thunk.
- **`builtins.seq a b`** forces `a` to WHNF, discards it, and returns `b`.
- **`builtins.deepSeq a b`** recursively forces every nested attribute set and list inside `a` before returning `b`.
- **`builtins.trace msg val`** prints `msg` to `stderr` when `trace` itself is forced to WHNF, then returns `val`.

```nix
# Force evaluation of a nested structure during debugging
let
  cfg = { a = { b = 1 + 1; }; };
in
builtins.deepSeq cfg cfg.a.b
```

> [!WARNING]
> `builtins.tryEval` catches errors only at WHNF. If `builtins.tryEval { x = builtins.throw "fail"; }` runs, it returns `{ success = true; value = { x = <thunk>; }; }`—the inner `throw` explodes later when `value.x` is forced. Wrap the exact scalar or use `builtins.deepSeq` inside `tryEval` when probing nested structures.

### Lazy thunks vs. strictness leaks

Laziness is a double-edged sword in large configurations. While it prevents unused packages from evaluating, accumulating huge chains of unevaluated thunks in list folds causes stack overflows or excessive memory consumption.

```nix
# Bad: builtins.foldl (if unforced) or naive recursion builds deep thunk chains
# Good: nixpkgs.lib.foldl' forces the accumulator at each step
let
  lib = (import <nixpkgs> {}).lib;
in
lib.foldl' (acc: x: acc + x) 0 [ 1 2 3 4 5 ]
```

## Self-reference and fixed points

Nix values are immutable, yet configurations frequently need attributes to reference sibling attributes or allow downstream overlays to override earlier definitions.

### `rec` sets vs. `lib.fix`

A `rec { ... }` attribute set allows attributes to refer to each other directly, but those bindings are statically closed at definition time. If an override replaces one attribute afterward, the other attributes still point to the original binding.

```nix
# Static rec: overriding 'a' later does not update 'b'
let
  base = rec {
    a = 10;
    b = a * 2;
  };
in
base // { a = 99; } # b is still 20
```

Production Nixpkgs overlays and module systems solve this with fixed-point combinators (`lib.fix` and `lib.makeExtensible`). A fixed point passes the final resolved set `self` (or `final`) back into the function that constructs it:

```nix
let
  lib = (import <nixpkgs> {}).lib;

  mkApp = self: {
    port = 8080;
    url = "http://127.0.0.1:${toString self.port}";
  };

  overridePort = final: prev: {
    port = 9090;
  };

  resolved = lib.fix (lib.extends overridePort mkApp);
in
resolved.url # Evaluates to "http://127.0.0.1:9090"
```

Because `self.port` is inside a thunk (the string interpolation is not forced until `resolved.url` is demanded), `lib.fix` ties the knot without infinite recursion.

### Diagnosing infinite recursion

Infinite recursion occurs when an attribute's value is needed to compute the structure of the very set that defines it—most commonly when a strict operation depends on a lazy module output.

```nix
# Failure mode: NixOS module system infinite recursion
{ config, lib, ... }:
{
  # 'imports' must be known before evaluating 'config',
  # so reading 'config' inside 'imports' causes a cycle.
  imports = lib.optional config.services.nginx.enable ./nginx-tuning.nix;
}
```

The fix is to keep `imports` unconditional and place the `lib.mkIf config.services.nginx.enable { ... }` inside `./nginx-tuning.nix`. The module system merges `imports` strictly first, then evaluates `config` lazily via a fixed point.

## `import`, path literals, and IFD

The built-in `import` function parses a `.nix` file (or `default.nix` inside a directory) and returns its evaluated expression as a thunk.

### Path literals vs. strings

In Nix, `./foo.nix` is a **path literal**, not a string. When a path literal is interpolated (`"${./foo.nix}"`), Nix copies the file or directory into `/nix/store` as a content-addressed source path and substitutes its store path string.

```nix
let
  # Imports a Nix expression directly (no store copy unless interpolated)
  helper = import ./helper.nix;

  # Copies ./config.toml into /nix/store and returns the store path string
  configPath = "${./config.toml}";
in
{ inherit helper configPath; }
```

> [!IMPORTANT]
> In pure flake evaluation (`nix build`, `nix eval`), reading files via string paths (e.g., `import "/etc/nixos/custom.nix"`) fails because pure evaluation restricts filesystem access to tracked paths within the flake tree or explicit store paths. Always use relative path literals (`./...`) inside flakes.

### Import From Derivation (IFD)

If you pass a derivation's output path to `import` or `builtins.readFile`, Nix must pause evaluation, realize that derivation in the builder sandbox, and then resume evaluation using the build output:

```nix
# Import From Derivation (IFD) — avoid in shared libraries and NixOS configs
let
  generated = pkgs.runCommand "gen-nix" {} ''
    echo '{ message = "built at eval time"; }' > $out
  '';
in
import generated
```

IFD serializes evaluation and building, breaking parallel evaluation pipelines in CI systems (Hydra, Garnix, Hercules CI) and slowing down `nix flake check`. Many production repositories enforce `nix eval --no-allow-import-from-derivation` in CI to reject IFD outright. Prefer generating target artifacts at build time or committing generated Nix/JSON lockfiles (such as `gomod2nix.toml` or `cargo2nix` outputs) to Git.

## The `nixpkgs.lib` standard library

`nixpkgs.lib` is a pure Nix library bundled with `nixpkgs`. It contains zero derivations and can be evaluated without instantiating `pkgs` for a specific CPU architecture—in flakes, access it directly as `inputs.nixpkgs.lib`.

| Namespace | Key Functions | Production Use Case |
| :--- | :--- | :--- |
| `lib.attrsets` | `mapAttrs`, `filterAttrs`, `recursiveUpdate`, `attrByPath` | Transforming host inventories, merging defaults |
| `lib.lists` | `foldl'`, `flatten`, `optionals`, `unique` | Composing conditional package or argument lists |
| `lib.strings` | `concatMapStringsSep`, `optionalString`, `hasPrefix`, `splitString` | Generating config file blocks cleanly |
| `lib.trivial` | `pipe`, `id`, `const`, `warn` | Composing multi-step data transformations |
| `lib.modules` | `mkIf`, `mkMerge`, `mkOption`, `mkDefault`, `mkForce` | Writing declarative NixOS and Home Manager modules |

### Practical `lib.pipe` and `lib.attrsets` example

Using `lib.pipe` avoids deeply nested parentheses when filtering and formatting structured data:

```nix
let
  lib = (import <nixpkgs> {}).lib;
  services = {
    api = { port = 8000; public = true; };
    worker = { port = 8001; public = false; };
    metrics = { port = 9090; public = true; };
  };

  publicPorts = lib.pipe services [
    (lib.filterAttrs (_name: cfg: cfg.public))
    (lib.mapAttrsToList (name: cfg: "${name}:${toString cfg.port}"))
  ];
in
publicPorts # [ "api:8000" "metrics:9090" ]
```

## Debugging evaluation failures

When lazy evaluation produces an unexpected value or an infinite recursion trace:

1. **Print intermediate thunks without altering return values** using `lib.traceValSeq` (deeply forces and prints) or `lib.traceSeqN 2` (prints up to depth 2).
2. **Pass `--show-trace`** to `nix eval` or `nix build` to view the full call stack of thunks leading to an error.
3. **Drop into the interactive debugger** with `nix eval --debugger .#nixosConfigurations.host.config.services.nginx` (available in modern Nix) to inspect `builtins` and local variables at the exact frame where evaluation threw.

> [!TIP]
> Avoid leaving `builtins.trace` calls in committed library code—they pollute `stderr` for every consumer. Use `lib.warn` for deprecation notices that should surface during evaluation.

## Related chapters

- [Attribute sets](03-language-attrsets.md)
- [Functions](04-language-functions.md)
- [Derivations as an idea](06-derivations.md)
