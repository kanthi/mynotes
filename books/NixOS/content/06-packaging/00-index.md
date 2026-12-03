---
title: Packaging craft
---

# Packaging craft

Consuming `nixpkgs` gets a fleet running; authoring and maintaining derivations makes it adaptable. Packaging in NixOS is the discipline of turning arbitrary upstream build systems—Autotools, CMake, Meson, Cargo, Go modules, Python wheels, and prebuilt vendor tarballs—into pure, deterministic store paths that compose cleanly across architectures, binary caches, and security patch cycles.

## How Part 6 is organized

| Chapter | Focus | When to use it |
| :--- | :--- | :--- |
| [stdenv and build phases](01-stdenv-phases.md) | `stdenv.mkDerivation`, `finalAttrs`, phases, hooks, and `strictDeps` | Writing or debugging any C/C++ or custom derivation |
| [Fetchers and fixed-output derivations](02-fetchers-fod.md) | `fetchFromGitHub`, `fetchurl`, SRI hashes, and FOD sandboxing | Pulling upstream source archives or vendored lockfiles |
| [Language ecosystems (Part A)](03-language-ecosystems-a.md) | Rust, Go, and C/C++ build systems | Packaging compiled systems languages |
| [Language ecosystems (Part B)](04-language-ecosystems-b.md) | Python, Node.js, and interpreted runtimes | Packaging application ecosystems and lockfile builders |
| [Patching and overrides](05-patching-overrides.md) | `override`, `overrideAttrs`, `patches`, and `substituteInPlace` | Applying security backports or custom flags without forking |
| [Multiple outputs](06-multiple-outputs.md) | `outputs = [ "out" "dev" "lib" "doc" ]` | Shrinking runtime closures by splitting headers and docs |
| [Debug builds](07-debug-builds.md) | `separateDebugInfo`, `enableDebugging`, and symbols | Preserving DWARF symbols without bloating production images |
| [Nixpkgs layout](08-nixpkgs-layout.md) | `pkgs/by-name`, `all-packages.nix`, and `callPackage` | Navigating and contributing upstream to `nixpkgs` |
| [Binary caches](09-binary-caches.md) | Substituters, signing keys, Attic, and Harmonia | Serving prebuilt closures to fleets and CI runners |
| [Remote builders](10-remote-builders.md) | Offloading builds over SSH and `nix-daemon` | Building `aarch64-linux` or heavy derivations on build farms |
| [Reproducibility](11-reproducibility.md) | `SOURCE_DATE_EPOCH`, non-determinism, and `diffoscope` | Auditing and fixing bit-for-bit build drift |
| [ROS 2 and nix-ros-overlay](12-ros2-nix-ros-overlay.md) | Robotics packaging patterns | Managing complex multi-package C++/Python workspaces |
| [Running a Nixpkgs team](13-running-a-nixpkgs-team.md) | Review workflows, Hydra/OfBorg, and triage | Operating internal or upstream package maintenance teams |
| [Overlays](14-overlays-fix-everything.md) | Composing `nixpkgs.overlays` safely | Injecting custom packages and overrides across a flake |
| [Cross-compilation and multiple platforms](15-cross-compilation-multiple-platforms.md) | `pkgsCross`, `buildPackages`, and host/target offsets | Building binaries for embedded or foreign architectures |
| [Downstream package sets and upstream flow](16-downstream-package-sets-and-upstream-flow.md) | Maintaining private overlays and upstreaming fixes | Avoiding permanent fork drift against `nixpkgs` |
| [Continuous packaging pipelines and AI review](17-continuous-packaging-pipelines-and-ai-review.md) | Automated update bots and CI verification | Keeping package sets current at scale |
| [Security backporting and supply-chain provenance](18-security-backporting-and-supply-chain-provenance.md) | CVE cherry-picking, SLSA, and attestations | Hardening the software supply chain |
| [Debugging complex build systems](19-debugging-complex-build-systems.md) | `--keep-failed`, `nix develop`, and RPATH diagnostics | Resolving stubborn linker, sandbox, and phase failures |

## Choosing the right packaging mechanism

```text
Need to modify an existing nixpkgs package?
  ├── Change build inputs or Nix options? ──▶ pkg.override { ... }
  ├── Change version, src, patches, or flags? ──▶ pkg.overrideAttrs (old: { ... })
  └── Apply across an entire NixOS host/flake? ──▶ nixpkgs.overlays

Need to package new software?
  ├── Standard C/C++ (Make/CMake/Meson)? ──▶ stdenv.mkDerivation (finalAttrs: { ... })
  ├── Rust / Go / Python / Node.js? ──▶ Language builder (buildRustPackage, buildGoModule, ...)
  └── Prebuilt proprietary binary? ──▶ stdenv.mkDerivation + autoPatchelfHook
```

Start with [stdenv and build phases](01-stdenv-phases.md) to understand the underlying bash builder and sandbox model that every higher-level language builder inherits.
