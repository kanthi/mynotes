---
title: Theory
---

# Theory: A Registry is an Object Store with Language Semantics

At its core, every package and container registry—whether OCI Distribution, npm, PyPI, Cargo, or Go's `GOPROXY`—splits into two distinct planes:

1. **A content-addressable blob store**: Immutable byte sequences (tarballs, wheels, container filesystem layers, SBOM documents) keyed by their cryptographic hash (`sha256:...` or `sha512:...`).
2. **A mutable metadata and resolution plane**: Human-readable names, version tags, semver indexes, `dist-tags` (`latest`, `next`), and dependency graphs that map a user-facing coordinate to one or more immutable blob digests.

Treating a registry as a single monolithic filesystem obscures why deployments break, why deletion is hard, and why supply-chain verification works.

```text
  Mutable Metadata Plane                   Immutable Blob Store
  ──────────────────────                   ────────────────────
  acme/api:v1.4.2 ───────┐
                         ├──► Manifest ───► sha256:9f8a... (Config JSON)
  acme/api:latest ───────┘    (sha256:4c1e) ├──► sha256:3b2d... (Base Layer)
                                            └──► sha256:7e01... (App Layer)
```

## Content Addressing and Deduplication

Because blobs are addressed by the cryptographic hash of their contents, two packages or container images that share an identical base layer or vendored dependency store that blob **once** on disk or in object storage.

Content addressing provides three guarantees:

- **Idempotent uploads**: Uploading a blob whose digest already exists in the store is a no-op (`HEAD` check returns `200 OK` or `202 Accepted` without re-transmitting bytes).
- **Tamper detection**: A client or CI runner pulling `sha256:7e01...` computes the hash of the received stream locally; any bit flip or man-in-the-middle substitution fails verification immediately.
- **Zero-copy promotion**: Moving an artifact from a `dev` repository to a `prod` repository within the same registry only updates metadata pointers (or performs a cross-repository blob mount), without copying gigabytes of layer data.

## Tags Are Mutable Pointers; Digests Are Commitments

A tag (`v1.4`, `latest`, `1.2.3-SNAPSHOT`) is a mutable reference, analogous to a Git branch. A digest (`sha256:...`) is an immutable commitment, analogous to a Git commit hash.

If a CI pipeline or Kubernetes `Deployment` references `registry.internal/acme/api:v1.4`, two nodes pulling at different times can receive different binaries if someone overwrites `:v1.4`. Worse, Kubernetes `imagePullPolicy: IfNotPresent` will keep running the old cached image on nodes that already pulled `:v1.4` while new nodes pull the overwritten image, creating silent version skew across replicas.

| Reference Type | Mutability | Reproducibility | Safe for Production Deployments |
| :--- | :--- | :--- | :--- |
| **Tag** (`:latest`, `:v1.4`) | Mutable (can be overwritten) | Low (time-dependent) | No, unless registry enforces strict tag immutability |
| **Digest** (`@sha256:...`) | Immutable (cryptographically bound) | High (bit-for-bit identical) | Yes |
| **Lockfile + Integrity Hash** | Immutable per lockfile commit | High (verified on install) | Yes (`package-lock.json`, `Cargo.lock`, `go.sum`) |

## Language Semantics Over Raw Blobs

While the blob store is language-agnostic, each ecosystem imposes different rules on the metadata plane:

- **OCI / Docker**: Hierarchical manifests (`Image Index` → `Image Manifest` → `Config` + `Layers`) plus an `OCI Referrers` graph for signatures and SBOMs.
- **npm / Cargo / PyPI**: Flat or scoped package namespaces with semver constraint resolution (`^1.2.0`), requiring the metadata plane to serve a fast, cacheable version index (`package.json` metadata, PEP 503/691 HTML/JSON, or Cargo sparse HTTP index).
- **Go (`GOPROXY`)**: Versioned immutable zip archives tied directly to VCS tags, backed by a transparent cryptographic log (`sum.golang.org`) so even a compromised proxy cannot silently alter a module version's contents.

## Two-Phase Deletion and Garbage Collection

Because multiple tags, manifests, and packages can reference the same underlying blob, deleting a tag or package version cannot immediately unlink the blob from object storage. Doing so would corrupt other images or packages sharing that layer.

Registries therefore separate deletion into two phases:

1. **Untag / Soft-delete (Metadata Plane)**: Removes the human-readable tag or manifest reference from the metadata index. Existing blobs remain untouched.
2. **Mark-and-Sweep Garbage Collection (Blob Plane)**: Scans every remaining live manifest in the metadata plane to build a reachability set of referenced digests, then deletes any unreferenced ("dangling") blobs from object storage.

> [!WARNING]
> Mark-and-sweep garbage collection has a classic **Time-of-Check to Time-of-Use (TOCTOU) race**: if a client uploads a new layer blob during the mark phase—before its manifest is pushed and linked in the metadata plane—a naive sweep phase will delete the newly uploaded blob, causing the subsequent manifest push to fail with `BLOB_UNKNOWN`. Production registries either run GC in read-only mode, use grace-period timestamps (never sweep blobs younger than e.g. 24 hours), or coordinate via transactional metadata locks.

## Common Failure Modes

- **Metadata-blob skew after backup restore**: Restoring the PostgreSQL metadata database from a snapshot taken 1 hour *after* the S3 blob store backup leaves metadata pointing to digests that do not exist in S3. Always back up metadata before or atomically with blob storage, and verify reachability after restore.
- **Tag-immutability bypass via deletion**: Enabling "immutable tags" while still allowing `DELETE` on tags lets an attacker or script delete `:v1.0.0` and re-push a different binary under `:v1.0.0`. Production release repositories must disable both overwrite *and* deletion of release tags.
- **Index cache staleness**: Aggregating proxies or CDNs caching package metadata indexes too aggressively cause `pip install` or `npm install` to miss newly published versions for minutes after CI reports success.

For how these principles are standardized in container ecosystems, see [Container Registries](01-container-registries.md).
