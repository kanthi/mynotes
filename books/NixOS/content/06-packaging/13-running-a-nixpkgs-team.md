---
title: Running a Nixpkgs team
---

# Running a Nixpkgs team

Scaling Nix across an engineering organization requires separating upstream contribution workflows from internal package governance, parallelizing CI evaluation, and standardizing developer tooling so every engineer shares the same `nixpkgs` pin and binary cache.

## Repository topology and ownership

Organizations typically manage packages across three layers:

1. **Upstream `NixOS/nixpkgs`**: Public open-source packages, NixOS modules, and fixes contributed back upstream to eliminate long-term maintenance burden.
2. **Internal overlay / monorepo**: Proprietary services, internal CLI tools, and temporary security backports structured with `pkgs/by-name` or a `packages` flake output.
3. **Fleet / workspace flakes**: Production NixOS configurations and project repositories that consume a single canonical `nixpkgs` revision.

### Pinning and `flake.lock` cadence

Allowing every repository to bump `nixpkgs` independently fragments `/nix/store`, wastes binary cache storage, and forces developers to download multiple versions of `glibc`, `llvm`, and `rustc`.

- Maintain one canonical `nixpkgs` pin (for example, in an internal `infra-inputs` flake or automated weekly `flake.lock` PR) and have downstream flakes follow it (`nixpkgs.follows = "infra/nixpkgs"`).
- Automate weekly `nix flake update` pull requests via GitHub Actions or Renovate, gated by CI builds and NixOS integration tests before merging.
- Assign clear ownership using `CODEOWNERS` and `meta.maintainers` so broken packages route immediately to the owning team rather than blocking platform engineers.

## Upstream contribution and review workflow

When an engineering team depends on upstream `NixOS/nixpkgs`, contributing fixes cleanly avoids carrying brittle overlays indefinitely. See [08-nixpkgs-layout.md](08-nixpkgs-layout.md) for repository structure and [16-downstream-package-sets-and-upstream-flow.md](16-downstream-package-sets-and-upstream-flow.md) for downstream sync strategies.

### Verifying rebuilds with `nixpkgs-review`

Before opening a pull request against `NixOS/nixpkgs`, test both the modified package and its reverse dependencies using `nixpkgs-review`:

```bash
# Review local uncommitted or committed changes against master
nixpkgs-review rev HEAD

# Review an existing GitHub PR locally
nixpkgs-review pr 123456
```

`nixpkgs-review` evaluates which packages depend on your change, builds them in parallel, and generates a markdown summary report ready to paste into the PR.

### Choosing the right target branch

Targeting the wrong branch in `NixOS/nixpkgs` stalls PRs or triggers unnecessary reviews:

- **`master`**: Standard target for new packages, leaf updates, and changes rebuilding fewer than ~500 derivations.
- **`staging` / `staging-next`**: Required for mass-rebuild changes (`stdenv`, `glibc`, `openssl`, core Python/LLVM bumps) so Hydra batches rebuilds before merging to `master`.
- **`nixos-YY.MM` / `staging-YY.MM`**: Release branches for security backports and bug fixes only; never land breaking version bumps on stable release branches.

> [!NOTE]
> Upstream channel promotion (`nixos-unstable`) only advances when Hydra finishes building and passing all channel-blocking `nixos/tests/` VM tests. If an internal team tracks `nixos-unstable`, occasional multi-day channel stalls are normal during `staging-next` merges.

## Internal CI/CD and fast evaluation

Running `nix flake check` sequentially on a single-core CI runner becomes a bottleneck once a repository exceeds a few dozen derivations or NixOS hosts.

### Parallel evaluation with `nix-eval-jobs` and `nix-fast-build`

Split evaluation across all CPU cores using `nix-eval-jobs`, or combine evaluation, remote building, and binary cache upload with `nix-fast-build`:

```bash
# Evaluate all flake checks/packages in parallel, build, and upload to cache
nix-fast-build \
  --flake ".#checks.x86_64-linux" \
  --skip-cached \
  --cachix-cache my-org-cache
```

Key CI practices for teams:

- **Enable `--skip-cached` (or `nix-eval-jobs` cache checking)**: Skip dispatching derivations already present in your [09-binary-caches.md](09-binary-caches.md).
- **Separate `eval` from `build`**: Emit a JSON matrix from `nix-eval-jobs` so CI can fan out heavy builds across multiple workers or [10-remote-builders.md](10-remote-builders.md).
- **Promote via tags/branches**: Push every PR build to a staging cache (`dev`), and copy only verified `main` closures to the production cache (`prod`) so unreviewed PR artifacts never pollute production nodes.

## Onboarding, developer ergonomics, and guardrails

Standardizing the local developer loop prevents "it works in my shell" drift across Linux and macOS teammates:

- **Formatting and linting**: Enforce `nixfmt` (RFC 166 official formatter), `statix` (anti-patterns), and `deadnix` (unused bindings) in pre-commit hooks and CI via `treefmt-nix`.
- **`direnv` + `nix-direnv`**: Commit a minimal `.envrc` containing `use flake` so developers enter the pinned `devShell` automatically on `cd`. `nix-direnv` caches the evaluated shell and registers a GC root, preventing `nix-collect-garbage` from deleting active project toolchains.
- **Avoid `nix-env -i`**: Instruct engineers never to install imperative packages with `nix-env` or `nix profile` for project dependencies; everything belongs in `flake.nix` `devShells` or system modules.

```bash
# Standardize repo formatting and static analysis in CI
nix fmt -- --check .
statix check .
deadnix --fail .
```

## Failure modes at team scale

- **Multiple `nixpkgs` instances in one flake**: Sub-flakes (`flake-utils`, `devshell`, `treefmt-nix`) that do not set `inputs.nixpkgs.follows = "nixpkgs"` each pull their own `nixpkgs` tarball, multiplying evaluation memory and CI time. Audit `flake.lock` regularly to ensure every input follows the canonical `nixpkgs` node.
- **Unbounded evaluation memory on CI**: Calling `import nixpkgs { inherit system; }` inside a loop over 20 hosts instantiates 20 separate Nixpkgs fixed points in RAM. Instantiate `pkgs` once per `system` (using `flake-parts` or a shared helper) and pass it down.
- **Shadowing or mutating global `pkgs` in shared overlays**: An overlay that modifies a core library (like `pkgs.openssl` or `pkgs.python3`) forces every downstream team using that overlay to miss `cache.nixos.org`. Scope custom patches to specific packages via `.override` / `.overrideAttrs` rather than mutating shared base dependencies.
- **Broken Friday `nixpkgs` bumps**: Merging `flake.lock` updates without running `nixosTests` and `devShell` smoke builds leaves the team blocked over the weekend. Require green `nix-fast-build` checks on all `devShells`, `packages`, and `nixosConfigurations` before auto-merging lockfile updates.
