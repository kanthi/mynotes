---
title: Monorepos vs Polyrepos
---

# Monorepos vs Polyrepos

Repository topology—whether an organization places all services and shared libraries in one repository (**monorepo**) or splits them into separate repositories per component (**polyrepo**)—shapes dependency management, CI pipelines, code ownership, and Git performance. Neither layout is inherently superior; each trades one set of operational costs for another.

## Core Trade-Offs

| Dimension | Monorepo | Polyrepo |
| --- | --- | --- |
| **Cross-service changes** | Single atomic commit & PR across library + callers | Coordinated multi-repo PRs, version bumps, and release order |
| **Dependency versions** | Single version of truth at `HEAD` | Version skew across services; diamond-dependency conflicts |
| **Access control** | Coarse (repo-wide read access; `CODEOWNERS` for review) | Fine-grained per-repo read/write permissions |
| **Blast radius** | Misconfigured root CI or lockfile breaks all teams | Failures isolated to a single service repository |
| **Git & CI scaling** | Requires sparse-checkout, partial clone, and affected-target CI | Standard `git clone` and simple per-repo CI |
| **Independent release** | Requires path-scoped tags (`svc-a/v1.2.0`) and release tooling | Native: one repo, one `v1.2.0` tag, one pipeline |

```text
Monorepo:                         Polyrepo:
org-mono/                         org/api-gateway/   (v2.1.0)
├── libs/auth/                    org/billing-svc/   (v1.4.0 -> pins libs/auth v1.2)
├── services/api-gateway/         org/auth-lib/      (v1.3.0)
└── services/billing/             (coordinated PRs needed for breaking auth-lib change)
```

## Scaling Git for Monorepos

A naive `git clone` of a multi-gigabyte monorepo with years of history downloads every blob and checks out every directory, making `git status` and `git checkout` slow. Modern Git (2.38+ through 2.50+) provides built-in primitives to keep monorepo clients fast:

1. **Blobless Partial Clone (`--filter=blob:none`)**: Downloads commit and tree history immediately, fetching file blobs on demand only for checked-out paths.
2. **Cone-Mode Sparse Checkout (`git sparse-checkout`)**: Materializes only the directories your team works on while keeping the rest of the working tree absent from disk.
3. **Filesystem Monitor (`core.fsmonitor=true`)**: Uses OS filesystem event watchers instead of scanning hundreds of thousands of files on `git status`.
4. **Scalar (`scalar register`)**: Microsoft's Git CLI (bundled with Git since 2.38) that automatically configures partial clone, sparse checkout, `core.fsmonitor`, background maintenance (`git maintenance start`), and commit-graph acceleration.

### Runnable Monorepo Sparse-Checkout Setup

```bash
#!/usr/bin/env bash
set -euo pipefail

# 1. Create a sample multi-service bare origin
rm -rf /tmp/mono-origin /tmp/mono-dev
git init --bare -b main /tmp/mono-origin

git clone /tmp/mono-origin /tmp/mono-seed
cd /tmp/mono-seed
git config user.name "Seed"
git config user.email "seed@example.com"
mkdir -p libs/auth services/billing services/search docs
echo "auth lib" > libs/auth/lib.txt
echo "billing svc" > services/billing/app.txt
echo "search svc" > services/search/app.txt
echo "readme" > docs/README.md
git add .
git commit -m "init: monorepo layout"
git push origin main
rm -rf /tmp/mono-seed

# 2. Developer clones only trees/commits (no blobs) with sparse checkout enabled
git clone --filter=blob:none --sparse /tmp/mono-origin /tmp/mono-dev
cd /tmp/mono-dev

# 3. Materialize only billing and its shared auth dependency
git sparse-checkout set --cone services/billing libs/auth

# Verify services/search and docs are NOT checked out on disk
ls -la
ls -la services/
```

In 2025–2026 production setups, replace manual `git clone` flags with `scalar clone <url>` to apply the full suite of monorepo optimizations in one command.

## Affected-Target CI in Monorepos

Running every test suite in a 50-service monorepo on every PR destroys feedback speed. Monorepo CI pipelines compute the **affected dependency graph** from the Git diff:

```bash
# List files changed relative to main (using three-dot diff against merge-base)
git diff --name-only origin/main...HEAD
```

Build orchestrators (Bazel, Buck2, Nx, Turborepo, Pants) map changed file paths to build/test targets and pull unchanged targets from a remote build cache.

> [!IMPORTANT]
> Never rely solely on naive directory prefixes (`if changes in services/billing/**`) when `libs/auth/**` can break `services/billing`. Always compute transitive reverse dependencies in your build graph, or fall back to running the full suite when shared root configs (`go.work`, `Cargo.toml`, `package.json`, `.github/workflows/`) change.

## Failure Modes

- **Monorepo without affected-target CI or merge queues**: Every team's unrelated broken test blocks everyone else's PRs, creating a single global bottleneck.
- **Polyrepo "distributed monolith"**: Splitting tightly coupled services into 30 polyrepos forces engineers to open 4 synchronized PRs, publish intermediate package versions, and debug version-skew bugs across repositories.
- **Git submodules as a polyrepo workaround**: Pinning polyrepos inside a superproject with [Submodules](../09-submodules-and-worktrees/01-submodules.md) adds detached-HEAD friction without providing atomic cross-repo commits. Use submodules for vendored external dependencies, not as a substitute for a monorepo or package registry.
- **Secret and compliance isolation**: If regulatory rules require strict read-access separation between teams (e.g., payroll vs. public marketing), a monorepo cannot enforce per-directory read ACLs in Git—use a polyrepo for the isolated boundary.

## Related Chapters

- [Submodules](../09-submodules-and-worktrees/01-submodules.md) explains when nested repositories are appropriate vs. package registries or monorepos.
- [Choosing a Strategy](05-choosing-a-strategy.md) helps align repository layout with branching policy.
