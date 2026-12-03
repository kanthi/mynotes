---
title: CI pipelines for flakes
---

# CI pipelines for flakes

A flake repository pins its inputs in `flake.lock` and declares its buildable outputs under `checks`, `packages`, `devShells`, and `nixosConfigurations`. Continuous integration for a Nix flake turns that declarative graph into automated verification: every pull request evaluates the flake, builds changed derivations, runs NixOS integration tests, and populates a shared binary cache so developer workstations and production hosts download prebuilt store paths instead of compiling locally.

## Evaluation vs. Realization in CI

Nix separates **evaluation** (computing the derivation graph in `.drv` files) from **realization** (building those derivations inside sandboxes to produce `/nix/store` outputs). CI pipelines fail or stall when they treat both phases identically:

- **Evaluation** is single-threaded per `nix` process and memory-hungry when a flake defines dozens of `nixosConfigurations`. Evaluating 30 hosts sequentially in one `nix flake check` call can exceed a 7 GB GitHub-hosted runner's RAM.
- **Realization** is embarrassingly parallel across independent derivations and benefits from remote builders, binary caches, and `nix-fast-build` / `nix-eval-jobs`.

```bash
# Evaluate all checks for the current system without building them
nix eval --json .#checks.x86_64-linux --apply builtins.attrNames

# Run full flake checks (evaluates all systems, builds current system)
nix flake check --keep-going --print-build-logs
```

> [!NOTE]
> `nix flake check` evaluates `nixosConfigurations` only if you wire them into `checks.<system>` (for example via `deploy-rs` checks or a custom `checks.x86_64-linux.<host> = self.nixosConfigurations.<host>.config.system.build.toplevel;` mapping). Without that wiring, a broken NixOS module option can merge cleanly.

## GitHub Actions Architecture

Modern Nix flake pipelines in 2025–2026 rely on three core building blocks: a fast Nix installer, a binary cache layer, and parallel evaluation/building.

### Baseline Workflow with Determinate Nix and Magic Nix Cache

The following workflow installs Nix, restores and saves store paths via GitHub Actions cache (`magic-nix-cache-action`), audits `flake.lock` with `flake-checker-action`, and runs `nix flake check`:

```yaml
name: Flake CI

on:
  pull_request:
  push:
    branches: [main]

jobs:
  check:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      id-token: write
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Install Nix
        uses: DeterminateSystems/nix-installer-action@v17

      - name: Setup Magic Nix Cache
        uses: DeterminateSystems/magic-nix-cache-action@v13

      - name: Check flake.lock health
        uses: DeterminateSystems/flake-checker-action@v10

      - name: Run flake checks
        run: nix flake check --all-systems --no-build

      - name: Build x86_64-linux checks and hosts
        run: nix build --no-link --print-build-logs .#checks.x86_64-linux.all
```

`nix flake check --all-systems --no-build` catches evaluation errors on `aarch64-linux` or `aarch64-darwin` even when running on an `x86_64-linux` runner, while the build step realizes only the runner's native architecture.

### Parallelizing Multi-Host Builds with `nix-fast-build`

For repositories with many NixOS hosts or VM tests, `nix-fast-build` wraps `nix-eval-jobs` (multi-process evaluation) and `nix-output-monitor` (`nom`) to evaluate each attribute in a bounded worker pool and stream builds as soon as evaluation finishes:

```bash
# Evaluate and build all x86_64-linux checks with 4 eval workers
nix run nixpkgs#nix-fast-build -- \
  --flake .#checks.x86_64-linux \
  --eval-workers 4 \
  --eval-max-memory-size 2048 \
  --no-nom
```

Setting `--eval-max-memory-size 2048` caps each worker at 2 GiB so a runaway NixOS module evaluation fails fast instead of triggering the Linux OOM killer on the entire runner.

## Binary Cache Publishing and Signing

`magic-nix-cache-action` accelerates CI-to-CI runs within GitHub Actions, but production hosts and developer laptops need a persistent binary cache such as Cachix, Attic, Harmonia, or an S3 bucket.

### Signing and Pushing from Trusted Branches

Generate a signing keypair once on an admin workstation:

