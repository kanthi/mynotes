---
title: Where Argo CD Came From
---

# Where Argo CD Came From

Argo CD emerged from real operational pain at Intuit following its 2018 acquisition of Applatix, a startup building Kubernetes-native workflow engines. As Intuit migrated hundreds of microservices onto Kubernetes across dozens of clusters, traditional CI/CD pipelines—built on Jenkins and scripted `kubectl apply` steps—began failing in predictable ways.

## Why Push-Based CI Pipelines Broke at Scale

Before Argo CD, continuous delivery meant giving a CI runner (Jenkins, CircleCI, GitLab Runner) cluster-admin `kubeconfig` credentials and running imperative shell scripts at the end of a build:

```bash
# Legacy push-based CD anti-pattern inside a CI job
helm upgrade --install orders-api ./charts/orders-api \
  --namespace prod-orders \
  --set image.tag="${GIT_SHA}" \
  --wait
```

At small scale, this worked. Across 50+ clusters and hundreds of teams, four structural problems appeared:

1. **Credential Sprawl**: Every CI system needed network reachability and privileged credentials (`cluster-admin` or broad RBAC) for every production Kubernetes API server. Compromising a build plugin meant compromising production clusters.
2. **No Drift Visibility**: Once the CI job exited, the CI tool had no idea whether the pods actually became healthy, whether someone ran `kubectl patch` during an incident, or whether a deleted ConfigMap broke the service.
3. **Partial Failure Blindness**: If a CI runner timed out halfway through applying 15 manifests, the cluster was left in a half-deployed state with no automated convergence.
4. **Tightly Coupled CI and CD**: Retrying a failed deployment meant re-running the entire build pipeline or manually invoking `kubectl` from a laptop.

## Separation of Concerns: CI Builds, CD Reconciles

Argo CD split delivery into two cleanly bounded domains:

| Responsibility | Tooling | Output |
| :--- | :--- | :--- |
| **Continuous Integration (CI)** | GitHub Actions, GitLab CI, Tekton, Argo Workflows | Tested, signed container images (`@sha256:...`) + PR/commit updating the Git config repo |
| **Continuous Delivery (CD)** | Argo CD (running *inside* Kubernetes) | Pulls manifests from Git/OCI, renders Helm/Kustomize, reconciles target clusters |

Because Argo CD runs inside the Kubernetes control plane (or a dedicated management cluster) and **pulls** desired state from Git, CI runners never need `kubeconfig` access to production. They only need permission to push container images to a registry and open or merge commits in the GitOps repository.

> [!IMPORTANT]
> Argo CD does not build container images, run unit tests, or replace CI. Treating Argo CD as a build runner blurs security boundaries and breaks declarative reproducibility.

## The Argo Ecosystem (2025–2026)

Accepted into the CNCF in 2020 and promoted to **CNCF Graduated** status in December 2022, the Argo project now consists of four decoupled, composable controllers:

- **Argo Workflows**: Container-native DAG workflow engine for CI, ML pipelines, and batch jobs.
- **Argo CD**: Declarative GitOps continuous delivery controller for Kubernetes applications.
- **Argo Rollouts**: Progressive delivery controller providing canary, blue-green, and metric-driven automated rollbacks.
- **Argo Events**: Event-driven dependency manager triggering workflows or webhooks from Kafka, S3, Git, and SQS.

In 2025–2026 production architectures (Argo CD v2.13+ / v3.0), Argo CD also integrates **OCI-backed Helm charts and Kustomize bundles**, **Server-Side Apply** by default for large CRDs, and **ApplicationSet** generators for multi-cluster fleet management.

## Failure Modes When Migrating from Push CD

Teams adopting Argo CD from legacy push pipelines commonly hit two transitional failure modes:

- **Dual-Writer Conflicts**: Leaving the old Jenkins `kubectl apply` job active while onboarding Argo CD causes both systems to overwrite each other's annotations and labels. Decommission push-deploy steps before enabling Argo CD `automated` sync.
- **Monolithic App-of-Apps Blast Radius**: Converting a giant legacy deploy script into a single Argo CD `Application` pointing at hundreds of unrelated namespaces creates slow diffs and coarse RBAC. Split workloads by team, lifecycle, and failure domain using `AppProject` boundaries.
