---
title: Fixing Packages with Overlays
---

# Fixing Packages with Overlays

An overlay in Nixpkgs is a two-argument function `final: prev: { ... }` evaluated against a lazy fixed point. Every attribute in the returned set replaces or adds a binding in the package set, while references to `final` resolve against the fully converged fixed point and references to `prev` resolve against the layer immediately below the current overlay. Understanding that single evaluation rule explains both why overlays can patch almost any dependency graph without forking Nixpkgs and why a misplaced `final` reference triggers infinite recursion.

## Fixed-Point Evaluation and `final` vs `prev`

Nixpkgs constructs its package set by folding a list of overlays over a base set with `lib.fix` (or `lib.extends` when layering). During evaluation, `prev` represents the accumulated set *before* the current overlay is applied, whereas `final` represents the *resulting* set *after* all overlays in the chain have been applied.

```nix
# Correct: read the original package from `prev`, supply new dependencies from `final`
final: prev: {
  my-tool = prev.my-tool.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [ ./fix-timeout.patch ];
    buildInputs = (old.buildInputs or [ ]) ++ [ final.zlib ];
  });
}
```

If you replace `prev.my-tool` with `final.my-tool` on the right-hand side, `final.my-tool` evaluates the very attribute you are defining, producing `error: infinite recursion encountered`.

```nix
# Broken: self-referential `final.my-tool` causes infinite recursion
final: prev: {
  my-tool = final.my-tool.overrideAttrs (old: {
    doCheck = false;
  });
}
```

> [!IMPORTANT]
> Use `prev` for the package you are modifying (`prev.pkg.overrideAttrs`) and for any helper functions that construct package sets (`prev.callPackage`, `prev.lib`). Use `final` for dependencies passed *into* a package so downstream overlays can override those dependencies too.

### Subtle Recursion Traps

Even when the top-level attribute uses `prev`, indirect feedback loops through `stdenv`, `lib`, or language package sets can still cause infinite recursion:

1. **Overriding `stdenv` or `bintools` via `final`**: Almost every derivation in Nixpkgs depends on `stdenv`. If an overlay overrides a tool that `stdenv` itself depends on (such as `gnused`, `coreutils`, or `bash`) using `final.callPackage`, `callPackage` pulls `stdenv` from `final`, which pulls `gnused` from `final`. Fix this by using `prev.callPackage` or scoping the override to a specific consumer.
2. **Touching `lib` inside an overlay**: Extending `final.lib` while another overlay inspects `final.lib` during its own top-level attribute computation creates a cycle. Keep pure helper functions outside the Nixpkgs fixed point or extend `lib` in a dedicated early overlay that does not depend on `final` packages.
3. **Splicing and `buildPackages` loops**: In cross-compilation ([Cross-Compilation for Multiple Platforms](15-cross-compilation-multiple-platforms.md)), `final.buildPackages` is itself a fixed point. Overriding a native build tool in `final` without guarding `stdenv.buildPlatform == stdenv.hostPlatform` can recurse through `buildPackages`.

Diagnose recursion failures with `--show-trace` or the interactive Nix debugger:

```bash
nix build .#my-tool --show-trace
nix eval .#legacyPackages.x86_64-linux.my-tool --debugger
```

Inside the debugger, `:bt` prints the evaluation stack and `:env` inspects the active `final` and `prev` bindings at the frame where the cycle closed.

## Choosing the Right Override Mechanism

Nixpkgs provides four distinct override mechanisms. Picking the wrong one either silently drops your change or forces unnecessary rebuilds.

| Mechanism | Target | What It Modifies | Typical Use Case |
| :--- | :--- | :--- | :--- |
| `.override` | `lib.makeOverridable` (`callPackage` result) | Function arguments passed to the package expression | Swapping `openssl`, enabling `withSystemd = true` |
| `.overrideAttrs` | `stdenv.mkDerivation` result | Derivation attributes (`src`, `patches`, `cmakeFlags`, `buildInputs`) | Applying a patch, bumping `version`, disabling a flaky test |
| `.overrideScope` | `lib.makeScope` (`python3Packages`, `haskellPackages`) | Fixed point of a language-specific package set | Fixing a transitive Python or Haskell dependency |
| `appendOverlays` / `extend` | `pkgs` itself | The entire package set | Creating an isolated scope without polluting global `pkgs` |

For detailed single-package patching mechanics, see [Patching and Overrides](05-patching-overrides.md). In overlays, you frequently combine `.override` and `.overrideAttrs` on the same package:

```nix
final: prev: {
  nginx-custom = (prev.nginx.override {
    openssl = final.openssl_3;
    withStream = true;
  }).overrideAttrs (old: {
    configureFlags = (old.configureFlags or [ ]) ++ [
      "--with-http_v3_module"
    ];
  });
}
```

### Overriding Language Package Sets with `overrideScope`

Language ecosystems in Nixpkgs (`python312Packages`, `haskellPackages`, `ocamlPackages`, `luaPackages`) maintain their own internal fixed points created with `lib.makeScope`. Simply writing `final.python312Packages.requests = ...` in a top-level overlay fails because other Python packages resolve `requests` from the *inner* scope, not from top-level `pkgs`.

Use `pythonPackagesExtensions` (the standard Nixpkgs hook for Python) or `overrideScope`:

```nix
final: prev: {
  pythonPackagesExtensions = prev.pythonPackagesExtensions ++ [
    (pyFinal: pyPrev: {
      httpx = pyPrev.httpx.overridePythonAttrs (old: {
        disabledTests = (old.disabledTests or [ ]) ++ [
          "test_connect_timeout_race"
        ];
      });
    })
  ];
}
```

