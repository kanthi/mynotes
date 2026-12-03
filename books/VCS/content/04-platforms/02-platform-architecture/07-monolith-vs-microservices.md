---
title: Monolith vs Microservices
---

# Monolith vs Microservices

Most successful Git hosting platforms are **not** fine-grained microservices architectures. Across the industry, the dominant pattern is either a **modular monolith** paired with specialized data-plane daemons (GitLab, Gitea, Forgejo) or a **coarse-grained service architecture** organized around bounded contexts rather than per-entity microservices (GitHub, SourceHut). Understanding why requires looking at the transactional and latency realities of version control.

## Why Git Platforms Resist Fine-Grained Microservices

A single user action—merging a pull request—touches multiple tightly coupled domains simultaneously:

1. Verify branch protection rules, `CODEOWNERS` approvals, and CI check status.
2. Execute a three-way merge in Git and advance `refs/heads/main` atomically.
3. Update the pull request state to `merged`, record the merge commit SHA, and close linked issues.
4. Emit audit log entries, trigger downstream CI pipelines, and enqueue webhook deliveries.

Splitting users, permissions, repositories, pull requests, and mergeability checks into five independent microservices with separate databases turns this single operation into a distributed saga:

- **Consistency hazards**: If the Git ref advances but the `pull-request-service` fails to mark the PR merged, the UI shows an open PR whose commits are already on `main`.
- **N+1 RPC amplification**: Rendering a repository's pull request list requires checking repository visibility, user permissions, CI status, and diff stats for 25–50 PRs. Over REST/gRPC boundaries, this multiplies tail latency and serialization CPU overhead.

## The Real-World Architectural Spectrum

| Architecture Pattern | Representative Platforms | Core Control Plane | Data & Execution Plane | Primary Advantage | Primary Trade-off |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Single-binary monolith | Gitea, Forgejo | Go binary (web, API, SSH, queues) | SQL DB + local disk / S3 + external runners | Minimal operational footprint; trivial upgrades | Single-node scaling ceiling without clustering |
| Modular monolith + daemons | GitLab | Ruby on Rails + Sidekiq workers | Workhorse (Go), Gitaly (Go/gRPC), PostgreSQL, Redis, S3 | Unified data model & ACID transactions with isolated Git I/O | High baseline RAM (~4–8 GB min); tightly coupled Rails codebase |
| Coarse-grained services | GitHub, SourceHut | Distinct domain apps (GitHub: Rails core + specialized services; SourceHut: `git.sr.ht`, `builds.sr.ht`, etc.) | Spokes/DGit, Babeld, Actions, shared SSO/GraphQL | Independent scaling and fault isolation per domain | Higher deployment, networking, and schema-coordination overhead |

### Separating Control Plane from I/O Plane

The most durable lesson from GitLab and GitHub is **not** to split business logic into microservices, but to extract **slow I/O and protocol termination** out of the application runtime:

- **HTTP buffering and Git Smart HTTP**: Ruby, Python, or JVM web workers should never hold open sockets for a 2 GB `git clone` or artifact upload. A lightweight Go proxy (like GitLab Workhorse) terminates the slow client stream and passes only fast metadata requests to the monolith.
- **Git disk execution**: Running `git` subprocesses directly on local NVMe nodes behind a gRPC boundary (Gitaly) keeps the monolith stateless without fragmenting relational business logic.

## Comparing Deployment Topologies

Consider the operational difference between a modular monolith and a multi-service deployment for a self-hosted team. In a single-binary or modular-monolith topology, local state and service discovery fit in a minimal process tree:

```yaml
# Minimal modular topology: stateless web/SSH + local Git daemon + Postgres
services:
  postgres:
    image: postgres:16-alpine
    volumes:
      - pg_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U forge"]
      interval: 5s
      retries: 5

  forge:
    image: codeberg.org/forgejo/forgejo:9
    depends_on:
      postgres:
        condition: service_healthy
    ports:
      - "3000:3000"
      - "2222:22"
    volumes:
      - git_data:/data
```

In contrast, splitting that same platform into separate `auth-service`, `repo-service`, `pr-service`, `ci-service`, and `webhook-service` containers requires distributed tracing, service-to-service mTLS or mesh routing, schema-version compatibility matrices during rolling upgrades, and eventual-consistency reconciliation jobs.

> [!TIP]
> Adopt microservices only when organizational scale (hundreds of engineers shipping independently) or sharply divergent resource profiles (e.g., ephemeral CI build runners, container registry blobs, or code-search indexing) justify the distributed systems tax.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| Distributed monolith | Microservices share a single database schema or require synchronous lockstep deploys | Enforce strict schema ownership; keep coupled domain logic inside a modular monolith |
| Cascading latency on dashboard load | Synchronous fan-out from web tier to multiple downstream services without deadlines | Set aggressive per-RPC timeouts, circuit breakers, and degraded UI fallbacks |
| Version skew during upgrades | Stateless API pods upgraded ahead of storage daemons with breaking RPC changes | Follow expand-and-contract RPC/schema versioning; upgrade storage daemons before or alongside web workers |
| Monolith worker starvation | Long-running Git clones or artifact uploads occupy synchronous web threads | Offload streaming I/O to a reverse proxy (Workhorse/Envoy) and background queues (Sidekiq/Redis) |
