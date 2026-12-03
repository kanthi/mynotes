---
title: What Beyond GitHub Means
---

# What Beyond GitHub Means

Moving "beyond GitHub" does not mean abandoning Git, nor does it imply that every organization should immediately decommission its SaaS accounts. It means rejecting the assumption that Git and a single proprietary SaaS platform are synonymous, and deliberately choosing an architecture where the **VCS substrate**, **collaboration workflow**, and **execution plane** match your operational, legal, and engineering constraints.

## Separating Git from the Hosting Model

Git is a distributed protocol and local storage engine. Every clone contains the full commit graph, making the underlying version control layer inherently portable. What varies across platforms is the surrounding hosting model:

- **Multi-tenant SaaS** (GitHub.com, GitLab.com, Bitbucket Cloud, SourceHut): Zero server maintenance, global CDN/edge acceleration, and network effects for open-source discovery—at the cost of vendor lock-in and shared compliance boundaries.
- **Dedicated / Single-Tenant Self-Hosted** (GitLab Self-Managed, Forgejo, Gitea, Bitbucket Data Center, Gerrit): Full control over data residency, hardware sizing, network isolation, and backup RPO/RTO—at the cost of ongoing operational ownership.
- **Decentralized and Federated** (ForgeFed/ActivityPub for forges, Radicle): Emerging peer-to-peer or federated topologies designed to eliminate central gatekeepers while preserving cross-instance collaboration.

## The Spectrum of Modern Code Forges

Different engineering cultures require fundamentally different review and automation models. Evaluating alternatives starts with recognizing that "GitHub clones" are only one point in the design space:

| Platform | Primary Review Model | Operational Footprint | Best-Fit Scenario |
| :--- | :--- | :--- | :--- |
| **GitLab** | Merge Requests (branch-based) | Heavy (Rails, Gitaly, Postgres, Redis, Sidekiq) | Organizations wanting an integrated DevSecOps suite (CI, registries, security scanning) in one product |
| **Forgejo / Gitea** | Pull Requests (branch-based) | Lightweight (single Go binary + DB) | Homelabs, SMBs, and sovereign teams needing low-overhead self-hosting |
| **Bitbucket** | Pull Requests (branch-based) | Medium–Heavy (JVM/Data Center) | Enterprises deeply standardized on Jira, Confluence, and Atlassian Identity |
| **Gerrit** | Change-Id Patch Sets (commit-based) | Medium (JVM + Git) | Large monorepos, Android/Chromium-style linear histories, strict pre-merge gating |
| **SourceHut** | Mailing-list Patches (`git send-email`) | Lightweight (modular microservices) | Minimalist, scriptable, email-native workflows with zero-JS web UIs |

## Architectural Trade-Offs When Leaving a Monoculture

Adopting an alternative platform forces explicit engineering trade-offs that a monoculture hides:

1. **Operational toil vs. sovereignty**: Running a single Forgejo binary on a Linux VM takes minutes, but operating a high-availability GitLab cluster with Gitaly Cluster, PostgreSQL replication, and autoscaling runners requires dedicated platform engineering capacity.
2. **Contributor friction vs. review rigor**: Open-source contributors know GitHub's fork-and-PR flow by heart. Switching an external community to Gerrit `Change-Id` hooks or `git send-email` raises the bar for drive-by contributions while dramatically improving review throughput for dedicated maintainers.
3. **Bundled convenience vs. best-of-breed modularity**: Monolithic platforms bundle CI, container registries, and issue trackers together. Modular setups pair a minimal Git server with external tools (such as Buildkite, Woodpecker CI, or Jira), increasing integration work while preventing single-vendor lock-in.

## Multi-Remote Mirroring as a Practical First Step

Going beyond a single platform rarely requires an abrupt big-bang migration. A practical transitional pattern is **push mirroring**: keeping a self-hosted forge (or secondary SaaS) continuously synchronized with every developer push.

You can configure a local Git repository to push simultaneously to both a primary origin and a sovereign mirror:

```bash
# Configure 'origin' to push to both primary and mirror remotes
git remote set-url --add --push origin git@forge.internal:platform/core-service.git
git remote set-url --add --push origin git@github.com:acme-corp/core-service.git

# Verify the configured push URLs
git remote -v
```

> [!WARNING]
> Multi-URL client pushes are non-atomic. If the first push succeeds and the second fails due to a network blip or non-fast-forward conflict, the two remotes diverge into split-brain state. In production, prefer server-side push/pull mirroring or an automated CI sync job over manual client multi-push.

A safer server-side or CI-driven mirror enforces a single source of truth using `--mirror` with explicit ref pruning:

```bash
#!/usr/bin/env bash
set -euo pipefail

SOURCE_URL="https://forge.internal/platform/core-service.git"
MIRROR_URL="git@backup-forge.example.com:acme-corp/core-service.git"
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

git clone --mirror "$SOURCE_URL" "$WORKDIR/repo.git"
git -C "$WORKDIR/repo.git" push --mirror "$MIRROR_URL"
```

## Failure Modes in Multi-Platform Transitions

- **Split-brain issue trackers**: Running issues on one platform and pull requests on another creates broken cross-references (`Fixes #123`) unless integration webhooks are explicitly maintained.
- **Divergent CI expectations**: Treating a secondary forge as a cold backup without running CI there means an emergency failover reveals missing runner images, expired secrets, and unmaintained build scripts.
- **Authentication mismatch**: Developers accustomed to SSH keys on one host and fine-grained HTTPS tokens on another frequently misconfigure credential helpers, leading to accidental commits under personal emails or leaked tokens.
