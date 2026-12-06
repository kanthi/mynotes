---
title: Self-Hosted Registry Architecture
---

# Self-Hosted Registry Architecture

Running a self-hosted registry—such as **CNCF Harbor**, **Zot**, **CNCF Distribution (`registry:2`)**, or a **Forgejo/GitLab integrated registry**—eliminates per-gigabyte cloud egress fees, keeps proprietary artifacts inside air-gapped or VPC perimeters, and provides a single control plane for vulnerability scanning and signing policies.

## Reference Production Topology

A high-availability registry separates stateless HTTP API workers from stateful metadata, caching, and object storage:

```text
                    ┌──────────────────────────────┐
  Clients / Nodes ──►  L7 TLS Load Balancer / WAF  │
                    └──────────────┬───────────────┘
                                   │
                    ┌──────────────▼───────────────┐
                    │  Stateless Registry API Pods  │
                    │  (Harbor Core / Distribution) │
                    └──┬───────────┬───────────┬───┘
                       │           │           │
          ┌────────────▼──┐   ┌────▼────┐   ┌──▼──────────────────┐
          │  PostgreSQL   │   │  Redis  │   │  S3-Compatible Store │
          │  (Metadata,   │   │ (Token/ │   │  (MinIO / Ceph / S3) │
          │   RBAC, Scan) │   │  Cache) │   │  ◄── Presigned Pull  │
          └───────────────┘   └─────────┘   └─────────────────────┘
```

### Component Responsibilities

- **Stateless Registry API Workers**: Handle `/v2/` requests, manifest validation, and OCI Referrers queries. Scale horizontally behind an L7 load balancer.
- **Object Storage (S3 / MinIO / Ceph RGW)**: Stores immutable layer blobs and manifests. Configure **presigned URL redirects** (`storage.redirect.disable: false` in Distribution) so `GET /v2/<name>/blobs/<digest>` returns `307 Temporary Redirect` pointing directly to S3/CDN. Blob egress then bypasses the registry application pods entirely.
- **PostgreSQL**: Stores project RBAC, tag/artifact metadata, retention rules, audit logs, and Trivy vulnerability scan results (in Harbor).
- **Redis**: Caches blob descriptors, upload session state, and short-lived authentication tokens to keep pull latency low under high concurrency.

> [!NOTE]
> For smaller teams or edge/air-gapped sites wanting a single-binary OCI-native registry without PostgreSQL or Redis dependencies, **Zot** (`zotregistry.dev`) embeds SQLite/BoltDB metadata, OCI Referrers, Trivy scanning, and pull-through sync in a single Go binary.

## Token Authentication and Forge RBAC

OCI registries separate authentication from the `/v2/` data plane using the **Docker Registry Token Authentication** flow:

1. An unauthenticated client requests `GET /v2/acme/api/manifests/v1.0.0`.
2. The registry responds `401 Unauthorized` with a `Www-Authenticate: Bearer realm="https://registry.internal/service/token",service="harbor-registry",scope="repository:acme/api:pull"` header.
3. The client presents its OIDC token, robot account secret, or Forgejo/GitLab PAT to the token realm endpoint.
4. The token service verifies RBAC permissions and returns a short-lived signed JWT (`access` claim scoped to `pull` or `push,pull`), which the client presents to `/v2/`.

Integrate the token service with your identity provider (OIDC/SAML) for human engineers and use **scoped robot accounts** or **CI OIDC trust policies** for automated pipelines. Never share a single `admin` robot account across repositories.

## Replication and Geo-Distribution

Multi-region clusters should not pull gigabytes of layers across WAN links on every pod startup:

- **Pull-based replication (hub-and-spoke)**: A central primary registry receives CI pushes and vulnerability scans; regional edge registries replicate tagged release artifacts on webhook notification or schedule.
- **Push-based replication**: Harbor pushes newly scanned, signed artifacts to remote regional registries immediately after passing policy gates.
- **Node-local P2P caching (`spegel` / Dragonfly)**: Within a Kubernetes cluster, peer-to-peer OCI mirrors allow nodes to fetch common base layers from sibling nodes over the cluster LAN rather than hitting the central registry simultaneously.

## Online vs Read-Only Garbage Collection

Sweeping unreferenced blobs from object storage is the riskiest operational task in registry administration.

In legacy `registry:2` deployments, running `registry garbage-collect --delete-untagged` while clients were pushing caused the TOCTOU race described in [Theory](00-theory.md), forcing operators to put the entire registry into **read-only mode** during maintenance windows.

Modern Harbor (and S3 lifecycle-aware registries) support **online garbage collection** using a two-step grace period:

1. Workers mark unreferenced blobs and record a deletion timestamp.
2. Only blobs that remain unreferenced past a configurable grace window (for example, 2 hours—longer than any active multipart upload) are swept from S3.

```bash
# Example Distribution config snippet enabling S3 presigned redirects
# /etc/docker/registry/config.yml (excerpt)
# Always verify TLS on the S3 endpoint when redirects are enabled.
cat <<'EOF'
version: 0.1
storage:
  s3:
    region: us-east-1
    bucket: acme-registry-blobs
    encrypt: true
    secure: true
    v4auth: true
    redirect:
      disable: false
EOF
```

> [!WARNING]
> When `redirect.disable: false` is active, Kubernetes nodes (`containerd`) follow the `307 Redirect` directly to your S3/MinIO endpoint. Ensure every cluster node can reach the S3 endpoint over HTTPS and trusts its TLS certificate authority—otherwise pulls succeed at the registry API but fail at the S3 redirect.

## Common Failure Modes

- **S3 redirect TLS or firewall mismatch**: Registry API pods can reach internal MinIO over HTTP or an internal CA, but developer laptops or external runners following the `307` redirect cannot resolve the internal S3 hostname. Expose S3/MinIO via a reachable TLS endpoint or disable redirects for external ingress routes.
- **Database lock contention during bulk GC**: Running garbage collection on millions of artifacts during peak CI hours locks metadata tables and stalls `docker push` requests. Schedule heavy GC sweeps during off-peak hours and batch deletions.
- **Unreplicated vulnerability scan state**: In active-active setups without shared PostgreSQL/Trivy state, an image scanned in Region A appears "unscanned" in Region B, causing deployment admission policies to block rollouts until Region B re-scans. Replicate scan policies or run Trivy checks in CI and attach signed scan attestations via OCI Referrers.
- **Redis eviction breaking chunked uploads**: Configuring Redis with `maxmemory-policy allkeys-lru` on an undersized instance evicts active upload session keys mid-push, causing large multi-gigabyte image pushes to fail with `404 UPLOAD_UNKNOWN`. Size Redis for active session headroom and use `noeviction` for session state.