```bash
nix key generate-secret --key-name infra-cache-1 > cache-secret.key
nix key convert-secret-to-public < cache-secret.key > cache-public.key
```

Store `cache-secret.key` in CI secrets (`NIX_CACHE_SIGNING_KEY`) and distribute the public key to every host via `nix.settings.trusted-public-keys`. In CI, push only after builds succeed on `main` (never from untrusted fork pull requests):

```yaml
      - name: Push built closures to S3 binary cache
        if: github.ref == 'refs/heads/main' && github.event_name == 'push'
        env:
          AWS_ACCESS_KEY_ID: ${{ secrets.AWS_ACCESS_KEY_ID }}
          AWS_SECRET_ACCESS_KEY: ${{ secrets.AWS_SECRET_ACCESS_KEY }}
          SIGNING_KEY: ${{ secrets.NIX_CACHE_SIGNING_KEY }}
        run: |
          printf '%s\n' "$SIGNING_KEY" > /tmp/cache-secret.key
          chmod 600 /tmp/cache-secret.key
          nix store sign --recursive --key-file /tmp/cache-secret.key ./result
          nix copy --to "s3://my-nix-cache?region=us-east-1" ./result
          rm -f /tmp/cache-secret.key
```

> [!CAUTION]
> Never expose binary cache signing keys or write tokens to `pull_request` jobs from forks, and never use `pull_request_target` to check out and evaluate untrusted PR code. Evaluating a flake can execute arbitrary code via Import From Derivation (IFD) or `--impure` builtins, allowing a malicious PR to exfiltrate workflow secrets.

## Automated `flake.lock` Updates

Keeping `nixpkgs` and input flakes current without breaking production requires separating lockfile updates from deployment:

1. A scheduled workflow runs `nix flake update` (or `nix flake update nixpkgs`) and opens a pull request.
2. The standard `Flake CI` workflow runs against that PR, building all `nixosConfigurations` and VM tests (see [NixOS integration tests](08-nixos-tests.md)) and pushing to the binary cache.
3. Optionally, a post-build step posts a closure diff (using `nvd` or `nix store diff-closures`) as a PR comment so reviewers see exact kernel, systemd, and package version changes before merging.

```yaml
name: Update flake.lock

on:
  schedule:
    - cron: "0 6 * * 1" # Every Monday at 06:00 UTC
  workflow_dispatch:

jobs:
  update:
    runs-on: ubuntu-latest
    permissions:
      contents: write
      pull-requests: write
    steps:
      - uses: actions/checkout@v4
      - uses: DeterminateSystems/nix-installer-action@v17
      - name: Update flake inputs
        run: nix flake update --commit-lock-file
      - name: Create Pull Request
        uses: peter-evans/create-pull-request@v7
        with:
          commit-message: "chore(flake): update flake.lock"
          title: "chore(flake): weekly flake.lock update"
          branch: chore/flake-update
          delete-branch: true
```

## Failure Modes and Debugging

| Failure Mode | Symptom | Root Cause & Fix |
| :--- | :--- | :--- |
| **Eval OOM kill** | Runner exits with code `137` during `nix flake check` | Single `nix` process evaluating too many hosts. Switch to `nix-fast-build` / `nix-eval-jobs` with `--eval-max-memory-size`. |
| **Dirty tree / missing files** | `error: path '/nix/store/...-source/hosts/new.nix' does not exist` | Flakes only copy git-tracked files into the store. Run `git add` on new files before evaluating, even in CI if a prior step generates files. |
| **IFD timeout or stall** | Evaluation hangs fetching/compiling tools mid-eval | Import From Derivation forces builds during evaluation. Eliminate IFD in `checks` or pre-populate the binary cache. |
| **Untrusted substituter warning** | `ignoring untrusted substituter` in logs | Runner's `nix.conf` lacks the user in `trusted-users` or lacks the cache key in `trusted-public-keys`. Configure `extra-conf` in `nix-installer-action`. |
| **Cross-arch build failure** | `a aarch64-linux system is required to build` | `nix flake check` tried to build a non-native `checks.<system>`. Use `--no-build` for `--all-systems` or add `binfmt` / remote `aarch64-linux` builders. |
