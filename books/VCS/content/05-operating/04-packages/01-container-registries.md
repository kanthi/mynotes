---
title: Container Registries
---

# Container Registries

Container registries implement the **OCI Distribution Specification (v1.1)**, a stateless HTTP/REST protocol layered over content-addressable blob storage. Understanding the wire protocol explains how multi-architecture images, supply-chain attestations, pull-through caches, and zero-copy promotions operate in production.

## The OCI Distribution Protocol

Every OCI registry exposes a `/v2/` API divided into three operations:

1. **Blob existence and download**: `HEAD /v2/<name>/blobs/<digest>` checks whether a layer is already stored; `GET` streams the compressed tar/zstd layer.
2. **Chunked or monolithic blob upload**: `POST /v2/<name>/blobs/uploads/` initiates an upload session, followed by `PATCH` chunks and a final `PUT` carrying `?digest=sha256:...`.
3. **Manifest push and pull**: `PUT` or `GET /v2/<name>/manifests/<reference>` (where `<reference>` is either a tag or a `sha256:...` digest) uploads or retrieves the JSON manifest tying layers and config together.

### Cross-Repository Blob Mounting

When promoting an image from `acme/app-dev` to `acme/app-prod` on the same registry, the client does not re-upload gigabytes of base layers. It issues a cross-repository mount request:

```http
POST /v2/acme/app-prod/blobs/uploads/?mount=sha256:9f8a1b...&from=acme/app-dev HTTP/1.1
Host: registry.internal
```

If the registry confirms the caller has read access to `acme/app-dev` and write access to `acme/app-prod`, it links the blob in metadata and returns `201 Created` immediately with zero bytes transferred.

## Multi-Architecture Image Indexes

Production clusters run mixed `linux/amd64` and `linux/arm64` (Graviton, Ampere) nodes. Rather than publishing separate `:v1.4-amd64` and `:v1.4-arm64` tags, CI pushes an **OCI Image Index** (`application/vnd.oci.image.index.v1+json`) under a single tag, pointing to per-architecture image manifests:

```json
{
  "schemaVersion": 2,
  "mediaType": "application/vnd.oci.image.index.v1+json",
  "manifests": [
    {
      "mediaType": "application/vnd.oci.image.manifest.v1+json",
      "digest": "sha256:1111aaaa...",
      "size": 1420,
      "platform": { "architecture": "amd64", "os": "linux" }
    },
    {
      "mediaType": "application/vnd.oci.image.manifest.v1+json",
      "digest": "sha256:2222bbbb...",
      "size": 1418,
      "platform": { "architecture": "arm64", "os": "linux" }
    }
  ]
}
```

When a node's `containerd` pulls the index digest (`@sha256:...`), it resolves its local OS and CPU architecture from the index list and fetches only the matching child manifest and layers.

## OCI Artifacts and the Referrers API

Registries store more than runnable containers: Helm charts, WebAssembly modules, OPA policies, SBOMs (SPDX/CycloneDX), Cosign signatures, and SLSA provenance attestations all use OCI manifests with custom `artifactType` values.

In OCI Distribution v1.1, artifacts attach to a container image via the `subject` field in their manifest rather than polluting the repository's tag list with `.sig` or `.sbom` suffix tags:

```bash
# Attach an SPDX SBOM and sign an image using Cosign + ORAS
cosign sign --yes "registry.internal/acme/api@${IMAGE_DIGEST}"

oras attach \
  --artifact-type application/spdx+json \
  "registry.internal/acme/api@${IMAGE_DIGEST}" \
  sbom.spdx.json:application/spdx+json

# Query all attached signatures, SBOMs, and attestations
oras discover "registry.internal/acme/api@${IMAGE_DIGEST}"
```

Admission controllers (Kyverno, OPA Gatekeeper, Ratify) query `GET /v2/<name>/referrers/<digest>` at deploy time to verify that an image has both a valid signature and a vulnerability-free SBOM before allowing pods to schedule.

> [!NOTE]
> Older registries that do not yet implement the native `/v2/<name>/referrers/<digest>` endpoint use the OCI v1.1 **referrers tag schema** fallback (`sha256-<hex>` tags). Both `oras` and `cosign` support this fallback automatically, though native referrers indexing avoids tag-listing overhead at scale.

## Pull-Through Caching and Rate-Limit Resilience

Every node pulling `docker.io/library/alpine:3.20` directly from the internet exposes your fleet to upstream rate limits (`429 Too Many Requests`), egress bandwidth costs, and upstream outages.

Deploy a **pull-through cache** (a local Harbor proxy cache project, `registry:2` proxy, or `spegel` peer-to-peer node cache) and configure `containerd` on every Kubernetes node to mirror upstream registries:

```toml
# /etc/containerd/certs.d/docker.io/hosts.toml
server = "https://registry-1.docker.io"

[host."https://mirror.registry.internal/v2/dockerhub-proxy"]
  capabilities = ["pull", "resolve"]
  override_path = true
```

## Common Failure Modes

- **Media-type mismatch between Docker v2 and OCI v1**: Legacy tools expecting `application/vnd.docker.distribution.manifest.v2+json` reject `application/vnd.oci.image.manifest.v1+json` manifests emitted by modern `buildx` or `ko`. Upgrade admission webhooks and scanners to OCI v1.1-compatible parsers, or check `Accept` headers during migration.
- **Stale mutable tags in pull-through caches**: A proxy cache that caches tag-to-digest resolutions for 24 hours will serve an outdated image even after upstream `:v1` is updated. Pin production workloads by `@sha256:...` digest; digests never go stale in a cache.
- **Unauthenticated `429` storms during cluster autoscaling**: When 50 new nodes boot simultaneously and pull base images from Docker Hub without a pull-through mirror or registry credentials, the shared NAT gateway IP hits anonymous pull limits and pods stall in `ImagePullBackOff`.
- **Orphaned referrers during retention sweeps**: A garbage-collection rule that deletes untagged manifests without checking `subject` links can wipe signatures or SBOMs attached via the OCI Referrers API, causing admission controllers to block valid running workloads on the next pod reschedule.

For how non-container ecosystems structure their metadata and integrity checks, see [Language Package Managers](02-language-packages.md).
