---
title: Bitbucket Compared
---

# Bitbucket Compared

Evaluating Bitbucket alongside GitHub, GitLab, and lightweight self-hosted forges such as Gitea and Forgejo requires separating surface UI differences from underlying data models, CI execution engines, and operational economics. Each platform optimizes for a different primary workflow: Atlassian toolchain integration, open-source/ecosystem gravity, single-application DevSecOps, or minimal-footprint self-hosting.

## Platform Matrix

| Dimension | Bitbucket Cloud / Data Center | GitHub Cloud / GHES | GitLab SaaS / Self-Managed | Gitea / Forgejo |
| :--- | :--- | :--- | :--- | :--- |
| **Hierarchy** | Workspace → Project → Repo | Organization → Repo | Group → Subgroup → Project | Organization → Repo |
| **CI/CD Engine** | Bitbucket Pipelines (container-per-step) | GitHub Actions (VM or container) | GitLab CI/CD (multi-executor runners) | Forgejo/Gitea Actions (Actions-compatible) |
| **Merge Queue** | Not native (requires third-party/Forge) | Native Merge Queue | Native Merge Trains | Basic / external bots |
| **Extensibility** | Forge (Cloud), Java OSGi plugins (DC) | GitHub Apps, Actions, Webhooks | Webhooks, CI Components, API | Webhooks, Actions, Go source forks |
| **Self-Hosted Model** | Data Center (JVM cluster + shared disk) | GHES (virtual appliance VM) | Omnibus / Helm (many services) | Single static Go binary + DB |
| **Issue Tracker** | Basic built-in; primarily Jira | GitHub Issues & Projects | GitLab Issues & Epics | Built-in lightweight issues |

For deeper architectural analysis of the alternatives, see [GitLab Feature Set](../03-gitlab/03-feature-set.md) and [Gitea and Forgejo Comparison](../04-gitea-and-forgejo/03-comparison.md).

## Repository Hierarchy and Access Model

Bitbucket enforces a three-tier hierarchy: **Workspace → Project → Repository**. Projects act as first-class permission and grouping boundaries with shared default reviewers, branch restrictions, and Project Access Tokens.

- **GitHub** uses a flat two-tier **Organization → Repository** model, compensating for the lack of folders with Custom Repository Properties and Teams.
- **GitLab** supports arbitrarily nested **Groups → Subgroups → Projects**, making it natural for large enterprises mirroring multi-level org charts, though deep nesting complicates runner tag inheritance and permission auditing.
- **Bitbucket's** middle Project layer hits a pragmatic balance for mid-sized enterprises, though it lacks GitLab's recursive subgroup inheritance.

## CI/CD Execution Architecture

CI architecture is where day-to-day developer experience diverges most sharply.

### Bitbucket Pipelines vs. GitHub Actions vs. GitLab CI

**Bitbucket Pipelines** runs every step inside a fresh Docker container on Kubernetes-backed infrastructure (or self-hosted Docker/Linux/macOS/Windows runners):

- **Strength:** Zero runner setup for Cloud users; clean container isolation per step; native `deployment` environments (`test`, `staging`, `production`) with concurrency locks so two pipelines never deploy to production simultaneously.
- **Constraint:** Because steps run inside unprivileged containers, building container images requires a separate `docker` sidecar service (`services: [docker]`) with strict memory limits (default 1 GB for Docker daemon in a 4 GB `1x` step, 3 GB in `2x`, up to `8x` on larger plans). Complex multi-arch builds or heavy integration test suites with Docker Compose hit memory ceilings quickly compared to GitHub Actions' dedicated VM runners (`ubuntu-latest`) or GitLab's Docker-in-Docker / Kaniko / BuildKit runners.
- **Reusability:** Bitbucket Pipelines uses **Pipes** (pre-packaged Docker containers with `pipe: atlassian/...` syntax) and YAML anchors/imports (`export`/`import` shared pipeline definitions introduced for cross-repo reuse). This is simpler than GitHub Actions' composite actions or GitLab CI Components, but less expressive for dynamic matrix generation.

### Merge Queues and High-Velocity Integration

When dozens of engineers merge into a single `main` branch every hour, testing a PR against the target branch *at PR creation time* does not guarantee `main` stays green after two concurrent PRs merge in sequence (semantic merge conflicts).

- **GitHub Merge Queue** and **GitLab Merge Trains** speculatively test PRs stacked on top of queued predecessors and automatically evict failing changes.
- **Bitbucket** lacks a native merge queue in both Cloud and Data Center. High-throughput monorepo teams on Bitbucket must either tolerate occasional broken `main` builds, serialize merges manually, or adopt external merge bots (such as Mergify or custom Forge/webhook orchestrators).

## Code Review Ergonomics

Bitbucket's pull request model includes features that distinguish it in enterprise workflows:

- **Pull Request Tasks:** Reviewers can attach explicit, trackable tasks to comments (or general PR checklists) and block merging until every task is resolved. GitHub relies on "Resolve conversation" without typed task lists; GitLab uses resolvable threads.
- **Iterative Diffs:** Bitbucket Data Center and Cloud track commits pushed since a reviewer's last inspection, allowing reviewers to diff only new changes rather than re-reading an entire PR after a rebase—a workflow closer to [Gerrit](../06-gerrit/01-what-gerrit-is.md) than basic GitHub PRs.
- **Issue Tracking Coupling:** Bitbucket's built-in issue tracker is minimal and disabled by default in enterprise workspaces because Jira is the intended system of record. GitHub Issues and GitLab Issues are full-featured trackers tightly coupled to commits and PRs without a separate commercial product.

## Extensibility and Operational Footprint

Self-hosting economics separate these platforms cleanly:

1. **Bitbucket Data Center** requires running a clustered JVM application with a PostgreSQL/Oracle/SQL Server database, shared POSIX filesystem (NFSv4/EFS/SMB) for bare Git repos, and an external OpenSearch/Elasticsearch cluster. Atlassian has also steadily pushed customers toward Atlassian Cloud, making Data Center licensing expensive for smaller teams.
2. **GitLab Self-Managed** bundles PostgreSQL, Redis, Gitaly, Sidekiq, Puma, and Workhorse—powerful, but operationally heavy (minimum 8–16 GB RAM even for small teams).
3. **Forgejo / Gitea** compiles into a single Go binary with SQLite or PostgreSQL, running comfortably on a 1 GB RAM VPS.

## Failure Modes in Platform Selection

Selecting a platform based on familiarity rather than workload profile produces predictable failures:

- **Monorepo on Bitbucket Cloud:** Without a native merge queue, sparse-checkout CI orchestration, or large VM runners by default, monorepos with >50 daily merges suffer queued pipelines, `docker` sidecar OOMs, and broken `main` branches.
- **Open-Source Community on Bitbucket:** External contributors rarely have Atlassian accounts configured for fork-and-PR workflows, and public discoverability is far lower than GitHub or Codeberg (Forgejo).
- **Over-Engineered Self-Hosting:** Deploying Bitbucket Data Center for a 25-engineer team wastes engineering hours on JVM tuning, NFS latency debugging, and license renewals when Bitbucket Cloud or Forgejo would deliver higher reliability at a fraction of the cost.
