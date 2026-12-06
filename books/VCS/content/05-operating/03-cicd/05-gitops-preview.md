---
title: GitOps Preview
---

# GitOps Preview

Continuous integration stops when an immutable artifact—typically an OCI image referenced by SHA-256 digest—is built, tested, and pushed to a registry. **GitOps** bridges that artifact to running infrastructure by treating a Git repository as the single source of truth for desired cluster state, reconciled continuously by an in-cluster controller such as Argo CD or Flux.

## Push-Based CI vs Pull-Based GitOps

In a traditional push-based deployment, the CI runner holds cluster-admin `kubeconfig` credentials and runs `kubectl apply` or `helm upgrade` directly. That design couples cluster network reachability and elevated RBAC permissions to every CI runner.

In pull-based GitOps, the CI pipeline never touches the Kubernetes API server:

```text
Developer Push ──► CI Pipeline (Build + Test + Push OCI Image)
                        │
                        ▼  (Commits image digest to env repo / PR branch)
                   GitOps Config Repo
                        ▲
                        │  (Pulls & verifies state every 1-3 min or via webhook)
                   In-Cluster Controller (Argo CD / Flux)
                        │
                        ▼
                   Kubernetes API (Reconciles live cluster state)
```

1. **Blast-radius reduction**: CI runners only need write access to the artifact registry and the GitOps configuration repository (via pull requests or protected bot commits), never cluster credentials.
2. **Drift detection**: If an operator manually patches a deployment in production, the GitOps controller detects the divergence against Git and either alerts or self-heals.
3. **Auditable rollbacks**: Rolling back a bad release is a `git revert` on the configuration repository, triggering a deterministic reconciliation.

## Ephemeral Preview Environments per Pull Request

Teams use GitOps controllers to spin up isolated, short-lived preview environments for every open pull request and tear them down automatically on merge or close.

With Argo CD, an **ApplicationSet** using the `pullRequest` generator polls or receives webhooks from the Git forge and stamps out one `Application` per matching PR (typically gated by a label such as `preview` so documentation-only PRs do not allocate cluster resources):

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: web-app-previews
  namespace: argocd
spec:
  goTemplate: true
  generators:
    - pullRequest:
        github:
          owner: acme
          repo: web-app
          labels:
            - preview
        requeueAfterSeconds: 60
  template:
    metadata:
      name: "web-app-pr-{{.number}}"
    spec:
      project: previews
      source:
        repoURL: https://github.com/acme/web-app-gitops.git
        targetRevision: main
        path: charts/web-app
        helm:
          parameters:
            - name: image.tag
              value: "pr-{{.number}}-{{.head_short_sha}}"
            - name: ingress.host
              value: "pr-{{.number}}.preview.acme.internal"
      destination:
        server: https://kubernetes.default.svc
        namespace: "preview-pr-{{.number}}"
      syncPolicy:
        automated:
          prune: true
          selfHeal: true
        syncOptions:
          - CreateNamespace=true
```

When the PR closes or the `preview` label is removed, the ApplicationSet deletes the generated `Application`, and `prune: true` cascades deletion to the preview namespace and its workloads.

> [!TIP]
> Pin preview `Application` resources to a dedicated Argo CD `AppProject` (`project: previews`) that restricts `destinations` to `preview-pr-*` namespaces and denies cluster-scoped resources (`ClusterRole`, `CustomResourceDefinition`, `ValidatingWebhookConfiguration`). A PR should never be able to modify cluster-wide ingress or RBAC.

## The Rendered Manifests Pattern

Running `helm template` or `kustomize build` with external plugins inside the cluster controller introduces two problems: Git diffs in the config repository only show `values.yaml` changes rather than the actual Kubernetes YAML being applied, and controller pods become slow or vulnerable to template-time plugin bugs.

Production GitOps pipelines increasingly adopt the **rendered manifests pattern**:

1. CI renders Helm charts, Kustomize overlays, or Jsonnet/CUE definitions during the pipeline into plain Kubernetes YAML.
2. CI commits the fully expanded manifests to an environment-specific branch or directory (for example, `env/staging` or `env/production`).
3. Argo CD or Flux reads only raw YAML—no Helm binary, no Kustomize plugins, and instant visibility in `git diff` into every RBAC rule, container env var, or resource limit change before merge.

## Artifact Promotion and Image Digests

Promoting a build from `staging` to `production` should never re-run a container build or rely on mutable tags like `:main` or `:latest`. Instead, CI captures the immutable `sha256` digest emitted by the registry (see [Container Registries](../04-packages/01-container-registries.md)) and opens a promotion commit or PR updating the manifest:

```bash
# Resolve immutable digest from CI build output and update Kustomize image pin
DIGEST=$(crane digest "registry.internal/acme/web-app:sha-${GITHUB_SHA::7}")
cd deploy/overlays/staging
kustomize edit set image "registry.internal/acme/web-app=registry.internal/acme/web-app@${DIGEST}"
git commit -am "chore(staging): promote web-app@${DIGEST}"
```

## Common Failure Modes

- **Infinite CI commit loops**: When CI commits updated manifests back to the same repository and branch that triggers CI, every bot commit triggers another pipeline run. Mitigate by separating application source repositories from the GitOps configuration repository, or by filtering triggers with `[skip ci]` and path filters.
- **Orphaned cloud resources on preview deletion**: Deleting a Kubernetes `Namespace` removes `Ingress` and `Service` objects, but external cloud DNS records, TLS certificates, or `PersistentVolume` snapshots may linger if finalizers stall or external-dns loses permissions. Set explicit TTLs on preview storage classes and run periodic cloud-resource reaper jobs.
- **Concurrent merge race conditions**: Two PRs merged seconds apart both try to commit to `env/staging` in the GitOps repo; the second push fails with a non-fast-forward rejection. Serialize GitOps config updates through a merge queue or a retry-with-rebase loop in the promotion step.
- **Namespace deletion hangs on `Terminating`**: Stuck finalizers on custom resources (such as database operators or Istio resources) block `preview-pr-<n>` cleanup, exhausting cluster IP quotas. Monitor namespace age in `Terminating` state and configure operator cleanup hooks.
