---
title: 'Nix language: functions'
---

# Nix language: functions

Every NixOS module, package recipe in `nixpkgs`, and `flake.nix` `outputs` block is a **function**. Understanding how Nix handles single-argument currying, attribute-set destructuring, `callPackage` dependency injection, fixed points, and overlays turns opaque evaluation errors into straightforward fixes.

## Single-Argument Lambdas and Currying

In Nix, every function takes **exactly one argument** and returns one value. Functions have no names of their own unless bound in `let` or an attrset:

```nix
let
  addOne = x: x + 1;
in
addOne 41
# 42
```

Multi-argument functions are written via **currying**—a function that takes the first argument and returns another function expecting the next:

```nix
let
  add = a: b: a + b;
  add10 = add 10;   # partial application: returns (b: 10 + b)
in
[ (add 2 3) (add10 5) ]
# [ 5 15 ]
```

Function application is **left-associative** and binds tighter than arithmetic or list operators:

- `f a b` means `(f a) b`.
- `f a + b` means `(f a) + b`.
- `f (a b)` passes the result of `a b` as the single argument to `f`.

### Chaining Transformations with `lib.pipe`

Nested parentheses become unreadable quickly. In `nixpkgs.lib`, `lib.pipe` threads a value forward through a list of single-argument functions:

```nix
let
  lib = (import <nixpkgs> {}).lib;
in
lib.pipe [ 1 2 3 4 5 ] [
  (builtins.filter (x: x > 2))
  (builtins.map (x: x * 10))
  builtins.head
]
# 30
```

## Attribute-Set Patterns and Destructuring

Because Nix functions take one argument, functions that need many named parameters accept an **attribute set** and destructure it in the parameter list:

```nix
let
  connect = { host, port ? 5432, tls ? true }:
    "postgres://${host}:${toString port}?sslmode=${if tls then "require" else "disable"}";
in
connect { host = "db.internal"; }
# "postgres://db.internal:5432?sslmode=require"
```

Three pattern features govern how strict or flexible a function is:

| Pattern Syntax | Behavior on Extra Keys | Captures Whole Arg? |
| :--- | :--- | :--- |
| `{ a, b ? 1 }:` | **Errors** if caller passes unknown key `c` | No |
| `{ a, b ? 1, ... }:` | **Ignores** extra keys (`...` ellipsis) | No |
| `args@{ a, ... }:` (or `{ a, ... }@args:`) | Ignores extra keys | Yes, bound to `args` |

> [!TIP]
> Omit `...` when writing package recipes (`callPackage`) or helper functions that should reject typos. Reserve `...` for NixOS modules (`{ config, pkgs, lib, ... }:`) and flake `outputs` (`{ self, nixpkgs, ... }:`), where the caller intentionally passes many shared arguments you may not use.

## The `callPackage` Pattern

Packages in `nixpkgs` are written as functions that declare their dependencies as an attrset pattern:

```nix
# hello-tool.nix
{ lib
, stdenv
, fetchFromGitHub
, pkg-config
, openssl
, enableTls ? true
}:

stdenv.mkDerivation {
  pname = "hello-tool";
  version = "1.0.0";
  # ...
  nativeBuildInputs = [ pkg-config ];
  buildInputs = lib.optional enableTls openssl;
}
```

When you invoke `pkgs.callPackage ./hello-tool.nix { }`:

1. `callPackage` inspects the function's parameter names using `builtins.functionArgs`.
2. For each parameter name, it looks up the matching attribute in `pkgs` (`lib`, `stdenv`, `openssl`, etc.) and supplies it automatically.
3. Any attributes in the second argument `{ enableTls = false; }` override what `pkgs` would have supplied.
4. `callPackage` attaches `.override` and `.overrideAttrs` methods to the returned derivation.

### `.override` vs `.overrideAttrs`

These two customization methods operate at different layers:

- **`.override`** re-invokes the `callPackage` *function* with different arguments (before `mkDerivation` runs). Use it to toggle feature flags or swap a dependency:
  ```nix
  pkgs.hello-tool.override { enableTls = false; }
  ```
- **`.overrideAttrs`** modifies the attribute set passed *into* `stdenv.mkDerivation` (after the function has run). Use it to swap `src`, bump `version`, or add `patches`:
  ```nix
  pkgs.ripgrep.overrideAttrs (old: {
    patches = (old.patches or []) ++ [ ./custom.patch ];
  })
  ```

## Fixed Points and Overlays

Earlier in [Nix language: values and attrsets](03-language-attrsets.md), `rec { ... }` failed to update internal references when overridden. Nix solves self-referential overrideable sets using **fixed-point combinators** (`lib.fix`):

```nix
let
  # Minimal fixed-point combinator:
  fix = f: let x = f x; in x;

  base = self: {
    version = "1.0";
    name = "app-${self.version}";
  };
in
fix base
# { name = "app-1.0"; version = "1.0"; }
```

Because Nix is lazy, `x = f x` evaluates as long as `name` does not depend on `name` itself. When you extend `base` with an override that sets `version = "2.0"`, `self.version` resolves to `"2.0"`, so `name` automatically becomes `"app-2.0"`.

### Overlays (`final: prev:`)

Nixpkgs uses this exact fixed-point mechanism for **overlays**. An overlay is a function of two arguments—`final` (the fixed point after all overlays apply) and `prev` (the package set before this overlay):

```nix
final: prev: {
  my-cli = prev.callPackage ./pkgs/my-cli.nix { };

  ripgrep = prev.ripgrep.overrideAttrs (old: {
    doCheck = false;
  });
}
```

> [!CAUTION]
> Always derive a modified package from `prev.<pkg>` (not `final.<pkg>`). Writing `ripgrep = final.ripgrep.overrideAttrs ...` makes `ripgrep` depend on its own final value, triggering `infinite recursion encountered`. Use `final` only when referencing *other* packages (e.g., `buildInputs = [ final.openssl ];`) so your package picks up any overlays applied to those dependencies.

## Failure Modes and Debugging

| Error Message | Cause | Resolution |
| :--- | :--- | :--- |
| `function 'anonymous lambda' called without required argument 'foo'` | Caller omitted a non-defaulted parameter in `{ foo, ... }:` | Supply `foo` in the call site or add a default `foo ? null` |
| `function 'anonymous lambda' called with unexpected argument 'bar'` | Caller passed `bar`, but function pattern lacks `bar` and lacks `...` | Fix the typo in the caller, or add `, ...` to the function pattern |
| `infinite recursion encountered` in an overlay | Referenced `final.pkg` inside the definition of `pkg` itself | Replace `final.pkg` with `prev.pkg` |
| `value is a function while a set was expected` | Forgot an argument to a curried function (e.g., `import ./file.nix` returned a lambda) | Pass the required argument, or use `pkgs.callPackage ./file.nix {}` |
| `callPackage` misses `args@{ ... }:` parameters | `builtins.functionArgs` only inspects explicit `{ a, b }:` keys, not keys accessed via `args.c` | List all dependencies explicitly in the `{ a, b, c }:` pattern |

## Function contracts and module types

The NixOS module system validates option values against declared types, but a function-valued option is generally checked as “is a function?” rather than proving the function's full input and output contract. When a library accepts callbacks, document the expected argument shape and result, and add evaluation or unit checks that exercise representative calls. Do not confuse module option types with a static type system for arbitrary Nix functions. See [function types in Nix](https://garnix.io/blog/typed-function-types).
