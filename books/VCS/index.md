---
title: Introduction
unnumbered: true
---

# VCS

Modern software delivery treats the version control repository as the single source of truth for application code, infrastructure definitions, CI/CD pipelines, and progressive deployment state. Git remains the underlying content-addressable directed acyclic graph (DAG) engine across nearly all production environments, while newer tools such as Jujutsu (`jj`) interoperate with Git repositories to eliminate staging-index friction and working-copy hazards. Above the storage layer sit self-hosted and managed code-hosting platforms, automated verification pipelines, and pull-based GitOps controllers that reconcile cluster state continuously against signed commits.

> [!NOTE]
> Every command, configuration baseline, and architectural pattern in this book targets 2025–2026 production Git (`2.48+`), modern CI/CD runners, and declarative Kubernetes delivery engines (Flux, Argo CD, and Argo Rollouts).

## Architecture of This Book

The nine parts progress from local object storage and daily history manipulation to operating multi-tenant Git servers, securing CI/CD supply chains, and driving progressive delivery in production clusters.

| Part | Scope | Key Starting Points |
| :--- | :--- | :--- |
| **1. Git Foundations** | Content-addressable DAG, three-tree architecture, config layers, history inspection, `.gitignore`, and Git LFS | [Directed Acyclic Graph](content/01-git-foundations/01-mental-model/02-directed-acyclic-graph.md), [Config Layers](content/01-git-foundations/02-install-and-config/02-config-layers.md), [Git LFS](content/01-git-foundations/05-ignore-attributes-lfs/04-git-lfs.md) |
| **2. Everyday Workflows** | Diff algorithms, conflict resolution with `rerere`, `rebase --update-refs`, worktrees, hooks, and stacked changes | [Diff Algorithms](content/02-everyday-workflows/01-commits-and-history/10-diff-algorithms-myers-patience-histogram.md), [Worktrees](content/02-everyday-workflows/09-submodules-and-worktrees/02-worktrees.md), [Stacked Changes](content/02-everyday-workflows/10-branching-workflows/07-stacked-changes.md) |
| **3. Power Skills & Internals** | Packfiles, the `reftable` ref backend, reflog recovery, automated `git bisect`, `git maintenance`, and SSH/GPG signing | [Reftable Ref Backend](content/03-power-skills/01-internals/06-reftable-ref-backend.md), [Git Maintenance](content/03-power-skills/04-performance-and-scale/04-git-maintenance.md), [Signed Commits](content/03-power-skills/05-git-security/01-signed-commits-and-tags.md) |
| **4. Platforms** | Git hosting protocol stack and architecture across GitLab, Forgejo/Gitea, Bitbucket, Gerrit, and SourceHut | [Protocol Stack](content/04-platforms/02-platform-architecture/03-protocol-stack.md), [Forgejo](content/04-platforms/04-gitea-and-forgejo/02-forgejo-fork.md), [Gerrit](content/04-platforms/06-gerrit/02-change-ids-and-reviews.md) |
| **5. Operating & Future** | Identity federation, supply-chain hardening, storage scaling, HA/DR backups, and Jujutsu (`jj`) interoperability | [Supply-Chain Attacks](content/05-operating/05-security/05-supply-chain-attacks.md), [Backup Strategies](content/05-operating/08-ha-and-dr/01-backup-strategies.md), [Jujutsu Primer](content/05-operating/11-migration-and-future/09-jj-primer.md) |
| **6. GitHub Actions** | Event-driven workflow anatomy, runner contexts, matrix caching, OIDC federation, and SHA-pinned dependencies | [Workflow Anatomy](content/06-github-actions/01-fundamentals/02-workflow-anatomy.md), [Security Notes](content/06-github-actions/02-custom-actions-and-releases/04-security-notes.md) |
| **7. GitOps** | Pull-based reconciliation, environment repository topologies, Flux Operator, and multi-cluster fleet patterns | [Push vs Pull](content/07-gitops/01-what-is-gitops/04-push-vs-pull.md), [Flux Operator](content/07-gitops/02-flux-quickstart/03-flux-operator.md) |
| **8. Argo CD** | Control-plane reconciliation loops, sync waves, RBAC policies, Helm integration, and ApplicationSets | [Reconciliation Loop](content/08-argo-cd/01-concepts-and-architecture/03-reconciliation-loop.md), [ApplicationSets](content/08-argo-cd/08-applicationsets-and-patterns/01-applicationsets.md) |
| **9. Argo Rollouts** | Canary traffic splitting, Prometheus-backed `AnalysisTemplate` gates, experiments, and blue-green promotions | [Canary & Blue-Green](content/09-argo-rollouts/01-introducing-rollouts/02-canary-and-blue-green.md), [AnalysisTemplate](content/09-argo-rollouts/06-analysis-and-prometheus/01-analysistemplate.md) |
| **Appendices** | Incident playbooks, local lab setup (`k3s` + controllers), competency checklists, and quick-reference glossary | [Scenario Playbook](content/99-appendices/03-scenario-playbook.md), [Lab Environment](content/99-appendices/04-lab-environment.md), [Glossary](content/99-appendices/05-glossary-and-quick-reference.md) |

