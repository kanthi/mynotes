---
title: CD Pipeline with Actions
---

# CD Pipeline with Actions

Continuous delivery in a GitOps architecture separates **artifact production** (Continuous Integration) from **state convergence** (Continuous Deployment). The CI pipeline running in GitHub Actions builds, tests, scans, and signs immutable container images or OCI manifests, then records the resulting cryptographic digest in the environment repository or an OCI registry. The in-cluster GitOps controller (Flux) detects the new desired state and reconciles the cluster. CI never holds `kubeconfig` credentials or cluster-admin permissions.

## Decoupled CI-to-CD Control Flow

A production GitOps pipeline enforces a strict trust boundary between build runners and Kubernetes API servers:

1. **Application Repository (CI)**: Compiles code, builds an OCI image, generates an SBOM, signs the image with Cosign via keyless OIDC, and attests build provenance.
2. **Artifact Promotion**: Updates the immutable `sha256` digest in the environment repository via a Pull Request (or pushes a signed OCI manifest bundle via `flux push artifact`).
3. **Environment Repository (Source of Truth)**: Stores declarative Kustomize or HelmRelease manifests pinned to exact digests.
4. **In-Cluster Reconciliation (CD)**: Flux `source-controller` fetches the updated revision (immediately via webhook or on its polling interval), and `kustomize-controller` or `helm-controller` applies it to the cluster.

> [!IMPORTANT]
> Never reference mutable tags such as `:latest`, `:main`, or `:v1.2` in production GitOps manifests. Always promote immutable `@sha256:...` digests so that a roll-forward or `git revert` guarantees byte-for-byte reproducibility.

## Keyless Registry Auth, Signing, and Provenance

In 2025–2026 production pipelines, static registry passwords and long-lived GPG/Cosign private keys are replaced by short-lived OIDC tokens (`id-token: write`). GitHub Actions exchanges its OIDC JWT for temporary registry credentials (such as GHCR, AWS ECR, or Google Artifact Registry) and a short-lived Fulcio code-signing certificate recorded in the Rekor transparency log.

The following workflow builds a multi-arch container image, signs it with Cosign, generates SLSA build provenance, and opens a promotion Pull Request against the environment repository using a scoped GitHub App token:

```yaml
name: Build, Sign, and Promote
on:
  push:
    branches: [main]

permissions:
  contents: read
  packages: write
  id-token: write
  attestations: write

concurrency:
  group: build-promote-${{ github.ref }}
  cancel-in-progress: false

jobs:
  build-and-sign:
    runs-on: ubuntu-latest
    outputs:
      image_ref: ${{ steps.meta.outputs.image_ref }}
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2

      - name: Log in to GHCR
        uses: docker/login-action@74a5d142397b4f367a81967360b8d7bc3574973c # v3.4.0
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}

      - name: Set up Docker Buildx
        uses: docker/setup-buildx-action@b5ca514318bd6ebac0fb2aedd5d36ec1b5c232a2 # v3.10.0

      - name: Build and push image
        id: build
        uses: docker/build-push-action@14487ce63c7a62a4a324b0b53786d4d81a745485 # v6.16.0
        with:
          context: .
          push: true
          tags: ghcr.io/${{ github.repository }}:${{ github.sha }}

      - name: Install Cosign
        uses: sigstore/cosign-installer@d7d6bc7722e3daa8354c50bcb52f4837da5e9b6a # v3.8.1

      - name: Sign image by digest (keyless OIDC)
        env:
          DIGEST: ${{ steps.build.outputs.digest }}
        run: |
          cosign sign --yes \
            "ghcr.io/${{ github.repository }}@${DIGEST}"

      - name: Generate SLSA provenance attestation
        uses: actions/attest-build-provenance@c074443f1aee8d4aeeae555aebba3282517141b2 # v2.2.3
        with:
          subject-name: ghcr.io/${{ github.repository }}
          subject-digest: ${{ steps.build.outputs.digest }}
          push-to-registry: true

      - name: Export immutable reference
        id: meta
        run: |
          echo "image_ref=ghcr.io/${{ github.repository }}@${{ steps.build.outputs.digest }}" >> "$GITHUB_OUTPUT"

  promote-staging:
    needs: build-and-sign
    runs-on: ubuntu-latest
    steps:
      - name: Mint short-lived GitHub App token
        id: app-token
        uses: actions/create-github-app-token@df432ceedc7162793a195dd1713ff69aefc7379e # v2.0.6
        with:
          app-id: ${{ vars.GITOPS_APP_ID }}
          private-key: ${{ secrets.GITOPS_APP_PRIVATE_KEY }}
          repositories: fleet-infra

      - name: Checkout environment repository
        uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
        with:
          repository: ${{ github.repository_owner }}/fleet-infra
          token: ${{ steps.app-token.outputs.token }}

      - name: Update image digest in staging overlay
        run: |
          cd apps/staging/payments-api
          kustomize edit set image "ghcr.io/${{ github.repository }}=${{ needs.build-and-sign.outputs.image_ref }}"

      - name: Open promotion Pull Request
        uses: peter-evans/create-pull-request@271a8d0340265f705b14b6d65b946b95002f33eb # v7.0.8
        with:
          token: ${{ steps.app-token.outputs.token }}
          commit-message: "chore(staging): promote payments-api to ${{ github.sha }}"
          branch: "promote/payments-api-${{ github.sha }}"
          delete-branch: true
          title: "Promote payments-api (${{ github.sha }})"
          body: |
            Automated promotion from `${{ github.repository }}`.
            - Immutable Digest: `${{ needs.build-and-sign.outputs.image_ref }}`
            - Signed with Cosign OIDC + SLSA Provenance
```

