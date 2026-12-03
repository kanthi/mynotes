---
title: "Alternative Nix implementations: Lix, Tvix/Snix, and Determinate Nix"
---

# Alternative Nix implementations: Lix, Tvix/Snix, and Determinate Nix

For two decades, CppNix was both the specification and the sole implementation of the Nix language, store protocol, and build daemon. By 2025–2026, production teams choose among four distinct implementations—**CppNix**, **Lix**, **Determinate Nix**, and **Tvix / Snix**—each making different trade-offs across evaluation speed, daemon compatibility, governance, and architectural modularity.

![Architecture and store protocol boundaries across CppNix, Lix, Determinate Nix, and Tvix/Snix](../../images/diagram-nix-alternative-implementations.svg)

## Architectural boundaries across implementations

Every Nix implementation spans four layers:

1. **Language evaluator**: Parses `.nix` files, evaluates lazy thunks, and resolves `builtins` and flakes into `.drv` files.
2. **Build engine**: Executes `.drv` build plans inside Linux namespaces/sandboxes or delegates to remote builders.
3. **Store and daemon protocol**: Manages `/nix/store`, the SQLite path database, binary cache substitution, and the `nix-daemon` IPC wire protocol.
4. **CLI and UX**: User-facing commands (`nix build`, `nix develop`, `nix-shell`) and configuration (`nix.conf`).

Because NixOS modules evaluate against `nixpkgs` using the Nix language and activate closures via `/nix/store`, alternative implementations can replace one or all four layers—provided they preserve language semantics and store compatibility.

## Upstream CppNix

Upstream CppNix (`NixOS/nix`, 2.24–2.3x series) remains the reference implementation shipped by default in `nixpkgs`. Recent releases completed the Meson build-system migration, stabilized modular internal libraries (`libexpr`, `libstore`, `libfetchers`), and continued iterating on experimental features such as `ca-derivations`, `dynamic-derivations`, and `pipe-operators`.

- **Strengths**: 100% reference semantics for `nixpkgs` and NixOS; widest ecosystem testing; upstream home for new NixOS module/store features.
- **Trade-offs**: Single-threaded evaluation per expression; legacy CLI and experimental `nix` CLI UX quirks; rapid experimental churn across minor releases.

## Lix

**Lix** is a community-maintained C++20 fork of CppNix 2.18 focused on correctness, memory safety, cleaner diagnostics, and backwards compatibility rather than speculative experimental features.

- **Key improvements**: Rewritten async/coroutine internals, clearer evaluation stack traces, removal of broken or half-finished experimental flags, and strict adherence to existing `nixpkgs` evaluation semantics.
- **NixOS integration**: Lix is packaged directly in `nixpkgs` and can replace CppNix on any NixOS host with a single option:

```nix
{ pkgs, ... }:
{
  nix.package = pkgs.lix;
}
```

> [!NOTE]
> Lix speaks the standard CppNix `nix-daemon` wire protocol and uses the same `/nix/store` SQLite schema, so switching between `pkgs.nix` and `pkgs.lix` on an existing host requires no store migration.

## Determinate Nix

**Determinate Nix** is Determinate Systems' downstream distribution of CppNix tailored for enterprise CI, developer workstations, and fleet deployments.

- **Key features**:
  - **Parallel evaluation (`eval-cores`)**: Evaluates independent flake outputs and attributes across multiple CPU cores.
  - **Lazy trees (`lazy-trees`)**: Evaluates local Git flakes without copying the entire repository into `/nix/store` on every invocation.
  - **Native FlakeHub and OIDC integration**: Built-in authentication for private binary caches and enterprise policy enforcement without external credential wrappers.
- **Trade-offs**: Ships proprietary/value-add extensions (`determinate-nixd`) alongside open-source CppNix patches; `flakehub` and `lazy-trees` semantics can diverge from upstream CppNix if relied upon in shared `flake.nix` files.

## Tvix and Snix (Rust implementations)

**Tvix** began as a clean-room Rust reimplementation designed to decouple Nix's monolithic C++ codebase into independent, protocol-driven components: `tvix-eval` (a bytecode VM for the Nix language), `tvix-build` (OCI/sandboxed builder abstraction), and `tvix-castore` (a chunked, content-addressed gRPC store using BLAKE3 and directory trees rather than flat NARs).

In 2025, **Snix** forked from Tvix to accelerate a modular, embeddable Rust implementation with a narrower focus on library ergonomics and Nix language/store tooling.

- **Strengths**: Memory-safe Rust codebase, embeddable evaluator (`tvix-eval` / `snix-eval`), content-addressed chunked storage eliminating redundant NAR downloads, and cloud-native gRPC store interfaces.
- **Current limitations (2025–2026)**: Neither Tvix nor Snix is a drop-in replacement for full NixOS host activation (`nixos-rebuild switch`) in production yet. Gaps remain in edge-case `builtins` parity, Import From Derivation (IFD) ergonomics, and full CppNix `nix-daemon` socket compatibility.

## Comparison and selection matrix

| Implementation | Language | Store / Protocol | Parallel Eval | Production NixOS Readiness | Primary Use Case |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **CppNix** | C++ | `/nix/store` + SQLite + `nix-daemon` | Single-threaded | Reference default | Standard NixOS fleets and `nixpkgs` dev |
| **Lix** | C++20 | `/nix/store` + SQLite + `nix-daemon` | Single-threaded | Production-ready | Teams wanting stability and cleaner diagnostics |
| **Determinate Nix** | C++ / Rust daemon | `/nix/store` + `determinate-nixd` | Multi-core (`eval-cores`) | Production-ready | Enterprise CI, fast local flake eval, OIDC caches |
| **Tvix / Snix** | Rust | `castore` (gRPC / BLAKE3 chunks) | VM-based | Experimental / R&D | Custom build backends, embedded Nix eval, research |

## Migration and compatibility hazards

- **Daemon vs. CLI skew**: When running `nix` from a user profile that differs from the system `nix-daemon`, ensure both speak compatible daemon protocol versions. Mismatched `nix.conf` settings (such as `experimental-features` or `lazy-trees`) passed to an older daemon will fail with `unknown setting`.
- **Evaluator divergence**: Always validate `flake.lock` and `nixosConfigurations` in CI with the same implementation you run on production builders. Even minor `builtins` edge cases (such as `builtins.toJSON` key ordering or `builtins.readDir` error behavior) must match your target evaluator; see [Nix implementations conformance](01b-nix-implementations-conformance.md) for conformance test suites.
