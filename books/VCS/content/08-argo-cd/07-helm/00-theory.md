---
title: Theory
---

# Theory: Helm is a Function from Chart+Values to YAML

Argo CD does not run `helm install` or `helm upgrade`. Instead, its `repo-server` component runs `helm template` to render a chart and its values into plain Kubernetes YAML manifests, then hands those manifests to the `application-controller` for GitOps diffing and `kubectl apply` reconciliation.

```text
(Chart + Values + Release Name + Namespace)
        │
        ▼  helm template (inside argocd-repo-server)
Plain Kubernetes YAML Manifests
        │
        ▼  Argo CD diff + prune + sync waves + health checks
Live Cluster State (no Helm release Secret)
```

Because Argo CD uses Helm strictly as a template renderer—not as a release manager—several core Helm behaviors change fundamentally:

- **No Helm release Secrets:** Argo CD does not create `sh.helm.release.v1.*` Secrets in the target namespace. Running `helm list` in the cluster returns nothing for Argo CD-managed applications.
- **Argo CD owns state and rollback:** Drift detection, pruning deleted resources, and rolling back to a previous Git commit are performed by Argo CD against Git history, not by `helm rollback`.
- **Hooks are translated:** Helm hook annotations (`helm.sh/hook`) are mapped to Argo CD sync phase and wave annotations at render time, with specific edge cases around `helm.sh/hook-delete-policy` and `post-rollback`.

## Implications for Determinism and Purity

Treating Helm as a pure function `f(chart, values) -> YAML` requires deterministic chart templates. If a template calls non-deterministic Sprig functions such as `randAlphaNum` or `now`, or relies on Helm's `lookup` function (which `helm template` disables by default because `repo-server` has no cluster API credentials), Argo CD's comparison loop behaves unpredictably:

- **Random values on every poll:** Every `repo-server` manifest generation produces a new Secret or annotation, keeping the application permanently `OutOfSync`.
- **Disabled `lookup` calls:** Charts that rely on `lookup` to preserve existing TLS Secrets or discover cluster API versions return empty maps under `helm template`, causing Argo CD to overwrite or omit resources unless you pass explicit values or use `ignoreDifferences`.

> [!IMPORTANT]
> Never store `helm template` side-effect assumptions in a chart. Any value that must remain stable across reconciliations (TLS keys, generated passwords, webhook CA bundles) should be managed by an external operator (such as `cert-manager` or External Secrets Operator) or committed deterministically in Git rather than generated inside Helm templates.

## The `repo-server` Bottleneck

All Helm rendering (`helm template`, dependency builds, and chart caching) executes inside `argocd-repo-server` pods. A slow chart with unpinned remote dependencies or large subcharts consumes CPU and memory in `repo-server`, delaying manifest generation for every application on the Argo CD instance. In production, vendor chart dependencies (`Chart.lock` + `charts/*.tgz`) or pull pre-packaged OCI charts rather than running `helm dependency update` dynamically on every sync.
