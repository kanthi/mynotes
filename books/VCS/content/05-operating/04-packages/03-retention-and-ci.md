---
title: Retention and CI Integration
---

# Retention and CI Integration

CI pipelines are the largest producer of registry data. If every pull request commit pushes a multi-architecture container image, a BuildKit layer cache, an SBOM, and a Helm chart, storage grows quadratically with team size while 95% of pushed artifacts are obsolete within a week. At the same time, aggressive deletion can break running Kubernetes pods or rollbacks if active digests are pruned.

## Tagging Taxonomy

A predictable tagging scheme separates ephemeral CI artifacts from immutable release artifacts so retention rules can target them safely:

| Ref Pattern | Trigger | Mutability | Retention Target |
| :--- | :--- | :--- | :--- |
| `pr-<number>-<short_sha>` | Pull request commit | Immutable per commit | Delete on PR close or after 7–14 days |
| `sha-<short_sha>` | Merge to `main` | Immutable | Keep last 30–50 builds or 30 days |
| `v<major>.<minor>.<patch>` | Git release tag | Strictly immutable (deny overwrite & delete) | Keep indefinitely (or last N minor series) |
| `buildcache` | BuildKit `--export-cache` | Mutable | Keep latest cache manifest; prune unreferenced layers |

Avoid `:latest` in automated deployments. It carries no version or commit provenance, bypasses cache invalidation, and confuses rollback audits.

## Keyless OIDC Publishing and Signing from CI

CI jobs should publish and sign artifacts using **OIDC workload identity** rather than long-lived registry passwords or static Cosign private keys.

With Sigstore **Cosign** keyless signing, the CI runner exchanges its OIDC token with Fulcio (a short-lived certificate authority) for an X.509 certificate valid for 10 minutes, signs the image digest, and records the signature and timestamp in the Rekor transparency log—attaching the signature directly to the image via the OCI Referrers API:

```yaml
# GitHub Actions: Build, push by digest, sign keyless, and attest SBOM
permissions:
  contents: read
  packages: write
  id-token: write

jobs:
  release:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4

      - name: Log in to GHCR
        uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}

      - name: Build and push multi-arch image
        id: build
        uses: docker/build-push-action@v6
        with:
          push: true
          platforms: linux/amd64,linux/arm64
          tags: ghcr.io/${{ github.repository }}/api:sha-${{ github.sha }}
          cache-from: type=registry,ref=ghcr.io/${{ github.repository }}/api:buildcache
          cache-to: type=registry,ref=ghcr.io/${{ github.repository }}/api:buildcache,mode=max

      - name: Install Cosign
        uses: sigstore/cosign-installer@v3

      - name: Sign image digest with OIDC
        env:
          COSIGN_EXPERIMENTAL: "1"
        run: |
          cosign sign --yes \
            "ghcr.io/${{ github.repository }}/api@${{ steps.build.outputs.digest }}"
```

## Safe Retention Policies and Live-State Protection

Retention policies operate in two stages: **tag/manifest expiration** (which untags old artifacts) followed by **garbage collection** (which sweeps unreferenced blobs).

Never base retention solely on "age since push." A stable service that has not been redeployed in 90 days may still be running an image pushed 90 days ago; if a retention rule deletes all tags older than 60 days and garbage collection sweeps the blobs, the next Kubernetes node autoscaling event or pod eviction will fail with `ImagePullBackOff`.

Protect active workloads using three safeguards:

1. **Last-pulled / last-accessed tracking**: Retain any manifest pulled within the last 30 days, even if it was pushed 6 months ago.
2. **Release tag protection**: Exclude semver release tags (`v*.*.*`) and explicitly promoted tags (`prod-*`) from automated expiration.
3. **Live-cluster digest inventory**: Before running untag/GC sweeps, query active Kubernetes clusters (or Argo CD / Flux live state) for every currently running `imageID` digest and exclude those digests from deletion.

```bash
# Collect all image digests currently running in a Kubernetes cluster before GC
kubectl get pods --all-namespaces \
  -o jsonpath='{range .items[*]}{range .status.containerStatuses[*]}{.imageID}{"\n"}{end}{end}' \
  | sort -u > active-digests.txt
```

> [!IMPORTANT]
> Deleting a tag in Harbor, ECR, or GAR frees **zero object storage** until garbage collection runs. Conversely, running garbage collection without first expiring old PR tags and untagged manifests frees almost nothing because every old manifest still references its layers. Retention and GC must be scheduled together.

## Common Failure Modes

- **Build cache eviction thrashing**: A retention rule that deletes untagged or `:buildcache` manifests every night forces every morning CI build to recompile from layer 1. Exempt `*-buildcache` repositories or configure BuildKit `mode=min` / size-capped cache GC.
- **Overly broad retention regex**: A rule matching `.*` with "keep last 10" applied to a repository containing both `pr-*` and `v1.*` tags will evict `v1.0.0` as soon as 10 PRs are pushed. Always separate `pr-*` / `dev-*` retention rules from release tag rules—or publish PR builds to a dedicated `previews/` repository namespace.
- **Broken multi-arch child manifest cleanup**: Deleting a parent OCI Image Index without deleting its unreferenced architecture manifests (or vice versa, deleting a child manifest while the parent index remains) leaves partial, unpullable images. Use registry-native retention engines (Harbor Tag Retention, ECR Lifecycle Policies) that understand OCI Index references.

For the underlying infrastructure required to host, scale, and replicate these registries yourself, see [Self-Hosted Registry Architecture](04-self-hosted-registry.md).
