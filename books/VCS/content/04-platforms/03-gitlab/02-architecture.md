---
title: GitLab Architecture
---

# GitLab Architecture

GitLab's production architecture separates high-concurrency I/O, transactional state, Git storage, and untrusted CI execution into specialized processes that can run either on a single Omnibus host or across a distributed Kubernetes and VM cluster. Understanding the request and data paths between these components is essential for capacity planning and incident response.

## Request Routing and Edge Layer

Every HTTP and Git-over-HTTPS request enters through a reverse proxy (typically NGINX or an ingress controller) and passes immediately to **`gitlab-workhorse`**, a Go reverse proxy sitting in front of the Rails application server.

Workhorse exists because Ruby's Puma server is optimized for fast, short-lived dynamic requests, not multi-gigabyte uploads or long-lived connections:

- **Git Smart HTTP:** `git clone` and `git fetch` stream large packfiles over minutes. Workhorse intercepts `/info/refs` and `/git-upload-pack`, authenticates the request against Rails, and streams the packfile directly from Gitaly without tying up a Puma worker thread.
- **Large Uploads and LFS:** When a user or CI runner uploads a 2 GiB build artifact or LFS object, Workhorse buffers or streams it directly to S3-compatible object storage and passes only a signed metadata payload to Rails.
- **WebSockets and ActionCable:** Live UI updates for merge request comments and pipeline graphs terminate at Workhorse/ActionCable.

SSH Git traffic bypasses HTTP entirely: `sshd` (or `gitlab-sshd`) invokes `gitlab-shell`, which calls the Rails internal API (`/api/v4/internal/allowed`) to verify the SSH key and branch permissions, then proxies the raw Git stream over gRPC to Gitaly.

## The Rails Core: Puma, Sidekiq, PostgreSQL, and Redis

The Rails monolith runs in two modes:

1. **Puma (Web/API):** Multi-worker, multi-threaded Ruby processes serving the web UI, REST API, GraphQL API, and internal runner/shell endpoints.
2. **Sidekiq (Background Jobs):** Asynchronous workers executing webhook delivery, email notifications, repository imports, pipeline stage transitions, and mergeability checks.

### Database Decomposition and Redis Segmentation

At scale, GitLab splits state across dedicated PostgreSQL and Redis instances to contain noisy-neighbor contention:

- **PostgreSQL (`main`, `ci`, `sec`):** High-churn CI tables (`ci_builds`, `ci_job_artifacts`, `ci_pipelines`) generate massive write volume and table bloat. Decomposing `ci` onto its own PostgreSQL cluster prevents CI vacuum/checkpoint stalls from blocking user logins or merge requests.
- **Redis instances:** Production reference architectures isolate Redis by workload—separating **cache**, **sessions/shared state**, **Sidekiq queues**, and **rate-limiting/trace chunks**—because evicting a cache key is harmless, whereas evicting a Sidekiq job or CI trace chunk causes data loss.

## Gitaly and Praefect

Gitaly is a Go service that owns all bare Git repositories on local block storage (ideally NVMe SSDs). Neither Puma nor Sidekiq ever touches `.git` directories directly; every commit lookup, diff, blame, merge, and `git-receive-pack` happens via gRPC calls to Gitaly.

```text
Client (git push)
  │
  ├─► HTTPS ─► NGINX ─► Workhorse ──(auth check)──► Puma (Rails)
  │                        │
  │                        └────(gRPC stream)────► Gitaly ──► Local NVMe (.git)
  │
  └─► SSH ───► gitlab-shell ──(auth check)───────► Puma (Rails)
                   │
                   └────────────(gRPC stream)────► Gitaly ──► Local NVMe (.git)
```

For high availability, **Gitaly Cluster** places **Praefect** (a stateless Go proxy backed by its own PostgreSQL database) in front of three Gitaly storage nodes, replicating every write across nodes and electing a primary per repository. Alternatively, **Gitaly Cluster with Raft** (introduced for simpler HA without external Praefect DB overhead in newer topologies) coordinates consensus directly among storage nodes.

> [!WARNING]
> Never mount the same Git storage directory across multiple Gitaly nodes over NFS. Gitaly's concurrency model, lockfiles, and repository maintenance (`git repack`, `commit-graph`) assume exclusive ownership of local POSIX storage.

## Execution and Artifact Planes

- **GitLab Runner:** Runs outside the GitLab core, polling `/api/v4/jobs/request` over HTTPS. Because runners only make outbound connections, they can sit inside private VPCs, on-premises GPU clusters, or ephemeral cloud autoscalers without exposing inbound ports to the GitLab server.
- **Object Storage (S3/GCS/Azure Blob):** Stores CI job logs, build artifacts, Git LFS objects, Terraform state files, and package registries. Offloading these from local disk makes web/Sidekiq nodes stateless.
- **Container Registry:** A Go distribution registry paired with a dedicated PostgreSQL metadata database. The metadata database enables **online garbage collection**, reclaiming space from deleted tags without taking the registry read-only.
- **KAS (GitLab Agent Server):** Terminates persistent gRPC/WebSocket tunnels from `agentk` pods running inside Kubernetes clusters, enabling pull-based GitOps deployments and secure CI-to-cluster access without storing long-lived `kubeconfig` credentials in CI variables.

## Production Failure Modes

1. **Sidekiq queue starvation:** A burst of imports or thousands of webhook retries can fill default Sidekiq queues, delaying pipeline status updates and merge button readiness. **Mitigation:** Route urgency-critical queues (`pipeline_processing`, `merge`) to dedicated Sidekiq worker pools.
2. **Gitaly `pack-objects` OOM/CPU exhaustion:** Simultaneous `git clone` storms from misconfigured CI jobs spawn dozens of `git pack-objects` processes. **Mitigation:** Enable Gitaly's `pack_objects_limiting` (`max_concurrency`) and pack-objects cache so identical clones reuse cached pack streams.
3. **Workhorse/NGINX timeout mismatch:** Large `git push` or artifact uploads fail mid-stream if NGINX `proxy_read_timeout` is shorter than Workhorse's upstream response window.
4. **PostgreSQL connection exhaustion:** Scaling Puma workers without PgBouncer in transaction-pooling mode quickly exhausts PostgreSQL `max_connections`. Reference architectures place PgBouncer in front of every PostgreSQL cluster.
