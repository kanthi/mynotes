---
title: GitHub Actions with Nix
---

# GitHub Actions with Nix

GitHub Actions provides ephemeral Linux and macOS runners—including native `aarch64-linux` runners (`ubuntu-24.04-arm`) and KVM-enabled x86_64 runners—that pair cleanly with Nix flakes. Because every hosted runner starts with an empty `/nix/store`, an effective workflow combines fast Nix installation, a binary cache layer, and strict secret isolation for pull requests.

## Core workflow anatomy

A production Nix workflow in `.github/workflows/ci.yml` has four stages:

1. **Checkout**: Fetch the repository (including submodules if your flake references them).
2. **Install Nix**: Provision `nix` with flakes enabled (`DeterminateSystems/nix-installer-action` or `cachix/install-nix-action`).
3. **Wire a binary cache**: Either `DeterminateSystems/magic-nix-cache-action` (zero-config, backed by GitHub Actions Cache) or an external cache such as Attic, Cachix, or S3.
4. **Evaluate, build, and test**: Run `nix flake check` or `nix-fast-build` across target architectures.

```yaml
name: Nix CI

on:
  push:
    branches: [main]
  pull_request:

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

jobs:
  build:
    strategy:
      fail-fast: false
      matrix:
        include:
          - os: ubuntu-24.04
            system: x86_64-linux
          - os: ubuntu-24.04-arm
            system: aarch64-linux
    runs-on: ${{ matrix.os }}
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Install Nix
        uses: DeterminateSystems/nix-installer-action@main

      - name: Enable Magic Nix Cache
        uses: DeterminateSystems/magic-nix-cache-action@main

      - name: Check formatting and flake outputs
        run: |
          nix flake check --print-build-logs
```

> [!NOTE]
> `DeterminateSystems/nix-installer-action` enables `nix-command` and `flakes` by default, configures KVM permissions when `/dev/kvm` is present on the runner, and sets `max-jobs = auto`.

## Choosing a cache action

GitHub Actions workflows typically use one of three caching mechanisms:

| Mechanism | Setup effort | Persistence | Fork PR safety |
| :--- | :--- | :--- | :--- |
| **`magic-nix-cache-action`** | Zero-config | 10 GB per repo (GitHub Actions Cache, 7-day LRU) | Safe (read-only on forks) |
| **`cachix/cachix-action`** | API token in GitHub Secrets | Persistent across branches and developer laptops | Safe if `skipPush: true` or token omitted on PRs |
| **Attic (`attic push`)** | Self-hosted server + JWT secret | Unlimited (S3/local), chunk-deduplicated | Safe if push step gated on `github.event_name == 'push'` |

### Wiring Attic with fork-safe secret gating

GitHub Actions withholds repository secrets from pull requests originating from forks. Always gate cache-push steps on `push` to protected branches (or trusted internal PRs) so fork PRs still build and test cleanly without failing on an empty `ATTIC_TOKEN`:

```yaml
      - name: Install Attic CLI
        if: github.event_name == 'push' && github.ref == 'refs/heads/main'
        run: nix profile install nixpkgs#attic-client

      - name: Build system closure
        run: |
          nix build .#nixosConfigurations.edge-01.config.system.build.toplevel \
            --out-link result-edge-01 --print-build-logs

      - name: Push closure to Attic
        if: github.event_name == 'push' && github.ref == 'refs/heads/main'
        env:
          ATTIC_TOKEN: ${{ secrets.ATTIC_TOKEN }}
        run: |
          attic login prod https://attic.example.internal "$ATTIC_TOKEN"
          attic push prod:main ./result-edge-01
```

## Scaling checks with `nix-fast-build`

`nix flake check` evaluates every check derivation sequentially before building, which becomes a bottleneck on flakes with multiple NixOS hosts and VM tests. `nix-fast-build` uses `nix-eval-jobs` to evaluate outputs in parallel across CPU cores, builds them concurrently, and optionally uploads results to a cache as each derivation finishes:

```yaml
      - name: Run parallel eval and build
        run: |
          nix run github:Mic92/nix-fast-build -- \
            --flake ".#checks.${{ matrix.system }}" \
            --no-nom
```

For repositories that also want to build `nixosConfigurations` toplevels without listing every host manually in `checks`, expose them under `checks.<system>` in `flake.nix` or pass `--flake ".#nixosConfigurations"` with a wrapper script.

## Running `nixosTest` VMs on GitHub runners

Standard `ubuntu-24.04` GitHub-hosted runners expose `/dev/kvm`, allowing QEMU-based `nixosTest` integration tests to run with hardware virtualization instead of slow TCG emulation. Verify KVM availability in CI before launching heavy VM suites:

```yaml
      - name: Verify KVM availability
        run: |
          if [ -e /dev/kvm ]; then
            ls -la /dev/kvm
          else
            echo "KVM unavailable; VM tests will fall back to slow TCG emulation"
          fi
```

If a custom self-hosted runner runs inside a container without `--device /dev/kvm`, `nixosTest` either fails with `Could not access KVM kernel module` or times out under software emulation. Ensure the runner host passes `/dev/kvm` into the job environment with `kvm` group read/write permissions.

## Automated `flake.lock` updates

Keep inputs current by scheduling a weekly workflow that updates `flake.lock` and opens a pull request. Because `nix flake check` runs on the resulting PR, broken upstream bumps are caught before reaching `main`:

```yaml
name: Update flake.lock

on:
  schedule:
    - cron: "0 6 * * 1" # Every Monday at 06:00 UTC
  workflow_dispatch:

permissions:
  contents: write
  pull-requests: write

jobs:
  update:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - uses: DeterminateSystems/nix-installer-action@main
      - uses: DeterminateSystems/update-flake-lock@main
        with:
          pr-title: "chore(flake): update flake.lock"
          pr-labels: |
            dependencies
            nix
```

> [!TIP]
> If your repository enforces branch protection requiring status checks on PRs, `GITHUB_TOKEN` will not trigger downstream workflows on the PR it creates. Use a fine-grained Personal Access Token or a GitHub App token for `update-flake-lock` so `Nix CI` runs automatically on the lockfile PR.

## Common failure modes

| Failure mode | Cause | Resolution |
| :--- | :--- | :--- |
| **No space left on device** | Hosted runners have ~14 GB free root disk before preinstalled SDKs | Run a disk-cleanup step before `nix build` on large closures, or offload heavy builds to a remote builder |
| **Magic Nix Cache thrashing** | Total closure exceeds GitHub's 10 GB cache limit, causing constant evictions | Switch to Attic, Cachix, or S3 for closures > 5 GB |
| **Submodule fetch failures** | Flake references `git+ssh` or private submodules without `submodules: recursive` | Set `submodules: recursive` in `actions/checkout` and use `self` or HTTPS flake inputs |
| **`nix flake check` skips `nixosConfigurations`** | `nix flake check` only builds `checks.*` and `packages.*`, not `nixosConfigurations.*` | Explicitly add each host's `config.system.build.toplevel` to `checks.<system>` |

For teams running on-premises or private cloud infrastructure with GitLab, continue to [GitLab CI Integration](03-gitlab-ci.md).
