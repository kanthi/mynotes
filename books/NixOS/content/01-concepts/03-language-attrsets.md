---
title: 'Nix language: values and attrsets'
---

# Nix language: values and attrsets

The Nix expression language is a pure, lazy, dynamically typed functional language designed for one job: describing nested configurations and derivation graphs without side effects. Everything you write in `flake.nix`, `configuration.nix`, or a package recipe evaluates to a value—most commonly an **attribute set** (`attrset`).

You can test every snippet in this chapter directly with `nix eval --expr '...'` or inside an interactive `nix repl` session.

## Primitive Values and Coercion Rules

Nix has a small set of primitive types. Unlike Bash or Python, Nix does not implicitly coerce numbers to strings or strings to booleans.

| Type | Examples | Notes |
| :--- | :--- | :--- |
| Integer | `42`, `-10`, `0` | 64-bit signed |
| Float | `3.14`, `1e-5` | IEEE 754 double; `1 + 1.5` promotes to float |
| Boolean | `true`, `false` | Operators: `&&`, `||`, `!`, `==`, `!=` |
| Null | `null` | Distinct from `false` and `""` |
| String | `"hello"`, `''multi\nline''` | Supports `${expr}` interpolation |
| Path | `./config.yml`, `/etc/hosts` | Resolved relative to the `.nix` file; **never quoted** |

### Strings vs Indented Strings vs Paths

Standard double-quoted strings (`"..."`) require escaping newlines and quotes. Indented strings (`''...''`) strip common leading whitespace—ideal for systemd units, shell scripts, and config files:

```nix
let
  port = 8080;
in
''
  server {
    listen ${toString port};
    # Escape literal ''${VAR} inside indented strings:
    set $upstream ''${BACKEND_HOST};
  }
''
```

Notice `${toString port}`: string interpolation `${...}` only accepts strings, paths, or derivations (attrsets with `outPath`). Passing an integer or boolean directly inside `${...}` throws a type error:

```bash
nix eval --expr 'let p = 8080; in "port=${toString p}"'
# "port=8080"
```

> [!IMPORTANT]
> Interpolating a **path** inside a string (`"${./nginx.conf}"`) copies that file into `/nix/store/<hash>-nginx.conf` at evaluation time and returns the resulting store path string. A quoted string (`"./nginx.conf"`) does *not* copy anything and remains a literal relative string.

## Lists and Structural Immutability

Lists are space-separated (not comma-separated) and may hold mixed types:

```nix
[ 1 "two" ./three { four = 4; } ]
```

Because list elements are separated by whitespace, **function application inside a list requires parentheses**:

```nix
# WRONG: parsed as a 3-element list: [ builtins.toString 1 2 ]
# [ builtins.toString 42 ]

# RIGHT: wrap the function call in parentheses
[ (builtins.toString 42) "ok" ]
```

Concatenate lists with `++` (which returns a new list; values in Nix are immutable):

```bash
nix eval --expr '[ 1 2 ] ++ [ 3 4 ]'
# [ 1 2 3 4 ]
```

## Attribute Sets: The Core Data Structure

An attribute set (`attrset`) is an unordered key-value map delimited by `{ ... }`, with each binding terminated by a semicolon `;`:

```nix
{
  hostname = "nixlab";
  port = 22;
  tags = [ "vm" "prod" ];
}
```

### Nested Dot-Assignment and Lookup

Dot notation works both when defining attrsets and when reading them:

```nix
let
  cfg = {
    services.nginx.enable = true;
    services.nginx.virtualHosts."example.com".forceSSL = true;
  };
in
{
  enabled = cfg.services.nginx.enable;
  # Safe fallback with `or` when a key might not exist:
  port = cfg.services.nginx.port or 443;
  # Existence check with `?`:
  hasTls = cfg ? services.nginx.virtualHosts."example.com".forceSSL;
}
```

Multiple dot-assignments sharing a prefix merge automatically as long as their leaf keys do not collide:

```nix
{
  services.nginx.enable = true;
  services.nginx.recommendedTlsSettings = true;
}
# Equivalent to: { services = { nginx = { enable = true; recommendedTlsSettings = true; }; }; }
```

Dynamic keys use string interpolation on the left-hand side of `=`:

