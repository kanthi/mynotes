---
title: Patching and overrides
---

# Patching and overrides

Copying an entire nixpkgs derivation into your repository whenever you need a compile flag, a security patch, or a newer version forces you to maintain that copy forever. Nixpkgs provides three composable mechanisms—`.override`, `.overrideAttrs`, and overlays—that let you apply surgical modifications while inheriting all upstream updates.

## Choosing between `.override`, `.overrideAttrs`, and overlays

| Mechanism | What it modifies | Rebuilds dependents? | Typical use case |
| :--- | :--- | :--- | :--- |
| `.override` | Function arguments passed by `callPackage` | Only if applied inside an overlay | Enabling optional features (`withWayland = true`), swapping dependencies (`openssl = pkgs.libressl`) |
| `.overrideAttrs` | Attributes passed to `stdenv.mkDerivation` | Only if applied inside an overlay | Updating `version`/`src`, adding `patches`, changing `cmakeFlags`, `postPatch`, or `NIX_CFLAGS_COMPILE` |
| Overlay (`final: prev: ...`) | The `pkgs` attribute set itself | Yes—every package in `pkgs` sees the new version | System-wide patches, pinning a library version across all consumers |

## Using `.override` for `callPackage` arguments

Every package defined with `{ stdenv, lib, enableFeature ? false, ... }:` and instantiated via `callPackage` exposes `.override`. Calling `.override` re-evaluates the package function with the updated argument set:

```nix
# Enable an optional boolean flag or swap an input dependency
my-ffmpeg = pkgs.ffmpeg.override {
  withUnfree = true;
};

my-curl = pkgs.curl.override {
  http3Support = true;
};
```

`.override` only works for parameters declared in the package's top-level function header (`{ pkgs, lib, foo ? ... }:`). Passing an attribute that is not a parameter of that function throws an evaluation error (`called with unexpected argument`).

## Using `.overrideAttrs` and `finalAttrs`

`.overrideAttrs` modifies the attribute set passed to `stdenv.mkDerivation`. Modern nixpkgs derivations use the fixed-point `finalAttrs` form:

```nix
stdenv.mkDerivation (finalAttrs: {
  pname = "example";
  version = "1.0.0";
  src = fetchFromGitHub {
    owner = "example";
    repo = "example";
    tag = "v${finalAttrs.version}";
    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
  };
})
```

When you override a `finalAttrs`-style derivation, pass a two-argument function `(finalAttrs: previousAttrs: { ... })` (or single-argument `previousAttrs: { ... }` when you do not need `finalAttrs`):

```nix
example-bumped = pkgs.example.overrideAttrs (finalAttrs: previousAttrs: {
  version = "1.1.0";
  src = pkgs.fetchFromGitHub {
    owner = "example";
    repo = "example";
    tag = "v${finalAttrs.version}";
    hash = "sha256-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";
  };
  patches = (previousAttrs.patches or [ ]) ++ [
    ./fix-build.patch
  ];
});
```

Using `finalAttrs.version` inside `src` ensures that if a second `.overrideAttrs` later changes `version` to `"1.2.0"`, the `tag` expression updates automatically instead of staying pinned to `"1.1.0"`.

> [!NOTE]
> Always append to `(previousAttrs.patches or [ ])` rather than overwriting `patches = [ ... ]`, unless you intentionally want to drop upstream nixpkgs patches.

## Source patching patterns

### `patches` and `fetchpatch2`

Apply local `.patch` / `.diff` files or upstream PR/commit patches directly in `patches`:

```nix
  patches = (previousAttrs.patches or [ ]) ++ [
    ./0001-respect-xdg-config.patch
    (pkgs.fetchpatch2 {
      url = "https://github.com/example/example/commit/deadbeef1234.patch";
      hash = "sha256-CCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCC=";
    })
  ];
```

Prefer `fetchpatch2` over `fetchpatch` in new code: `fetchpatch2` normalizes diffs more consistently across upstream `git` formatting changes.

### `postPatch` and `substituteInPlace`

For small, single-line edits (replacing hardcoded `/usr/bin` paths or version strings), `substituteInPlace` in `postPatch` is more resilient across version bumps than a unified diff with line numbers:

```nix
  postPatch = (previousAttrs.postPatch or "") + ''
    substituteInPlace src/main.c \
      --replace-fail "/usr/bin/env python3" "${pkgs.python3}/bin/python3"
  '';
```

Always use `--replace-fail` (or `--replace-warn` when optional) instead of the legacy `--replace`. `--replace-fail` aborts the build immediately if upstream refactored the target string, preventing silent no-op patches.

## Overlays: propagating changes across `pkgs`

An overlay is a function `final: prev: { ... }` where `prev` holds the package set before your overlay and `final` holds the fixed-point package set after all overlays are applied.