For scopes without a dedicated `*Extensions` list, override the scope directly:

```nix
final: prev: {
  haskellPackages = prev.haskellPackages.override (old: {
    overrides = final.lib.composeExtensions (old.overrides or (_: _: { })) (
      hFinal: hPrev: {
        aeson = final.haskell.lib.compose.dontCheck hPrev.aeson;
      }
    );
  });
}
```

> [!TIP]
> For Rust packages built with `buildRustPackage`, `cargoDeps` is a fixed-output derivation (FOD) bound at `mkDerivation` time. If you apply a patch that modifies `Cargo.lock` or `Cargo.toml`, overriding `patches` alone will fail in `cargoSetupHook`; you must also override `cargoHash` (or `cargoDeps = final.rustPlatform.fetchCargoVendor { ... }`).

## Scoped Overlays vs Global Mass Rebuilds

An overlay is global by default: if you override `zlib`, `openssl`, or `glibc` at the top level of `pkgs`, every package in `pkgs` that takes that library through `callPackage` gets a new `.drv` hash. That invalidates upstream binary caches ([Binary Caches](09-binary-caches.md)) and triggers a multi-hour local rebuild of Chromium, LLVM, and systemd.

When only one or two applications need a patched dependency, scope the override so the rest of the system stays on cached upstream derivations:

```nix
final: prev:
let
  patchedLibxml2 = prev.libxml2.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [ ./cve-libxml2-backport.patch ];
  });
in
{
  # Only `my-service` and its direct closure rebuild;
  # the rest of the host keeps upstream `prev.libxml2`.
  my-service = prev.my-service.override {
    libxml2 = patchedLibxml2;
  };
}
```

If an entire subsystem (such as an internal service stack) needs a shared override without touching system-wide packages, derive a local package set with `pkgs.extend`:

```nix
let
  servicePkgs = pkgs.extend (final: prev: {
    openssl = prev.openssl.overrideAttrs (_: {
      patches = [ ./internal-fips-patch.patch ];
    });
  });
in
{
  services.my-api.package = servicePkgs.my-api;
}
```

> [!WARNING]
> Do not mix derivations from `pkgs` and `servicePkgs` in the same C/C++ link unit if they link different ABI versions of the same shared library (for example, `openssl` or `protobuf`). Keep the boundary at process or container edges.

## Composing Overlays in Flakes and NixOS Modules

In a flake-based repository, expose overlays under `overlays.default` and named `overlays.<feature>` outputs so consumers can compose them selectively:

```nix
{
  description = "Internal package overlays";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs = { self, nixpkgs }:
    let
      supportedSystems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = nixpkgs.lib.genAttrs supportedSystems;
    in
    {
      overlays = {
        fixes = final: prev: {
          jq = prev.jq.overrideAttrs (old: {
            doInstallCheck = false;
          });
        };

        internal-tools = final: prev: {
          ops-cli = final.callPackage ./pkgs/ops-cli { };
        };

        default = nixpkgs.lib.composeManyExtensions [
          self.overlays.fixes
          self.overlays.internal-tools
        ];
      };

      packages = forAllSystems (system:
        let
          pkgs = import nixpkgs {
            inherit system;
            overlays = [ self.overlays.default ];
          };
        in
        {
          inherit (pkgs) jq ops-cli;
        }
      );
    };
}
```

When consuming overlays inside a NixOS host configuration (`nixosSystem`), order matters: each overlay sees the effects of earlier overlays in its `prev` argument.

```nix
{ inputs, ... }:
{
  nixpkgs.overlays = [
    inputs.self.overlays.fixes
    inputs.self.overlays.internal-tools
  ];
}
```

### The `nixpkgs.pkgs` vs `nixpkgs.overlays` Conflict

A common configuration error in NixOS modules is setting both `nixpkgs.pkgs` (passing a pre-instantiated `pkgs` object) and `nixpkgs.overlays` in the same evaluation. NixOS rejects this because `nixpkgs.pkgs` bypasses Nixpkgs instantiation, leaving nowhere to apply `nixpkgs.overlays`:

```text
error: The option `nixpkgs.overlays' is defined, but it is not used when `nixpkgs.pkgs' is set.
```

Pick one pattern per NixOS configuration:

- **Module-driven instantiation (recommended)**: Leave `nixpkgs.pkgs` unset, configure `nixpkgs.hostPlatform` and `nixpkgs.overlays` inside NixOS modules, and let the module system instantiate `pkgs` once.
- **External `pkgs` injection**: Pass `pkgs` explicitly via `nixpkgs.pkgs` (for example, when sharing a single evaluated `pkgs` across multiple hosts in `flake.nix`), and apply all overlays at the `import nixpkgs { inherit overlays; }` call site instead of in NixOS modules.

## Verification and Blast-Radius Guardrails

Before merging an overlay change, verify three things without waiting for a full fleet build:

1. **Evaluation succeeds without recursion**:

```bash
nix eval .#nixosConfigurations.web-01.config.system.build.toplevel.drvPath
```

2. **Closure blast radius matches expectations**: Compare the dry-run build count against upstream `nixpkgs` to confirm you did not accidentally trigger a world rebuild:

```bash
nix build .#nixosConfigurations.web-01.config.system.build.toplevel --dry-run
```

3. **Runtime dependency diff is minimal**: After building, inspect what actually changed in the closure with `nix store diff-closures` (or `nvd diff`):

```bash
nix store diff-closures /run/current-system ./result
```

If a single-line overlay change reports hundreds of `.drv` builds in `--dry-run`, inspect `nix-diff` between the upstream `.drv` and your overlaid `.drv` to pinpoint which input hash diverged.
