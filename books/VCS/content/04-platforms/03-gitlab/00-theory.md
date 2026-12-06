---
title: Theory
---

# Theory: GitLab Sells a Full SDLC on a (Mostly) Monolith

GitLab's defining architectural and product bet is **consolidation**: replacing a fragmented toolchain of separate issue trackers, Git servers, CI orchestrators, artifact registries, security scanners, and deployment controllers with a single application backed by one data model and one permission graph. Beneath that unified interface sits a deliberate architectural hybrid—a Ruby on Rails modular monolith paired with specialized Go and Rust services for high-concurrency I/O and Git storage.

## The Single-Application Thesis

Most software organizations assemble their software delivery lifecycle (SDLC) from best-of-breed point tools: Jira for planning, GitHub or Bitbucket for code, Jenkins or Buildkite for CI, Artifactory for packages, SonarQube or Snyk for security, and Argo CD for deployments. Each boundary between tools introduces operational and cognitive overhead:

- **Identity and RBAC drift:** A user removed from the identity provider or moved to a new team must have permissions reconciled across five or six separate systems.
- **Webhook glue:** Passing state from code push to CI build to security scan to deployment requires brittle webhook pipelines, API tokens, and custom scripts that silently break when APIs evolve.
- **Fragmented auditability:** Tracing a production binary back to the approved merge request, the exact test run, the vulnerability scan, and the approver requires correlating logs across multiple vendors.

GitLab collapses those boundaries into a single database and authorization layer. A project's membership, branch protection rules, CI/CD variables, container registry permissions, vulnerability reports, and deployment approvals all evaluate against the same `User`, `Group`, and `Project` models.

## Why a Modular Monolith Survived

A pure Ruby on Rails monolith cannot handle raw Git over SSH/HTTPS, terabyte-scale packfile streaming, or tens of thousands of concurrent WebSocket and artifact uploads without saturating Ruby's Global VM Lock (GVL) and memory budget. Conversely, splitting every SDLC feature into independent microservices would destroy the transactional consistency and unified deployment model that makes GitLab installable as a single package.

GitLab resolved this tension by keeping **business logic and state coordination** in the Rails monolith while offloading **I/O-bound and compute-bound data paths** to compiled sidecars:

| Layer | Technology | Responsibility |
| :--- | :--- | :--- |
| Reverse Proxy / Edge | NGINX / Envoy | TLS termination, static routing |
| Smart HTTP Proxy | `gitlab-workhorse` (Go) | Long-lived Git HTTP, LFS/artifact uploads, WebSockets |
| Application Core | GitLab Rails / Puma (Ruby) | Auth, RBAC, MRs, Issues, CI scheduling, Security UI |
| Background Workers | Sidekiq (Ruby + Redis) | Webhooks, pipeline state transitions, emails, imports |
| Git Storage RPC | Gitaly (Go) | Bare repo ownership, `git` execution, Praefect replication |
| CI Execution | GitLab Runner (Go) | Pull-based job polling, container/VM execution |
| Kubernetes GitOps | KAS (Go) | Bidirectional gRPC tunnel to cluster `agentk` pods |

> [!NOTE]
> Even within the Rails monolith, GitLab enforces internal boundaries through PostgreSQL database decomposition (separating `main` application tables from high-churn `ci` tables) and domain-scoped Sidekiq queues.

## Control Plane vs. Data Plane Separation

Treating GitLab as a monolith without distinguishing its control plane from its data plane leads to poor scaling decisions.

- **Control plane (Rails + PostgreSQL + Redis):** Handles metadata, permissions, merge request state machines, pipeline DAG resolution, and API requests. It scales horizontally by adding stateless Puma and Sidekiq pods, bounded primarily by PostgreSQL write throughput and Redis latency.
- **Data and execution plane (Gitaly + Object Storage + Runners):** Handles raw Git objects, large binary artifacts, container layers, and untrusted CI workloads. Gitaly scales by sharding repositories across NVMe-backed storage nodes; Object Storage offloads blobs to S3-compatible services; Runners scale independently on ephemeral compute fleets.

This separation explains why a 50-user instance runs comfortably on a single Omnibus VM (co-locating control and data planes), while a 25,000-user deployment distributes the exact same components across dozens of specialized nodes without changing the application semantics.

## Coupling Trade-offs: Cohesion vs. Blast Radius

The single-application architecture carries real engineering trade-offs that every platform team must weigh:

- **Shared upgrade cadence:** You cannot upgrade the CI orchestrator without upgrading the issue tracker, Git server, and security scanner simultaneously. Every release is a coordinated platform upgrade.
- **Database schema coupling:** High-volume tables such as `ci_builds` and `ci_job_artifacts` share the PostgreSQL lifecycle. Heavy schema migrations or autovacuum stalls in CI tables historically threatened core Git and Merge Request availability—the primary driver behind decomposing `main` and `ci` into separate PostgreSQL databases.
- **Memory floor:** Even if an organization only wants Git hosting and basic CI, the Rails monolith loads the full application runtime, requiring significantly more baseline RAM than lightweight Go forges.
- **All-or-nothing resilience:** Misconfigured Sidekiq queues or an exhausted Redis instance can stall merge request updates, webhook delivery, and pipeline triggers all at once.

## Failure Modes of the All-in-One Model

1. **Feature sprawl vs. depth:** Built-in features (such as issue boards, package registries, or DAST) cover 80% of common workflows out of the box, but teams with specialized requirements (complex Jira workflows, enterprise artifact promotion pipelines) often outgrow the built-in module and end up integrating external tools anyway—reintroducing the glue they hoped to eliminate.
2. **Tier-gated governance:** Because the unified platform is monetized via an open-core model, critical enterprise controls—such as multiple MR approval rules, merge trains, and security compliance dashboards—sit behind paid tiers, creating friction when teams design workflows around Community Edition.
3. **Operational gravity:** Consolidating the entire SDLC onto one platform raises the blast radius of downtime. When GitLab goes down, developers lose code push/pull, CI/CD, container registries, and issue tracking simultaneously.