```nix
# overlays/default.nix
final: prev: {
  # 1. Modify an existing package using prev to avoid infinite recursion
  ripgrep = prev.ripgrep.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [ ./rg-custom.patch ];
  });

  # 2. Override a callPackage argument while pulling new dependencies from final
  curl = prev.curl.override {
    openssl = final.openssl;
  };

  # 3. Override a language-set package cleanly
  pythonPackagesExtensions = prev.pythonPackagesExtensions ++ [
    (pyFinal: pyPrev: {
      httpx = pyPrev.httpx.overridePythonAttrs (old: {
        doCheck = false;
      });
    })
  ];
}
```

> [!CAUTION]
> Inside an overlay, never define `foo = final.foo.overrideAttrs ...;`. Referencing `final.foo` inside the definition of `foo` creates an infinite recursion loop (`infinite recursion encountered`). Always start from `prev.foo`, and use `final` only for *other* packages you pass into `foo`.

## Language-ecosystem override traps

Language builders wrap `stdenv.mkDerivation` and create inner FODs (`cargoDeps`, `goModules`, `npmDeps`). Overriding `src` and `cargoHash` directly inside `.overrideAttrs` does **not** automatically regenerate `cargoDeps`, because `cargoDeps` was already evaluated when `buildRustPackage` ran!

### Overriding `buildRustPackage` source

Pass a new `cargoDeps` created with `rustPlatform.fetchCargoVendor` inside `.overrideAttrs`:

```nix
my-rust-pkg = pkgs.some-rust-pkg.overrideAttrs (finalAttrs: previousAttrs: {
  version = "2.0.0";
  src = pkgs.fetchFromGitHub {
    owner = "example";
    repo = "some-rust-pkg";
    tag = "v${finalAttrs.version}";
    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
  };
  cargoDeps = pkgs.rustPlatform.fetchCargoVendor {
    inherit (finalAttrs) pname version src;
    hash = "sha256-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";
  };
});
```

### Overriding `buildGoModule` source

For `buildGoModule`, overriding `src` requires updating `goModules` (or passing `vendorHash` via `.override` if the package exposes it, though `goModules` override is universal):

```nix
my-go-pkg = pkgs.some-go-pkg.overrideAttrs (finalAttrs: previousAttrs: {
  version = "2.0.0";
  src = pkgs.fetchFromGitHub {
    owner = "example";
    repo = "some-go-pkg";
    tag = "v${finalAttrs.version}";
    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
  };
  # Rebuild the goModules FOD for the new src
  goModules = (previousAttrs.goModules.overrideAttrs (_: {
    inherit (finalAttrs) src;
    outputHash = "sha256-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";
  }));
});
```

### Overriding Python packages

Use `.overridePythonAttrs` (not `.overrideAttrs`) for Python packages built with `buildPythonPackage` or `buildPythonApplication`, because `overridePythonAttrs` preserves Python-specific hooks and `pythonImportsCheck`.

## Failure modes and diagnostics

- **Infinite recursion in overlays**: Caused by `foo = final.foo.override ...` or overriding a core bootstrap dependency like `stdenv` or `glibc` without care. Switch self-references to `prev.foo`.
- **Overlay triggers massive rebuilds**: Overriding a foundational library (`openssl`, `zlib`, `systemd`) in an overlay invalidates binary cache hits for every package that depends on it. If only one service needs a patched library, override it locally with `.override` rather than globally in an overlay.
- **Stale `cargoDeps` / `npmDeps` after `src` bump**: If you bump `src` in `.overrideAttrs` without updating `cargoDeps` or `npmDeps`, Cargo/npm fails with missing crate/package errors because it is still using the old version's vendored FOD.

## Cross-references

- Deeper overlay composition patterns: [Fixing packages with overlays](14-overlays-fix-everything.md)
- Rust, Go, Python, and Node.js builders: [Language ecosystems (part A)](03-language-ecosystems-a.md), [Language ecosystems (part B)](04-language-ecosystems-b.md)
- Inspecting resulting derivation attributes: [Debugging builds](07-debug-builds.md)

## Choose the narrowest package customization

Nixpkgs lets a consumer override a package's version, build arguments, dependencies, or patches. Keep a one-host change close to that host's configuration; share a package overlay only when multiple outputs need the same modification. Prefer `overrideAttrs` or the package's documented `override` interface over copying an entire derivation, and pin patch inputs so an update is reviewable. A system-wide security patch should be traceable to its upstream issue and removed when the fix reaches the selected nixpkgs revision. This avoids carrying a local fork longer than needed. Reference: [package customization patterns](https://bobvanderlinden.me/customizing-packages-in-nix/).
