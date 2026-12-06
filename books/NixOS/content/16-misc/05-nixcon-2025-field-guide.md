# NixCon 2025 field guide

NixCon 2025 marked a clear inflection point for the Nix ecosystem: the conversation shifted away from experimental language debates toward production reliability, multi-implementation interoperability, hardware-backed trust, and sustainable fleet operations. Teams running Nix in 2025–2026 navigate a richer set of evaluators, cache servers, and deployment tools than ever before, making deliberate tool selection critical.

## Ecosystem Themes and Architectural Shifts

Four engineering themes dominated 2025 production discussions:

1. **Multi-Implementation Nix**: CppNix (upstream Nix 2.24–2.30+), **Lix** (focused on stability, cleaner C++/Rust internals, and strict CLI compatibility), and **Determinate Nix** (focused on enterprise ergonomics, parallel eval, and zero-config binary caches) all share the same core store protocol and derivation format, while diverging on experimental features and release cadence.
2. **Parallel and Bounded Evaluation**: `nix-eval-jobs` became the standard building block for CI pipelines, replacing single-threaded `nix eval` loops that routinely OOMed on large monorepos.
3. **Zero-Trust Provisioning and Boot**: Declarative disk partitioning (`disko`), SSH-based bare-metal installation (`nixos-anywhere`), and UEFI Secure Boot + TPM2 PCR binding (`lanzaboote`) converged into repeatable bare-metal workflows.
4. **Pull-Based Fleet GitOps**: Alongside push tools like `colmena` and `deploy-rs`, pull-based agents such as `comin` gained traction for fleets behind NAT or across unreliable edge links.

## Tooling Landscape and Selection Matrix

Choosing between overlapping tools requires matching each layer to your operational constraints:

| Layer | Battle-Tested Default | 2025–2026 Production Alternative | When to Switch |
| :--- | :--- | :--- | :--- |
| **Evaluator / Daemon** | Upstream CppNix (`pkgs.nixVersions.stable`) | Lix (`pkgs.lix`) or Determinate Nix | Switch to Lix for predictable bugfix stability; Determinate Nix for managed enterprise CI/caches. |
| **CI Evaluation** | `nix flake check` | `nix-eval-jobs` + matrix runners | Switch when `nix flake check` exceeds 4–8 GiB RSS or serializes slow evaluations. |
| **Binary Cache** | `s3://` bucket or `nix-serve-ng` | `harmonia` (LAN/VM) or `attic` (deduped S3) | Use `harmonia` to serve directly from `/nix/store`; use `attic` to deduplicate large closures across branches. |
| **Fleet Deployment** | `nixos-rebuild --target-host` | `colmena`, `deploy-rs`, or `comin` | Use `deploy-rs` for magic-rollback safety; `colmena` for parallel SSH pushes; `comin` for pull GitOps. |
| **Secrets** | `sops-nix` or `agenix` | `sops-nix` + `systemd-creds` (TPM2) | Add `systemd-creds` when hosts have TPM 2.0 and require hardware-bound secret decryption. |
| **Bare-Metal Provisioning** | Manual ISO + `nixos-install` | `nixos-anywhere` + `disko` | Switch as soon as you provision more than two hosts or rebuild machines from scratch. |

> [!TIP]
> Standardize the Nix implementation across developer laptops, CI runners, and production hosts using a pinned `nix.package` in your NixOS configuration and `nix-daemon` version checks in CI. Subtle evaluator differences between CppNix, Lix, and Determinate Nix surface fastest in `builtins` edge cases and experimental flags.

## Baseline Environment Verification

Before adopting newer 2025–2026 workflows, audit what your current host and flake actually run:

```bash
# Inspect Nix implementation, version, and enabled experimental features
nix --version
nix show-config | grep -E '^(experimental-features|substituters|trusted-users|max-jobs)'

# Verify flake inputs and detect duplicate nixpkgs instances in your lockfile
nix flake metadata --json | jq '.locks.nodes | to_entries[] | select(.value.original.repo == "nixpkgs") | {node: .key, rev: .value.locked.rev}'
```

Duplicate `nixpkgs` nodes in `flake.lock` silently double evaluation time and memory usage in CI. Deduplicate them with `inputs.<name>.inputs.nixpkgs.follows = "nixpkgs";` in `flake.nix`.

## Production Readiness Boundaries

Not every feature discussed at NixCon 2025 belongs in critical production pipelines yet:

- **Content-Addressed Derivations (`ca-derivations`)**: Valuable for avoiding cascading rebuilds in research and specialized build farms, but still carries edge cases with third-party binary caches and certain `nixpkgs` bootstrap assumptions. Keep `ca-derivations` isolated to dedicated builders rather than enabling it globally across production fleets.
- **Dynamic Derivations**: Powerful for language ecosystems (Rust/Cargo, Haskell, Python) where build plans are discovered at build time, yet requires modern daemon support on every client and builder in the chain.
- **Pipe Operators (`|>`)**: Convenient syntax in newer Nix evaluators, but breaks backward compatibility with older stable Nix versions if your flake is consumed by external contributors.

## Failure Modes in Mixed-Tool Environments

| Failure Mode | Cause | Mitigation |
| :--- | :--- | :--- |
| **CI passes, developer machine fails** | Developer runs an older CppNix while CI uses Lix or Determinate Nix with newer syntax or flags. | Pin `nix.package` in NixOS configs and declare a `devShell` with the exact `nix` binary used by CI. |
| **Flake evaluation explodes in RAM** | Multiple inputs each pull their own `nixpkgs` revision, multiplying `pkgs` evaluations. | Audit `flake.lock` with `nix flake metadata` and enforce `.follows = "nixpkgs"` across all inputs. |
| **Cache misses despite identical source** | `experimental-features` differs between builder (`ca-derivations` enabled) and client (disabled), producing incompatible store paths. | Keep `experimental-features` identical across all builders, CI runners, and target hosts. |
| **Unattended `nixos-anywhere` bricks boot** | `disko` config targets `/dev/sda` on a host where the kernel enumerated NVMe or USB first. | Always reference disks by `/dev/disk/by-id/...` in `disko.nix`, never `/dev/sdX` or `/dev/nvme0n1`. |
