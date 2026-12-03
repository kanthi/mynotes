---
title: Internals and currency
---

# Internals and currency

Operating NixOS at scale requires understanding what happens beneath `nixos-rebuild` and `nix build`: how the lazy evaluator turns `.nix` expressions into derivations, how the module system merges typed options across dozens of files, how `nix-daemon` enforces store isolation, and how to keep production fleets current across Nix implementations and half-yearly NixOS releases.

## Chapters in this part

| Chapter | Scope |
| :--- | :--- |
| [The evaluator](01-evaluator.md) | Lazy thunks, string contexts, IFD, pure eval, and profiling |
| [Nix implementations and conformance](01b-nix-implementations-conformance.md) | Upstream Nix, Lix, and behavioral compatibility boundaries |
| [Module system in depth](02-module-system-deep.md) | Option types, `mkIf`/`mkMerge` priorities, and assertions |
| [Store and daemon](03-store-daemon.md) | `/nix/store`, `nix-daemon` protocol, sandboxing, and trust |
| [Eval-daemon traffic](03b-eval-daemon-traffic.md) | Reducing RPC round-trips between evaluator and daemon |
| [builtins.readFile evaluation cost](03c-builtins-readfile-eval-cost.md) | Store-copying overhead and `fileset` filtering |
| [Store path computation](03d-store-path-computation.md) | Fixed-output, input-addressed, and content-addressed hashes |
| [Nix performance](04-nix-performance.md) | Memory limits, GC tuning, and build parallelism |
| [Content-addressed derivations](05-ca-derivations.md) | Early cutoff and `ca-derivations` mechanics |
| [NixOS test mastery](06-nixos-test-mastery.md) | Advanced multi-VM test harnesses and debugging |
| [Ecosystem map](07-ecosystem-map.md) | Core Nixpkgs, flake, and deployment tooling landscape |
| [Comparative landscape](08-comparative-landscape.md) | NixOS compared with immutable and container-based OSes |
| [Release notes](09-release-notes.md) | Tracking breaking changes across NixOS release cycles |
| [Upgrade planning](10-upgrade-planning.md) | Staged `stateVersion` and channel migration runbooks |
| [Troubleshooting](11-troubleshooting.md) | Systematic diagnosis of eval, build, and activation failures |
| [Architecture review](12-architecture-review.md) | Auditing flake structure, trust boundaries, and cache design |
| [Metadata normalization](13-metadata-normalization.md) | Reproducible NARs, timestamps, and deterministic outputs |
| [Alternative evaluators: Lix, Tvix, and Snix](14-alternative-evaluators-lix-tvix-snix.md) | Rust and C++ evaluator architectures and trade-offs |

## When to dive into internals

- **Evaluation takes minutes or exhausts RAM**: Start with [The evaluator](01-evaluator.md), [builtins.readFile evaluation cost](03c-builtins-readfile-eval-cost.md), and [Eval-daemon traffic](03b-eval-daemon-traffic.md) to eliminate redundant `nixpkgs` imports, uncached IFD, and unfiltered source trees.
- **Module conflicts or silent overrides**: Use [Module system in depth](02-module-system-deep.md) to replace untyped `attrs` options with strict `lib.types` contracts and priority-aware definitions.
- **Security boundaries and multi-user builds**: Review [Store and daemon](03-store-daemon.md) and [Store path computation](03d-store-path-computation.md) to understand `trusted-users`, sandbox isolation, and input-addressed vs content-addressed hashing.
- **Planning a 6-month release upgrade**: Pair [Release notes](09-release-notes.md) with [Upgrade planning](10-upgrade-planning.md) to stage channel bumps cleanly without breaking stateful services.
