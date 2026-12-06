---
title: CDN and Geo-Distributed Hosting
---

# CDN and Geo-Distributed Hosting

Software organizations with distributed engineering teams and multi-region CI/CD clusters face a physics problem: a 2 GB `git clone` over a 180 ms transoceanic link suffers from both TCP round-trip penalties during protocol negotiation and expensive cross-region bandwidth charges. Putting a standard HTTP reverse proxy in front of a Git server does not solve this—interactive `git-upload-pack` negotiations are dynamic POST requests that bypass CDN caches. Effective geo-distribution separates **cacheable immutable payloads** from **mutable ref state** and places read replicas close to users.

## What Is Cacheable vs. What Is Dynamic

| Traffic Type | HTTP Method / Endpoint | Cacheable at CDN? | Reason |
| :--- | :--- | :--- | :--- |
| **Ref Discovery** | `GET /repo.git/info/refs?service=git-upload-pack` | **No** (or max 1–2s microcache) | Refs mutate on every push; stale refs cause failed pushes or stale CI builds |
| **Interactive Pack Negotiation** | `POST /repo.git/git-upload-pack` | **No** | Request body contains client-specific `have`/`want` commit OIDs |
| **Pre-built Bundles (`bundle-uri`)** | `GET /bundles/<repo>/<hash>.bundle` | **Yes (Immutable)** | Content-addressed or versioned snapshots; ideal for CDN edge caching |
| **Git LFS Objects** | `GET /lfs/objects/<sha256>` | **Yes (Immutable)** | Addressed strictly by SHA-256; never mutates |
| **Commit-Pinned Raw Blobs/Archives** | `GET /archive/<commit-sha>.tar.gz` | **Yes (Immutable)** | Tied to an immutable commit OID rather than a branch name |

> [!WARNING]
> Never configure a CDN to cache `info/refs` or branch-named archive URLs (like `/archive/main.tar.gz`) with long TTLs. Caching `info/refs` causes developers to receive `non-fast-forward` errors or miss recent merges; caching branch archives serves outdated code to CI pipelines.

## Edge Offloading with `bundle-uri` and LFS Redirects

The highest-leverage way to accelerate global clones without operating full Git servers in every continent is offloading bulk bytes to an edge CDN:

1. **LFS Presigned Redirects**: When a client fetches LFS objects via the Git LFS Batch API, the forge authenticates the request and returns a short-lived presigned URL pointing to a globally replicated object store or CDN edge, keeping multi-gigabyte binary transfers off the Git origin entirely.
2. **CDN-Backed `bundle-uri`**: Generate base and incremental `.bundle` files in object storage fronted by CloudFront, Cloudflare, or Fastly. Clients worldwide pull 99% of repository history from their nearest edge POP over HTTP/2 or HTTP/3, hitting the origin `git-upload-pack` only for commits landed since the last bundle build.

Verify that a client is actually pulling from the CDN bundle URI rather than falling back to the origin:

```bash
GIT_TRACE_PACKET=1 git -c fetch.bundleURI=true clone https://git.example.com/org/core.git /tmp/core 2>&1 | \
  grep -E "bundle-uri|bundle\."
```

## Geo-Distributed Git Topologies

When teams need low-latency *interactive* fetches, local CI runner proximity, or regional read resilience, deploy regional read mirrors alongside a single write primary.

### Primary-Write / Secondary-Read Architecture

Git does not natively support multi-primary concurrent writes to the same ref without external consensus. In a geo-distributed setup:

- **Primary Region**: Hosts the authoritative PostgreSQL primary and authoritative Git storage. All `git push` (`git-receive-pack`) and UI/API writes execute here.
- **Secondary Regions**: Host streaming PostgreSQL read replicas and read-only Git mirrors. When a commit lands on the primary, an asynchronous replication event triggers `git fetch` (or incremental bundle sync) on each secondary.
- **Traffic Routing**:
  - **GeoDNS / Anycast** routes HTTP/SSH read traffic (`git clone`, `git fetch`, web browsing) to the nearest secondary.
  - **Write Proxying**: If a developer runs `git push` against a regional secondary URL, the secondary's reverse proxy or SSH daemon transparently proxies the `git-receive-pack` stream to the primary region over a private backbone tunnel.

```nginx
# Nginx snippet on a Secondary Region node: serve fetches locally, proxy pushes to Primary
location ~ ^/(.+\.git)/git-upload-pack$ {
    proxy_pass http://127.0.0.1:8080; # Local Git backend
}

location ~ ^/(.+\.git)/git-receive-pack$ {
    proxy_pass https://primary-origin.internal.example.com;
    proxy_request_buffering off; # Stream large pushes without buffering to disk
    proxy_read_timeout 3600s;
}
```

### SSH Routing Across Regions

Unlike HTTP, SSH cannot inspect the Git service (`git-upload-pack` vs `git-receive-pack`) before completing the SSH handshake and authentication. Production deployments handle this in one of two ways:

1. **Dedicated Push/Pull Hostnames**: Users configure `remote.origin.url` to `ssh://git-eu.example.com/org/repo.git` and `remote.origin.pushurl` to `ssh://git-primary.example.com/org/repo.git`.
2. **Smart SSH Proxy**: A lightweight Go SSH frontend (such as GitLab Shell or custom `sshd` `ForceCommand`) terminates SSH at the edge, parses the `git-upload-pack` / `git-receive-pack` command string, and either serves `upload-pack` locally or opens a backend gRPC/SSH tunnel to the primary for `receive-pack`.

## Consistency Hazards and Replication Lag

Even a 500 ms replication delay between primary and secondary creates race conditions in automated workflows:

- **CI Checkout Race**: A webhook fires immediately when a PR merges on the primary. A CI runner in `eu-west` clones from the `eu-west` mirror 200 ms later and fails with `fatal: reference is not a tree: <sha>` because the mirror has not yet fetched the merge commit.
  - **Fix**: Direct CI runners in secondary regions to either wait for the secondary's ref watermark (via an API health check comparing the webhook's `after` SHA) or transparently fall back to the primary when a requested `want <oid>` is missing locally.
- **LFS Pointer vs. Object Race**: A user pushes an LFS object to the primary S3 bucket, then pushes the Git commit referencing it. If the S3 cross-region replication lags behind the Git ref replication, a secondary-region clone fails during `git lfs pull` with `404 Object not found`.
  - **Fix**: Configure the secondary LFS endpoint to fall back to the primary object store on a `404` miss and asynchronously populate the local cache.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Production Mitigation |
| :--- | :--- | :--- |
| **Stale Secondary Serves Missing Commit to CI** | Webhook triggers CI before async Git replication reaches the regional mirror | Route CI runners to primary for `want` misses, or pass `bundle`/ref-sync barrier checks before scheduling jobs |
| **Buffered Push Timeouts on Proxy** | Reverse proxy buffers a 4 GB `git-receive-pack` body to disk before forwarding to primary | Set `proxy_request_buffering off` (Nginx) and raise `proxy_read_timeout` / `client_max_body_size` |
| **Cross-Region Egress Cost Spike** | Secondary mirrors repeatedly re-fetch full packs or uncached LFS objects from primary | Use incremental `git fetch` over Wire Protocol v2, enable `bundle-uri` on CDN, and cache LFS objects in regional S3/MinIO buckets |
| **SSH Host Key Mismatch Warnings** | Regional edge SSH nodes present different host keys under a shared GeoDNS hostname | Distribute an identical Ed25519 SSH host keypair across all edge SSH frontends via your secrets manager (e.g., Vault / KMS) |
