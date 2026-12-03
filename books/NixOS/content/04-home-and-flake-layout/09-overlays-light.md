---
title: Overlays (light introduction)
---

# Overlays (light introduction)

An overlay is a function that modifies or extends the Nixpkgs package set before packages are evaluated. In Nixpkgs, packages are not independent islands: `curl` depends on `openssl`, `git` depends on `curl`, and `nixos-rebuild` depends on `git`. An overlay intercepts that dependency graph at a single fixed point so every downstream package automatically receives your modified package—or your newly added custom package—without forking Nixpkgs.

## Anatomy of an overlay

An overlay is a Nix function of two arguments, conventionally named `final` and `prev` (in older codebases, `self` and `super`):

```nix
final: prev: {
  # Add a new package using dependencies from `final`
  my-tool = final.callPackage ./pkgs/my-tool.nix { };

  # Modify an existing package using the original from `prev`
  ripgrep = prev.ripgrep.overrideAttrs (old: {
    doCheck = false;
  });
}
```

The distinction between `final` and `prev` is the core rule of overlays:

- **`prev`** is the Nixpkgs attribute set *before* your overlay is applied. Always pull the original package you are modifying from `prev` (for example, `prev.ripgrep.overrideAttrs`).
- **`final`** is the Nixpkgs attribute set *after* all overlays have been composed into a fixed point. Always pull dependencies for a package from `final` (for example, `final.callPackage` or `final.openssl`), so that if another overlay changes `openssl`, your package picks up that change too.

> [!CAUTION]
> Writing `ripgrep = final.ripgrep.overrideAttrs ...` causes infinite recursion (`infinite recursion encountered`), because evaluating `final.ripgrep` requires evaluating your overlay's `ripgrep` attribute, which references `final.ripgrep` again. Always read the base attribute from `prev`.

## `override` vs. `overrideAttrs`

Overlays commonly use two different override mechanisms depending on whether you are changing Nix function arguments or the underlying derivation attributes:

| Mechanism | What it changes | Example |
| :--- | :--- | :--- |
| `.override { ... }` | Arguments passed to the package's Nix function (`callPackage` inputs, feature flags) | `prev.neovim.override { withPython3 = false; }` |
| `.overrideAttrs (old: { ... })` | Attributes passed to `mkDerivation` (`src`, `version`, `patches`, `buildInputs`, `configureFlags`) | `prev.hello.overrideAttrs (old: { patches = (old.patches or []) ++ [ ./fix.patch ]; })` |

When patching a package or bumping its source tarball, `.overrideAttrs` is the right tool. When toggling a build-time dependency or feature flag exposed at the top of `default.nix`, `.override` is cleaner and avoids duplicating build phases.

```nix
final: prev: {
  # Swap a dependency via .override
  gitMinimal = prev.git.override {
    guiSupport = false;
    perlSupport = false;
  };

  # Apply a local patch via .overrideAttrs
  tmux = prev.tmux.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [ ./patches/tmux-osc52.patch ];
  });
}
```

## Applying overlays in flakes and NixOS

There are two standard places to apply an overlay in a flake-based repository: inside a NixOS/Home Manager configuration via `nixpkgs.overlays`, or by instantiating `pkgs` explicitly in `flake.nix`.

### Inside NixOS (`nixpkgs.overlays`)

```nix
# hosts/workstation/default.nix
{ inputs, ... }:
{
  nixpkgs.overlays = [
    inputs.self.overlays.default
    inputs.rust-overlay.overlays.default
  ];

  environment.systemPackages = [ pkgs.my-tool ];
}
```

### Exporting an overlay from `flake.nix`

If your flake defines custom packages or patches that other flakes or host configs should consume, expose them under `overlays.default`:

```nix
{
  outputs = { self, nixpkgs, ... }: {
    overlays.default = final: prev: {
      my-tool = final.callPackage ./pkgs/my-tool.nix { };
    };

    packages.x86_64-linux.my-tool =
      let
        pkgs = import nixpkgs {
          system = "x86_64-linux";
          overlays = [ self.overlays.default ];
        };
      in
      pkgs.my-tool;
  };
}
```

> [!WARNING]
> Do not set `nixpkgs.overlays` inside a reusable NixOS module that you publish to others unless the module's purpose is explicitly to inject that overlay. Mutating `nixpkgs.overlays` globally in a shared module surprises downstream consumers and can cause unexpected rebuilds.

## When NOT to write an overlay

Overlays are often overused where a simpler mechanism works better:

1. **You only need a newer or custom package on your host**: Reference `inputs.my-flake.packages.${pkgs.stdenv.hostPlatform.system}.my-tool` directly in `environment.systemPackages` or `home.packages`. No overlay is required, and nothing in Nixpkgs is re-evaluated.
2. **You only need a package in a `devShell`**: Pass `inputs.rust-overlay.packages.${system}.default` or call `pkgs.callPackage ./pkgs/my-tool.nix { }` directly inside `mkShell { packages = [ ... ]; }`.
3. **You want to pin a single package to an older/newer Nixpkgs**: Import a second Nixpkgs input (`pkgs-unstable = import nixpkgs-unstable { inherit system; };`) and pull `pkgs-unstable.neovim` directly rather than trying to graft it into your stable `pkgs` via an overlay. Mixing derivations across Nixpkgs versions via overlays often breaks ABI or `lib` assumptions.

Reserve overlays for cases where **downstream packages in Nixpkgs must rebuild against your change** (for example, patching a shared C library, replacing a compiler toolchain, or adding a package that other NixOS modules look up by name on `pkgs`).

## Common failure modes

- **Accidental world rebuilds**: Overriding a foundational package such as `openssl`, `glibc`, `zlib`, or `python3` in `nixpkgs.overlays` invalidates the Nix store hashes of thousands of downstream derivations. Your machine will bypass `cache.nixos.org` and compile Chromium, LLVM, and systemd from source. If you only need a patched `openssl` for one binary, override it locally (`my-app = prev.my-app.override { openssl = patchedOpenssl; };`) instead of replacing `openssl` globally.
- **Infinite recursion from `pkgs.lib` or `final` misuse**: Modifying `lib` inside an overlay or referencing `final.<attr>` inside the definition of `<attr>` triggers `infinite recursion encountered`. Keep `lib` extensions separate or use `prev.lib.extend`, and always anchor overrides on `prev`.
- **Order-dependent overlays**: Two overlays that both modify the same package or depend on each other's additions are sensitive to their order in the `nixpkgs.overlays` list. Keep overlays small, namespace custom packages, and avoid assuming another overlay has already run unless you compose them explicitly with `nixpkgs.lib.composeManyExtensions`.
- **Impure or system-hardcoded overlays**: Hardcoding `"x86_64-linux"` or `pkgs.stdenv.hostPlatform` assumptions inside an overlay breaks cross-compilation and multi-arch flakes. Always use `final.callPackage` and `final.stdenv` rather than importing `nixpkgs` inside the overlay body.

## Related chapters

- [Flake layout](01-flake-layout.md) for where `overlays/` lives in a repository.
- [Flake checks](08-flake-checks.md) for testing overlay-modified packages in CI.
- [Packages and programs](../03-nixos-host/06-packages-and-programs.md) for consuming overlaid packages in NixOS hosts.