```nix
let
  env = "prod";
in
{
  "${env}-api" = 8080;
}
# { prod-api = 8080; }
```

## Scoping: `let`, `inherit`, `rec`, and `with`

### `let ... in`

`let ... in` binds local variables for the expression following `in`. Bindings inside `let` can reference each other in any order (mutually recursive):

```nix
let
  host = "192.168.122.10";
  port = 5432;
  dsn = "postgres://app@${host}:${toString port}/app";
in
{ inherit host port dsn; }
```

### `inherit`

`inherit` avoids repetitive `x = x;` boilerplate. You can inherit from the surrounding scope or from a specific attrset:

```nix
let
  pkgs = { ripgrep = "rg"; fd = "fd"; jq = "jq"; };
  enable = true;
in
{
  inherit enable;
  inherit (pkgs) ripgrep fd;
}
# { enable = true; fd = "fd"; ripgrep = "rg"; }
```

### `rec { ... }`

A recursive attrset (`rec { ... }`) allows attributes to reference sibling attributes in the same set:

```nix
rec {
  pname = "my-service";
  version = "1.4.0";
  tag = "${pname}-${version}";
}
```

> [!WARNING]
> Prefer `let ... in` over `rec { ... }` for anything complex. If you pass a `rec` attrset through an override or merge it with `//`, the internal references remain bound to the *original* `rec` values rather than the overridden ones. Fixed-point functions (`lib.fix`, covered in [Nix language: functions](04-language-functions.md)) solve this cleanly.

### `with` and Why Production Code Avoids It

`with pkgs; [ ripgrep fd jq ]` brings every attribute of `pkgs` into scope for the following expression. While convenient in short snippets, `with` has two serious drawbacks in 2025–2026 Nix codebases:

1. **Static analysis blindness:** Editors (`nil`, `nixd`) and linters (`statix`, `deadnix`) cannot tell whether an identifier comes from `with` or is a typo until evaluation.
2. **Silent shadowing:** Outer `let` bindings shadow `with` attributes—*not* the other way around—leading to subtle bugs when a local variable happens to share a name with a package (e.g., `git`, `bash`, or `test`).

Prefer `inherit (pkgs) ripgrep fd jq;` inside `environment.systemPackages = builtins.attrValues { inherit (pkgs) ...; };` or explicit `pkgs.ripgrep` prefixes.

## Merging and Updating Attribute Sets

The `//` operator performs a **shallow, right-biased merge**:

```bash
nix eval --expr '{ a = 1; b = { x = 10; y = 20; }; } // { b = { x = 99; }; }'
# { a = 1; b = { x = 99; }; }
```

Notice that `b.y` disappeared! Because `//` only merges top-level keys, the right-hand `b` completely replaced the left-hand `b`.

For deep merges in plain Nix expressions, use `lib.recursiveUpdate` from `nixpkgs.lib`:

```bash
nix eval --impure --expr '
  let lib = (import <nixpkgs> {}).lib;
  in lib.recursiveUpdate { b = { x = 10; y = 20; }; } { b = { x = 99; }; }
'
# { b = { x = 99; y = 20; }; }
```

(In NixOS and Home Manager configurations, the module system performs deep option merging automatically—see [Laziness, imports, and lib](05-laziness-imports-lib.md) and [Modules as a consumer](../03-nixos-host/08-modules-as-consumer.md).)

## Common Language Failure Modes

| Error / Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `syntax error, unexpected '=', expecting ';'` | Missing semicolon at end of attrset or `let` binding | Add `;` after every `key = value;` |
| `attribute 'foo' already defined` | Defining the same key twice in one attrset (even via dot-notation) | Combine or move overrides into a separate attrset / module |
| `cannot coerce an int to a string` | Using `${port}` without `toString` | Write `${toString port}` |
| `list` contains a function instead of its result | Unparenthesized function call inside `[ ... ]` | Wrap calls: `[ (f x) ]` |
| `infinite recursion encountered` in `rec` | Binding references itself directly or via a cycle (`a = b; b = a;`) | Break the cycle with `let` or `lib.fix` |

Additional references: [Nix language overview](https://nixos.wiki/wiki/Overview_of_the_Nix_Language).
