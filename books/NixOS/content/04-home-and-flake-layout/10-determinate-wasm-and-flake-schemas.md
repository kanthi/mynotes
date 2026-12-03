---
title: 'Determinate Nix: Wasm in Expressions and Flake Schemas'
---

# Determinate Nix: Wasm in Expressions and Flake Schemas

Determinate Nix (the downstream Nix distribution maintained by Determinate Systems) ships two features aimed at long-standing pain points in upstream Nix: `builtins.wasm` for running sandboxed WebAssembly modules during expression evaluation, and **Flake Schemas** for typing and inspecting custom flake outputs beyond the hardcoded list in the upstream `nix` CLI. Both features preserve Nix's evaluation purity while removing the need for Import From Derivation (IFD) hacks and rigid output conventions.

## `builtins.wasm`: deterministic compute at evaluation time

The Nix expression language is intentionally minimal—it excels at manipulating attribute sets and strings, but lacks native parsers for complex binary formats, fast cryptographic hashing beyond basic builtins, or domain-specific lockfile resolvers (such as `Cargo.lock`, `uv.lock`, or `go.sum` dependency graphs). Historically, projects solved this in one of two ways:

1. Writing fragile regex-based parsers in pure Nix, which are slow and blow up evaluator memory.
2. Using **Import From Derivation (IFD)**: running a native tool inside a derivation to emit a `.nix` or `.json` file, then calling `builtins.import` on the result—which blocks parallel evaluation, breaks `nix flake show` in restricted mode, and fails completely when IFD is disallowed.

`builtins.wasm` eliminates both workarounds by letting the Nix evaluator execute a compiled `.wasm` module directly during evaluation.

### How `builtins.wasm` works

`builtins.wasm` takes a path to a WebAssembly module and an entry function name (plus an argument value serialized as JSON or passed via standard Wasm conventions depending on the plugin interface), runs the module in an embedded Wasm runtime with **zero host I/O**, and returns the result as a Nix value.

```nix
let
  # Compiled wasm32-unknown-unknown module checked into the repo or fetched purely
  parserWasm = ./wasm/parse-manifest.wasm;

  parseManifest = builtins.wasm parserWasm "parse_manifest";
  parsed = parseManifest {
    raw = builtins.readFile ./Cargo.toml;
  };
in
{
  pname = parsed.package.name;
  version = parsed.package.version;
}
```

Because the Wasm sandbox has no filesystem, network, clock, or random-number access, two evaluations with the same `.wasm` binary and the same input always produce the exact same Nix value. Evaluation remains 100% pure and cacheable.

> [!IMPORTANT]
> `builtins.wasm` is a Determinate Nix extension (enabled via `extra-experimental-features = wasm-builtin` or enabled by default in Determinate Nix distributions). Upstream CppNix and Lix do not implement `builtins.wasm` by default; flakes that call it unconditionally will fail to evaluate on machines running stock upstream Nix.

### When to use `builtins.wasm` vs. generators

- **Use `builtins.wasm`** when you maintain a language-to-Nix translator (e.g., parsing `package-lock.json`, `Cargo.lock`, or Kubernetes manifests into Nix derivations) where IFD is unacceptable and pure-Nix string parsing is too slow.
- **Avoid `builtins.wasm`** for trivial parsing (`builtins.fromJSON` and `builtins.fromTOML` are already built into all Nix implementations) or when your flake must evaluate out of the box on unconfigured upstream Nix installations without a fallback.

## Flake Schemas: extensible, typed flake outputs

Upstream `nix flake show` and `nix flake check` hardcode a fixed set of known output attributes: `packages`, `apps`, `checks`, `devShells`, `nixosConfigurations`, `nixosModules`, `overlays`, and `templates`. Any custom output—such as `homeConfigurations`, `darwinConfigurations`, `deploy`, `ociImages`, or `schemas` itself—causes `nix flake show` to print `unknown` and prevents `nix flake check` from validating its structure.

