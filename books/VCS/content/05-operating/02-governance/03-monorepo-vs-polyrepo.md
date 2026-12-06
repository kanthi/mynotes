---
title: Monorepo vs Polyrepo (Operator)
---

# Monorepo vs Polyrepo (Operator)

From an engineering team's perspective, monorepo vs. polyrepo is a debate about code sharing and release cadence. From the **VCS operator's** perspective, it is a hard systems-engineering trade-off between **cross-project atomicity** and **scaling, RBAC, and blast-radius isolation**.

## Git Internals Under Monorepo Load

Git was originally designed for the Linux kernel—a large single codebase, but still orders of magnitude smaller in file count, binary assets, and daily commit rate than a multi-thousand-engineer corporate monorepo. Operating a monorepo stresses four subsystems:

1. **Ref contention (`packed-refs` vs. `reftable`)**: When hundreds of developers and CI bots push branches and tags concurrently, traditional loose refs + `packed-refs` suffer lock contention and $O(N)$ rewrites. Modern Git (Git 2.45+ `reftable` backend, or GitLab Gitaly / GitHub Spokes ref-transaction layers) is required to sustain high ref-mutation rates without lock timeouts.
2. **Object database and clone bandwidth**: Every full `git clone` transfers reachable history. Without `commit-graph` files, `bitmap` indexes, and packfile maintenance (`git maintenance`), `git-upload-pack` saturates server CPU and network egress during CI bursts.
3. **Working-tree stat overhead**: `git status` stats every tracked file. Above ~100,000 files, unassisted `lstat()` stalls developer shells unless **FSMonitor** (`core.fsmonitor = true`) and the **untracked cache** (`core.untrackedCache = true`) are enabled.
4. **Partial clone and sparse-checkout**: Operators must standardize clients on blobless clones (`--filter=blob:none`) and cone-mode sparse-checkout so engineers only materialize the directories they own.

## Access Control (RBAC) Boundaries

Git's fetch protocol exposes the **entire commit graph** reachable from any readable ref. You cannot grant a contractor or external partner read access to `services/frontend` inside a monorepo while cryptographically hiding `services/billing` or `infra/terraform` in the same repository.

| Dimension | Monorepo | Polyrepo |
| :--- | :--- | :--- |
| **Read isolation** | Coarse (all-or-nothing per repo); requires splitting sensitive code into a separate repo | Granular (per-service repo RBAC via [RBAC](../01-identity/03-rbac.md)) |
| **Write gating** | `CODEOWNERS` + branch rulesets per directory | Per-repo maintainer teams and rulesets |
| **Atomic cross-service changes** | Single PR, single `git revert` | Coordinated multi-PR choreography + version bumps |
| **CI fan-out** | Requires path filtering or affected-graph tooling (Bazel, Nx, Turborepo) | Natural isolation: 1 repo = 1 pipeline |
| **Merge-queue contention** | High (single `main` ref shared by all teams) | Low (one `main` per service) |
| **Backup & blast radius** | Single large backup; `git gc` or hook misconfiguration impacts everyone | Independent backups; bad hook affects one service |

> [!IMPORTANT]
> If regulatory compliance (PCI-DSS, HIPAA, export controls) requires strict **read separation** between teams, a single monorepo cannot satisfy that requirement. You must either extract the regulated components into dedicated repositories (a "tiered" or hybrid repo topology) or run separate Git servers.

## CI/CD and Merge-Queue Scaling

In a polyrepo, `main` for Service A never blocks `main` for Service B. In a monorepo, every team shares `refs/heads/main`:

- **Affected-target detection**: Running every test suite on every PR collapses CI capacity immediately. Operators must compute the changed file set against the merge base and map files to build targets (via Bazel `query`, Buck2, Turborepo, or custom dependency graphs).
- **Root-file bottlenecks**: Changes to top-level files (`go.work`, `pnpm-lock.yaml`, `Cargo.lock`, `.github/workflows/ci.yml`) affect the entire graph and trigger full-repo rebuilds and `CODEOWNERS` bottlenecks.
- **Merge queues**: A monorepo above ~20–30 merges/day requires a speculative merge queue with path-aware batching so frontend PRs and backend PRs do not needlessly invalidate each other's builds.

## Runnable Example: Partial Clone, Cone Sparse-Checkout, and Affected-Path Detection

Operators onboarding engineers to a large monorepo should provide a standard bootstrap command using blobless partial clone (`--filter=blob:none`), cone-mode sparse-checkout, and FSMonitor:

```bash
# 1. Clone metadata and trees only; fetch blobs on demand
git clone --filter=blob:none --no-checkout https://git.example.com/org/monorepo.git
cd monorepo

# 2. Enable cone-mode sparse-checkout for just the service + shared libs
git sparse-checkout init --cone
git sparse-checkout set services/auth libs/crypto

# 3. Enable built-in FSMonitor and untracked cache for fast git status
git config core.fsmonitor true
git config core.untrackedCache true

# 4. Materialize only the selected directories
git checkout main
```

In CI, avoid `fetch-depth: 0` unless strictly needed. Instead, compute affected top-level services in a PR using `git diff --merge-base`:

```bash
#!/usr/bin/env bash
set -euo pipefail

BASE_REF="${1:-origin/main}"
HEAD_REF="${2:-HEAD}"

# List changed files relative to the common ancestor (three-dot semantics)
CHANGED=$(git diff --name-only --merge-base "$BASE_REF" "$HEAD_REF")

if [ -z "$CHANGED" ]; then
    echo "No changed files."
    exit 0
fi

# Extract unique service directories under services/<name>/
echo "$CHANGED" | awk -F/ '$1 == "services" && NF >= 2 { print $2 }' | sort -u
```

## Common Failure Modes

- **Accidental full-history CI clones**: Defaulting CI jobs to `fetch-depth: 0` on a 10 GB monorepo saturates NAT gateways and Git servers every time a merge queue spins up 10 speculative builds. Use shallow clones (`fetch-depth: 1` or `--filter=blob:none`) and fetch only the target base ref when diffing.
- **Unbounded binary commits**: A single engineer committing a 500 MB dataset or compiled artifact without Git LFS permanently bloats every future clone in a monorepo. Enforce a `pre-receive` blob-size limit (e.g., 5–10 MB) on day one.
- **Polyrepo version-skew drift**: Splitting tightly coupled libraries and services into 40 polyrepos without automated dependency-update bots (Renovate/Dependabot) creates integration hell where no two services share compatible library versions.
