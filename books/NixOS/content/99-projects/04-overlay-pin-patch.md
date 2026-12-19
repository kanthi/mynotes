---
title: 'Project 4: Overlay pin and patch'
---

# Project 4 — Overlay: pin or patch a package

Forking all of `nixpkgs` to change one compiler flag, apply an upstream bugfix patch, or pin a single package version creates unnecessary maintenance overhead and cache misses. Nix **overlays** let you intercept the `nixpkgs` fixed-point attribute set and replace, wrap, or patch individual derivations while inheriting the rest of the package graph unchanged.

![Nix overlay composition chain: nixpkgs base (prev) through overlay 1 and overlay 2 producing final pkgs set](../../images/diagram-nixos-overlay-chain.svg)

---

## How fixed-point overlays evaluate

Every overlay is a function of two arguments: `final: prev: { ... }`.

- `prev` is the package set **before** this overlay runs. Use `prev` when referencing the original package you are overriding (for example `prev.ripgrep.overrideAttrs ...`) so you do not refer to your own new definition.
- `final` is the **fully composed** package set after all overlays have been applied. Use `final` for build dependencies (such as `final.openssl` or `final.callPackage`) so that any other overlay's changes propagate into your package.

> [!CAUTION]
> Referencing `final.foo` inside the definition of `foo` (`foo = final.foo.overrideAttrs ...`) causes **infinite recursion** during Nix evaluation. Always derive `foo` from `prev.foo`.

---

## Pattern 1: Patching an upstream package with `overrideAttrs`

`overrideAttrs` modifies the attribute set passed to `stdenv.mkDerivation` (or language helpers like `buildGoModule`). It accepts a function `old: { ... }` so you can append to `patches` or `postPatch` without clobbering existing patches.

### Applying a local `.patch` or upstream commit

Create a `patches/` directory alongside your flake and apply a unified diff to `hello` (or any target package):

```nix
# overlays/patch-hello.nix
final: prev: {
  hello = prev.hello.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [
      ../patches/0001-custom-greeting.patch
    ];

    # Surgical inline fix when maintaining a patch file is overkill
    postPatch = (old.postPatch or "") + ''
      substituteInPlace src/hello.c \
        --replace-fail "Hello, world!" "Hello from patched NixOS!"
    '';
  });
}
```

> [!TIP]
> Prefer `--replace-fail` over `--replace` in `substituteInPlace`. With `--replace-fail`, an upstream refactor that renames the target string immediately fails the build instead of silently producing an unpatched binary.

### Updating a package version and `vendorHash`

When bumping a package to a newer upstream tag before it lands in `nixos-26.05`, override `version`, `src`, and—for Go/Rust packages—`vendorHash` or `cargoHash`:

```nix
# overlays/bump-tool.nix
final: prev: {
  jq = prev.jq.overrideAttrs (old: rec {
    version = "1.7.1";
    src = final.fetchFromGitHub {
      owner = "jqlang";
      repo = "jq";
      rev = "jq-${version}";
      hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
    };
  });
}
```

---

## Pattern 2: Changing build inputs or feature flags with `.override`

While `overrideAttrs` edits the underlying derivation attributes, `.override` alters the **function arguments** passed to `callPackage` when the package was instantiated (for example `enableX11`, `withPerl`, or `python3`).

```nix
# overlays/feature-flags.nix
final: prev: {
  # Build a headless variant of vim without GUI/X11 dependencies
  vim-headless = prev.vim-configurable.override {
    guiSupport = "no";
    x11Support = false;
  };

  # Override a dependency inside a callPackage recipe
  my-python-tool = prev.my-python-tool.override {
    python3 = final.python312;
  };
}
```

Using a distinct attribute name (`vim-headless` instead of overwriting `vim`) avoids triggering mass rebuilds of unrelated packages that depend on `final.vim`.

---

## Pattern 3: Pinning one package from a second `nixpkgs` input