> [!TIP]
> Pin third-party GitHub Actions to full 40-character commit SHAs rather than mutable version tags like `@v4`. Combined with Dependabot or Renovate, this prevents upstream action tag hijacking from compromising your build and signing tokens.

## OCI Artifact Promotion vs. Git PR Promotion

Instead of mutating YAML files inside an environment Git repository on every commit, teams running high-velocity microservices often push rendered Kubernetes manifests directly as signed OCI artifacts using `flux push artifact`:

```bash
# Package and push kustomize-rendered or raw manifests to an OCI registry
flux push artifact oci://ghcr.io/org/manifests/payments-api:$(git rev-parse --short HEAD) \
  --path="./deploy/overlays/staging" \
  --source="$(git config --get remote.origin.url)" \
  --revision="$(git branch --show-current)@sha1:$(git rev-parse HEAD)"

# Sign the manifest artifact with Cosign
cosign sign --yes "ghcr.io/org/manifests/payments-api@$(crane digest ghcr.io/org/manifests/payments-api:$(git rev-parse --short HEAD))"
```

On the cluster side, Flux verifies the Cosign signature on the `OCIRepository` before `kustomize-controller` ever reads the YAML:

```yaml
apiVersion: source.toolkit.fluxcd.io/v1beta2
kind: OCIRepository
metadata:
  name: payments-api
  namespace: flux-system
spec:
  interval: 5m
  url: oci://ghcr.io/org/manifests/payments-api
  ref:
    semver: ">=1.0.0"
  verify:
    provider: cosign
    matchOIDCIdentity:
      - issuer: "^https://token.actions.githubusercontent.com$"
        subject: "^https://github.com/org/payments-api/.github/workflows/release.yml@.*$"
```

| Dimension | Git Promotion PRs | OCI Artifact Promotion (`OCIRepository`) |
| :--- | :--- | :--- |
| Audit Trail | Native `git log` and PR approvals | Registry tags, digests, and Rekor transparency log |
| Rollback Mechanism | `git revert` on environment repo | Update `ref.tag`/`digest` or pin previous SemVer |
| Merge Conflicts | Possible under high commit velocity | Eliminated; each build pushes a new digest |
| Human Approval Gate | Built-in GitHub PR review / CODEOWNERS | GitHub Environment deployment protection rules |

## Accelerating Reconciliation with Flux Webhook Receivers

Polling intervals (typically `1m` to `5m`) introduce unnecessary deployment latency and waste Git/registry API quota. Flux's `notification-controller` exposes a `Receiver` resource that listens for HMAC-SHA256-authenticated webhooks from GitHub, GitLab, or OCI registries and immediately triggers reconciliation on the target `GitRepository` or `OCIRepository`.

```yaml
apiVersion: notification.toolkit.fluxcd.io/v1
kind: Receiver
metadata:
  name: github-fleet-webhook
  namespace: flux-system
spec:
  type: github
  events:
    - "ping"
    - "push"
  secretRef:
    name: webhook-hmac-secret
  resources:
    - apiVersion: source.toolkit.fluxcd.io/v1
      kind: GitRepository
      name: fleet-infra
```

Create the HMAC secret and verify the generated webhook path:

```bash
TOKEN=$(head -c 24 /dev/urandom | base64)
kubectl -n flux-system create secret generic webhook-hmac-secret \
  --from-literal=token="$TOKEN"

kubectl -n flux-system get receiver github-fleet-webhook -o jsonpath='{.status.webhookPath}'
```

Expose the `notification-controller` service through an Ingress or Gateway API `HTTPRoute` with TLS termination, and configure the GitHub repository webhook to target `https://flux-hooks.example.com<webhookPath>` with the shared secret.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Production Mitigation |
| :--- | :--- | :--- |
| Concurrent promotion PR conflicts | Multiple CI runs edit the same `kustomization.yaml` simultaneously | Set `concurrency` groups per environment and use `create-pull-request` with unique branch names per SHA |
| Stale image deployed after rollback | Manifest uses `:latest` or mutable `:prod` tag | Enforce Kyverno/CEL admission policy rejecting images without `@sha256:` digests |
| Broad blast radius from leaked CI token | Personal Access Token (PAT) grants write access across all org repos | Use GitHub App installation tokens scoped strictly to `fleet-infra` with `contents: write` and `pull_requests: write` |
| Missed webhook leaves cluster stale | Network blip or Ingress timeout drops GitHub webhook delivery | Keep `spec.interval: 5m` on `GitRepository`/`OCIRepository` as a self-healing fallback |
| Unverified artifact promoted | Compromised registry tag overwritten out-of-band | Enable `spec.verify.provider: cosign` with `matchOIDCIdentity` on `OCIRepository` and Kyverno image verification |