## Production Baseline: Modern Git Configuration

Default Git installations preserve legacy behaviors for backward compatibility—including the Myers diff algorithm, disabled conflict-resolution caching, and manual remote tracking setup. Production engineering workstations and CI runners benefit from an explicit baseline configuration that improves merge accuracy, protects against accidental history loss, and prepares repositories for high-throughput maintenance.

```bash
# Inspect your current Git version and active configuration origins
git --version
git config --list --show-origin --show-scope | head -n 20

# Apply a 2025-2026 production workstation baseline
git config --global init.defaultBranch main
git config --global diff.algorithm histogram
git config --global merge.conflictStyle zdiff3
git config --global rerere.enabled true
git config --global fetch.prune true
git config --global push.autoSetupRemote true
git config --global rebase.autoStash true
git config --global rebase.updateRefs true
git config --global branch.sort -committerdate
```

To verify that a local repository is structurally sound and inspect its active reference backend (`files` vs. `reftable`), run:

```bash
git rev-parse --show-toplevel --git-dir --show-ref-format
git fsck --no-dangling
```

> [!TIP]
> Enable `git maintenance start` inside large monorepos to schedule background `commit-graph` updates, incremental repacks, and loose-object cleanup without blocking foreground `git status` or `git commit` calls. See [Git Maintenance](content/03-power-skills/04-performance-and-scale/04-git-maintenance.md) for scheduling details.

## Common Production Failure Modes

Version control and delivery failures rarely stem from a single command; they emerge at the boundaries between local history rewrites, server-side ref storage, CI runners, and cluster controllers.

| Layer | Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| **Local & Team Git** | Clobbered teammate commits after rebase | Blind `git push --force` overwrites remote refs updated since last fetch | Enforce `git push --force-with-lease --force-if-includes` and branch protection |
| **Ref Storage** | Lock contention (`cannot lock ref`) under parallel CI or agent load | Legacy loose-file and `packed-refs` backends serialize updates via filesystem lockfiles | Migrate high-churn repositories to the [Reftable Ref Backend](content/03-power-skills/01-internals/06-reftable-ref-backend.md) |
| **CI/CD Pipelines** | Arbitrary code execution in PR workflows | Unpinned third-party actions referenced by mutable tags (`@v4`) or unsafe `pull_request_target` triggers | Pin actions to full 40-character commit SHAs and scope OIDC tokens; see [Workflow Anatomy](content/06-github-actions/01-fundamentals/02-workflow-anatomy.md) |
| **GitOps Delivery** | Silent configuration drift or stuck rollouts | Out-of-band `kubectl edit` mutations or missing health checks on custom resources | Enable self-healing reconciliation in [Argo CD](content/08-argo-cd/01-concepts-and-architecture/03-reconciliation-loop.md) and automated metric gates in [Argo Rollouts](content/09-argo-rollouts/06-analysis-and-prometheus/01-analysistemplate.md) |

> [!WARNING]
> Never rewrite published shared history (`main` or release tags) to purge an accidentally committed credential. Once a secret reaches a remote, treat it as compromised: revoke and rotate the credential immediately before scrubbing history with `git filter-repo`.

## Navigating by Engineering Role

### Application & Feature Engineers

Start with [Advanced Log Inspection](content/01-git-foundations/04-inspecting-history/01-log-advanced.md), [Rerere](content/02-everyday-workflows/03-branching-and-merging/11-rerere.md), and [Rebase Update-Refs](content/02-everyday-workflows/04-rebasing/10-update-refs-and-keep-base.md) to keep multi-commit feature stacks clean. When debugging regressions across hundreds of commits, automate root-cause isolation with [Automated Bisect](content/03-power-skills/03-bisect/02-automate-with-tests.md), and recover lost work safely using [How Reflog Works](content/03-power-skills/02-reflog/01-how-reflog-works.md).

### Platform & Infrastructure Engineers

Evaluate hosting architectures in [GitLab Architecture](content/04-platforms/03-gitlab/02-architecture.md) and [Forgejo](content/04-platforms/04-gitea-and-forgejo/02-forgejo-fork.md), then harden server operations with [SSH Keys at Scale](content/05-operating/01-identity/04-ssh-keys-at-scale.md), [Clone and Fetch Performance](content/05-operating/07-storage-and-scale/03-clone-and-fetch-performance.md), and [Backup Strategies](content/05-operating/08-ha-and-dr/01-backup-strategies.md). For Kubernetes delivery, build the local `k3s` stack in [Lab Environment](content/99-appendices/04-lab-environment.md) before configuring Flux and Argo CD.

### Security & Release Leads

Establish cryptographic provenance with [Signed Commits and Tags](content/03-power-skills/05-git-security/01-signed-commits-and-tags.md) and [Supply-Chain Attacks](content/05-operating/05-security/05-supply-chain-attacks.md), lock down CI/CD workflows via [Security Notes](content/06-github-actions/02-custom-actions-and-releases/04-security-notes.md), and standardize emergency rollback procedures using [Scenario Playbook](content/99-appendices/03-scenario-playbook.md).