**Flake Schemas** (via `DeterminateSystems/flake-schemas`) solve this by letting flakes declare a `schemas` output that describes how custom outputs are structured, how `nix flake show` should display them, and how `nix flake check` should validate them.

### Defining and consuming flake schemas

A flake includes `flake-schemas` as an input and exposes `schemas` in `outputs`—or relies on the default schemas for standard outputs like `homeConfigurations` and `darwinConfigurations`:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    home-manager.url = "github:nix-community/home-manager/release-25.11";
    home-manager.inputs.nixpkgs.follows = "nixpkgs";
    flake-schemas.url = "https://flakehub.com/f/DeterminateSystems/flake-schemas/*";
  };

  outputs = { self, nixpkgs, home-manager, flake-schemas, ... }: {
    # Inherit standard schemas and add custom ones
    schemas = flake-schemas.schemas // {
      homeConfigurations = {
        version = 1;
        doc = ''
          Home Manager configurations keyed by user@host.
        '';
        inventory = output:
          nixpkgs.lib.mapAttrs (name: cfg: {
            what = "Home Manager configuration";
            derivation = cfg.activationPackage;
          }) output;
      };
    };

    homeConfigurations."alice@workstation" =
      home-manager.lib.homeManagerConfiguration {
        pkgs = nixpkgs.legacyPackages.x86_64-linux;
        modules = [ ./home/alice.nix ];
      };
  };
}
```

With this `schemas` attribute present, running `nix flake show` on Determinate Nix inspects `homeConfigurations` cleanly instead of reporting `unknown`:

```text
├───homeConfigurations
│   └───alice@workstation: Home Manager configuration
└───schemas
    └───homeConfigurations: flake schema
```

And `nix flake check` validates that every `homeConfigurations.<name>` evaluates and exposes a valid `activationPackage` derivation.

## Portability and adoption strategy

If your team standardizes on Determinate Nix across developer workstations and CI runners (for example, via the Determinate Nix Installer and `DeterminateSystems/nix-installer-action`), you can adopt both Flake Schemas and `builtins.wasm` directly.

If external contributors may run upstream Nix:

1. **Flake Schemas are safe to add unconditionally**: Upstream Nix simply ignores the `schemas` output attribute (it prints `schemas: unknown` in `nix flake show`), so adding `schemas` never breaks builds or evaluations for upstream Nix users.
2. **Guard `builtins.wasm` behind `builtins ? wasm`**: If you use `builtins.wasm` as an optimization, check `if builtins ? wasm then ... else ...` and fall back to a pre-generated JSON file or pure-Nix path for upstream Nix users.

## Common failure modes

- **Unbounded memory or stack in Wasm modules**: Compiling a heavy Rust parser with large heap allocations to `wasm32-unknown-unknown` can hit the evaluator's Wasm memory limits or slow down every `nix eval` invocation. Keep Wasm modules small, compiled with `opt-level = "z"` or `"s"`, and strip debug symbols (`wasm-strip`).
- **Schema `inventory` forcing premature builds**: If a schema's `inventory` function reads a derivation output (`builtins.readFile`) instead of returning `{ derivation = ...; }` lazily, `nix flake show` will trigger builds or fail in pure evaluation mode. Only reference derivation attributes, never their store contents, inside `inventory`.
- **Version mismatch between `flake-schemas` and Nix**: Older versions of upstream Nix do not understand `schemas` during `nix flake check` and may emit warnings if `schemas` contains functions rather than attrsets at top level. Pin `flake-schemas` in `flake.lock` and test `nix flake check` on both your target Determinate Nix version and any fallback Nix version your contributors use.

## Related chapters

- [Flake layout](01-flake-layout.md) for standard flake output conventions.
- [Flake checks](08-flake-checks.md) for how `nix flake check` validates outputs.
- [Flake parts](07-flake-parts.md) for modularizing large flake outputs.
