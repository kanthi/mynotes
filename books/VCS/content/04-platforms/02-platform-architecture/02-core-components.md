---
title: Core Components of a Git Hosting Platform
---

# Core Components of a Git Hosting Platform

Every production Git hosting platform—whether deployed as a single-node Go binary or a distributed Kubernetes cluster—separates responsibilities into six distinct architectural layers. Understanding how requests traverse these layers is essential for capacity planning, debugging slow clones, and designing high-availability topologies.

![Architecture of a Git hosting platform showing ingress edge, web API tier, Git RPC storage, relational database, object storage, and CI/CD runner fleet](../../../images/diagram-vcs-forge-architecture.svg)

## The Six Core Subsystems

### 1. Ingress and Protocol Edge

The edge layer terminates client connections across two incompatible transport protocols:

- **HTTP(S) Reverse Proxy** (NGINX, Envoy, HAProxy): Terminates TLS, enforces rate limits, routes browser/API traffic to the web tier, and streams Smart HTTP Git traffic (`/info/refs`, `/git-upload-pack`, `/git-receive-pack`) without buffering large request bodies.
- **SSH Daemon** (OpenSSH or embedded Go `sshd`): Authenticates client public keys against the platform's key registry, resolves `SSH_ORIGINAL_COMMAND`, and proxies the bidirectional byte stream to the Git storage layer.

### 2. Web and API Application Tier

Stateless application servers render the web UI, serve REST and GraphQL APIs, evaluate authorization policies, and enqueue background jobs. Because this tier holds no local repository state, it scales horizontally behind the HTTP load balancer.

### 3. Git Storage and RPC Layer

This layer owns the bare `.git` directories on fast block storage (NVMe/SSD). Platforms diverge into two models here:

- **Direct POSIX access** (Gitea, Forgejo): Application workers spawn `git` subprocesses directly against a local or shared filesystem.
- **Dedicated Git RPC service** (GitLab Gitaly): All Git reads and writes route over gRPC to dedicated storage nodes, eliminating NFS dependency and enabling packfile caching and Praefect/Raft replication.

### 4. Relational Metadata Store

PostgreSQL (or MySQL/SQLite in smaller deployments) stores all structured non-Git state: users, organizations, SSH key fingerprints, repository permissions, issues, pull requests, review comments, branch protection rules, and audit logs.

### 5. Object and Blob Storage

S3-compatible object storage offloads large, non-text assets that perform poorly in Git packfiles or relational databases:

- Git LFS binary objects
- CI/CD job logs and build artifacts
- Release tarballs and binaries
- Container registry (OCI) image layers and package feeds

### 6. CI/CD Runner Fleet

Ephemeral execution agents (containers, Firecracker microVMs, or cloud VMs) poll the control plane over HTTPS or gRPC for queued jobs. Because runners execute untrusted branch code, they must remain network-isolated from the relational database and Git storage internals, receiving only short-lived, scoped clone tokens.

## End-to-End Request Flows

### Flow A: `git clone` over SSH

1. Client connects to port `22` and presents an SSH public key.
2. SSH daemon queries the Web/API tier (or local cache) to map the key fingerprint to a user ID and verify `read` permission on the target repository.
3. SSH daemon forwards the `git-upload-pack` stream to the Git storage layer.
4. Git storage computes reachable objects, builds a packfile stream, and pipes it back to the client.

### Flow B: `git push` Triggering a PR Update and CI

1. Client pushes commits via `git-receive-pack` (SSH or HTTPS).
2. Git storage runs `pre-receive`, calling the Web/API tier to verify branch protection and `write` permissions.
3. Refs advance on disk; `post-receive` emits a push event to the job queue.
4. Background workers update matching open PRs in PostgreSQL, dispatch webhooks, and mark a CI pipeline `pending`.
5. An idle CI runner claims the job, clones the commit SHA over Smart HTTP using a short-lived job token, runs tests, and posts the final commit status back via the API.

## Reference Multi-Component Deployment Topology

The following `docker-compose.yml` illustrates how these six subsystems map onto concrete containers with explicit healthchecks and isolation boundaries:

```yaml
services:
  ingress:
    image: nginx:1.27-alpine
    ports:
      - "80:80"
      - "443:443"
    depends_on:
      forge-app:
        condition: service_healthy

  forge-app:
    image: codeberg.org/forgejo/forgejo:10
    ports:
      - "2222:22"
    environment:
      FORGEJO__database__DB_TYPE: postgres
      FORGEJO__database__HOST: postgres:5432
      FORGEJO__cache__ADAPTER: redis
      FORGEJO__cache__HOST: redis://redis:6379/0
      FORGEJO__storage__STORAGE_TYPE: minio
    volumes:
      - git_repos:/data/git
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://localhost:3000/api/v1/version"]
      interval: 15s
      timeout: 5s
      retries: 5

  postgres:
    image: postgres:17-alpine
    environment:
      POSTGRES_USER: forge
      POSTGRES_PASSWORD: change-me-in-prod
      POSTGRES_DB: forge
    volumes:
      - pg_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U forge"]
      interval: 10s
      timeout: 5s
      retries: 5

  redis:
    image: redis:7-alpine
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 3s
      retries: 5

  minio:
    image: quay.io/minio/minio:latest
    command: server /data --console-address ":9001"
    volumes:
      - s3_data:/data

  ci-runner:
    image: code.forgejo.org/forgejo/runner:6
    depends_on:
      forge-app:
        condition: service_healthy

volumes:
  git_repos:
  pg_data:
  s3_data:
```

## Component-Level Failure Modes

| Component | Common Failure Mode | Symptom | Mitigation |
| :--- | :--- | :--- | :--- |
| **Ingress Proxy** | Request buffering enabled for HTTP | Large `git push` hangs or fails with `413 Payload Too Large` | Set `proxy_request_buffering off` and increase timeouts |
| **Git Storage** | Un-repacked repo with thousands of loose objects | `git-upload-pack` spikes CPU/RAM and OOM-kills | Schedule `git maintenance` / `repack -Adb` and bitmap generation |
| **PostgreSQL** | Connection pool exhaustion during webhook/CI bursts | `502 Bad Gateway` on web UI and failed `pre-receive` auth checks | Deploy PgBouncer and cap per-worker pool sizes |
| **Object Storage** | Unreferenced LFS/artifact orphan accumulation | S3 bucket grows unbounded after branch/PR deletion | Run periodic garbage-collection sweeps |
| **CI Runners** | Shared persistent runner host across untrusted PRs | Cross-PR secret theft or cache poisoning | Enforce ephemeral, single-use VMs/containers per job |
