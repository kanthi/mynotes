---
title: Push vs. Pull Deployment Models
---

# Push vs. Pull Deployment Models

How changes travel from version control to a running cluster determines your security perimeter, network topology, and drift resilience. Push-based pipelines execute deployment commands from an external CI runner into the target environment, whereas pull-based GitOps places an autonomous reconciliation agent inside the environment to fetch and apply desired state continuously.

![Comparison of push-based CI deployment versus pull-based GitOps reconciliation](../../../images/diagram-vcs-gitops-push-vs-pull.svg)

## The Push Deployment Model

In a push pipeline, the CI server (GitHub Actions, GitLab CI, Jenkins) builds artifacts and then directly invokes `kubectl apply`, `helm upgrade`, or `terraform apply` against the target cluster API.

```yaml
# Example push-based GitHub Actions deployment job
jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Authenticate to cluster
        uses: azure/k8s-set-context@v4
        with:
          kubeconfig: ${{ secrets.PROD_KUBECONFIG }}
      - name: Push manifests to cluster
        run: kubectl apply -k overlays/prod
```

### Architectural Characteristics of Push

- **External credential exposure**: The CI system must hold cluster-admin or broad namespace-scoped credentials (long-lived kubeconfigs, service account tokens, or OIDC trust policies) for every environment it deploys to.
- **Inbound network access**: Production Kubernetes API servers or private VPCs must be reachable from external CI runners, either via public endpoints, VPN tunnels, or self-hosted runners inside the perimeter.
- **Event-driven execution**: Reconciliation happens only when a pipeline runs. If someone modifies a resource manually in the cluster or a deployment partially fails after the CI job exits, the cluster remains in a drifted state until the next pipeline trigger.

## The Pull Reconciliation Model

In a pull-based GitOps architecture, an in-cluster controller—such as Flux (`source-controller` + `kustomize-controller`) or Argo CD—polls or receives webhook notifications from the Git repository or OCI registry, pulls the manifests over outbound HTTPS/SSH, and reconciles them against the local Kubernetes API.

```yaml
# Flux GitRepository + Kustomization pulling state from inside the cluster
apiVersion: source.toolkit.fluxcd.io/v1
kind: GitRepository
metadata:
  name: platform-env
  namespace: flux-system
spec:
  interval: 1m
  url: https://github.com/acme/platform-env
  ref:
    branch: main
  secretRef:
    name: git-read-only-token
---
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: prod-apps
  namespace: flux-system
spec:
  interval: 5m
  path: ./clusters/prod/apps
  prune: true
  sourceRef:
    kind: GitRepository
    name: platform-env
```

### Architectural Characteristics of Pull

- **Zero cluster credentials in CI**: CI runners only need permission to push container images to an OCI registry and open a commit or PR on the environment repository. They never touch Kubernetes API credentials.
- **Outbound-only cluster networking**: The cluster initiates outbound connections to Git and OCI registries. Private clusters inside air-gapped or restricted VPCs do not need to expose their Kubernetes API server to external CI SaaS providers.
- **Continuous self-healing**: Because the controller runs on a loop (for example, every 1–5 minutes), any manual drift or deleted resource is automatically detected and reconciled back to the declared Git state.

> [!IMPORTANT]
> Pull-based GitOps does not eliminate credentials—it inverts their direction. Instead of CI holding write access to production clusters, the cluster holds read-only access (deploy keys, GitHub App installation tokens, or OCI pull credentials) to the environment repository and artifact registry. Compromising a read-only Git token does not grant write access to the cluster.

## Side-by-Side Comparison

| Dimension | Push Model (CI-Driven) | Pull Model (GitOps Controller) |
| :--- | :--- | :--- |
| **Credential Location** | Stored in external CI/CD platform | Cluster-internal; CI has zero cluster access |
| **Cluster API Exposure** | Must be reachable by CI runners | Can remain completely private / outbound-only |
| **Drift Detection** | None between pipeline runs | Continuous on every reconciliation interval |
| **Secret Blast Radius** | Compromised CI leaks cluster-admin access | Compromised CI can only open PRs or push unpromoted images |
| **Multi-Cluster Scaling** | CI pipelines loop over N kubeconfigs | Each cluster pulls its own directory or OCI artifact independently |
| **Feedback Loop** | Immediate exit code in CI job logs | Asynchronous; requires controller status events or notifications |

## Hybrid Patterns in 2025–2026 Production

Modern platforms rarely operate as pure push or pure pull without a bridge between them:

1. **Webhook-accelerated pull**: Rather than waiting for a 5-minute polling interval, the Git provider sends a signed webhook to a Flux `Receiver` or Argo CD webhook endpoint to trigger an immediate pull.
2. **OCI artifact distribution**: CI pushes signed Kustomize or Helm artifacts to an OCI registry (such as GHCR or Harbor) using `flux push artifact`, and in-cluster controllers pull the verified OCI digest rather than cloning raw Git trees. This eliminates Git server load at scale and enables cryptographic signature verification (Cosign/Notation) before reconciliation.
3. **Commit-status feedback**: The in-cluster controller posts reconciliation health back to the Git commit status or Slack/PagerDuty, closing the asynchronous feedback gap that push pipelines solve natively.

## Failure Modes to Watch

### Webhook Delivery Failures in Private Clusters

If you rely exclusively on webhooks to trigger pulls and disable periodic polling, a dropped webhook during a network blip leaves the cluster stale indefinitely. Always keep a fallback polling `interval` (for example, `5m` to `10m`) alongside webhook receivers.

### Over-Privileged GitOps Controllers

A pull controller running with `cluster-admin` across all namespaces creates a single high-value target: anyone who can merge a commit to the environment repository can deploy privileged pods or read cluster secrets. Scope controllers with `serviceAccountName` impersonation per tenant namespace so team repositories can only reconcile resources within their authorized namespaces.

> [!TIP]
> When migrating from a push pipeline to pull-based GitOps, keep CI responsible for building, testing, security scanning, and pushing artifacts, and hand off only the final `kubectl apply` / `helm upgrade` step to the in-cluster reconciler.

## Related Chapters

- [Deploy Faster, Recover Faster](03-benefits.md)
- [Environment Repositories](05-environment-repos.md)
- [Theory: Flux is a Set of Controllers that Watch Git](../02-flux-quickstart/00-theory.md)