Sometimes you need an exact version of a single package (for example `terraform`, `postgresql_16`, or a regression-free `kernel`) from an older or unstable `nixpkgs` revision without pinning your entire system to that revision.

```nix
# flake.nix
{
  description = "Overlay demonstrating patching and selective pinning";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    nixpkgs-unstable.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs = { self, nixpkgs, nixpkgs-unstable }:
    let
      system = "x86_64-linux";

      pinFromUnstable = final: prev:
        let
          unstablePkgs = import nixpkgs-unstable {
            inherit (prev.stdenv.hostPlatform) system;
            inherit (prev) config;
          };
        in
        {
          # Pin only this leaf package from unstable
          nil = unstablePkgs.nil;
        };

      patchOverlay = final: prev: {
        hello-custom = prev.hello.overrideAttrs (old: {
          postPatch = (old.postPatch or "") + ''
            substituteInPlace src/hello.c \
              --replace-fail "Hello, world!" "Hello from overlay!"
          '';
        });
      };

      pkgs = import nixpkgs {
        inherit system;
        overlays = [
          self.overlays.default
        ];
      };
    in
    {
      overlays.default = nixpkgs.lib.composeManyExtensions [
        pinFromUnstable
        patchOverlay
      ];

      packages.${system} = {
        inherit (pkgs) nil hello-custom;
      };

      # Wire the same overlay into a NixOS host
      nixosConfigurations.lab-node = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [
          {
            nixpkgs.overlays = [ self.overlays.default ];
            environment.systemPackages = [ pkgs.hello-custom pkgs.nil ];
          }
        ];
      };
    };
}
```

> [!IMPORTANT]
> Importing a second `nixpkgs` input creates a second closure of `glibc` and core libraries for that pinned package. Keep pinned packages to **leaf binaries** (CLI tools, editors, language servers) rather than shared libraries or systemd services that must ABI-match the host.

---

## Failure modes and diagnostics

1. **Infinite recursion in overlay evaluation**
   - *Symptom*: `error: infinite recursion encountered` during `nix build` or `nixos-rebuild`.
   - *Cause*: Writing `foo = final.foo.overrideAttrs ...` or accessing `final.config` inside `overlays`.
   - *Fix*: Always use `prev.<pkg>` on the right-hand side when modifying `<pkg>`.
2. **Accidental mass rebuild from overwriting a core library**
   - *Symptom*: `nixos-rebuild` starts compiling `gcc`, `python3`, `systemd`, or `firefox` locally instead of fetching from `cache.nixos.org`.
   - *Cause*: Overwriting a foundational package (`openssl`, `curl`, `zlib`, `glib`) in an overlay invalidates the hash of every downstream derivation.
   - *Fix*: Name your modified package uniquely (`curl-custom`) and pass it only to the specific consumer via `.override`, or restrict overrides to leaf packages.
3. **Patch hunk failure on upstream update**
   - *Symptom*: `1 out of 1 hunk FAILED -- saving rejects to file ...` in `patchPhase`.
   - *Fix*: Check whether upstream already merged the fix, or regenerate the patch against the new `src` inside `nix develop .#pkg` (`unpackPhase && patchPhase`).
4. **Overlay not applied in `nixosSystem`**
   - *Symptom*: `pkgs.hello-custom` exists in `nix build .#hello-custom` but is missing inside a NixOS module.
   - *Fix*: Ensure `nixpkgs.overlays = [ self.overlays.default ];` is set inside the NixOS module list, not only in the flake's top-level `pkgs` binding.

---

## Verification

Inspect the evaluated derivation attributes and verify both the patched binary and the dependency closure:

```bash
# Verify the overlay attribute evaluates cleanly
nix eval .#packages.x86_64-linux.hello-custom.name

# Build and run the patched package
nix build .#hello-custom
./result/bin/hello
# Expected: Hello from overlay!

# Confirm the pinned package comes from the unstable store path, not the base nixpkgs
nix path-info -r .#nil | head -n 5

# Check why a package depends on another in your closure
nix why-depends .#hello-custom /nix/store/*glibc*
```
