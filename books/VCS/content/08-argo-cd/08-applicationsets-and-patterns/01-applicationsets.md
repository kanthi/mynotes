---
title: ApplicationSets
---

# ApplicationSets

An `ApplicationSet` replaces repetitive `Application` YAML with a declarative generator-and-template specification. In modern Argo CD deployments, `goTemplate: true` with strict missing-key validation (`missingkey=error`) is the production standard, providing full Go `text/template` and Sprig expressions instead of legacy string substitution.

## Anatomy of a Production ApplicationSet

Every `ApplicationSet` consists of four core sections:

- **`goTemplate` and `goTemplateOptions`**: Enables Go templating and fails reconciliation immediately if a referenced parameter does not exist.
- **`generators`**: One or more generators emitting parameter maps.
- **`template`**: The `Application` metadata and spec rendered for each parameter map.
- **`strategy`** (optional): Controls rollout ordering across generated Applications (for example, `RollingSync`).

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: platform-addons
  namespace: argocd
spec:
  goTemplate: true
  goTemplateOptions: ["missingkey=error"]
  syncPolicy:
    preserveResourcesOnDeletion: true
  generators:
    - list:
        elements:
          - env: staging
            cluster: https://10.10.1.20:6443
            revision: main
          - env: prod
            cluster: https://10.10.2.20:6443
            revision: v1.14.2
  template:
    metadata:
      name: "{{.env}}-ingress"
      labels:
        env: "{{.env}}"
    spec:
      project: platform
      source:
        repoURL: https://github.com/example-org/platform-manifests.git
        targetRevision: "{{.revision}}"
        path: "addons/ingress/overlays/{{.env}}"
      destination:
        server: "{{.cluster}}"
        namespace: ingress-nginx
      syncPolicy:
        automated:
          prune: true
          selfHeal: true
        syncOptions:
          - CreateNamespace=true
          - ServerSideApply=true
```

> [!IMPORTANT]
> Setting `spec.syncPolicy.preserveResourcesOnDeletion: true` detaches workload deletion when an `ApplicationSet` is removed or a generator drops an element. The `Application` CR is removed, but live Kubernetes resources remain intact until manually pruned.

## Core Generators in Practice

### Cluster Generator

The `clusters` generator watches Argo CD cluster `Secret` resources in the `argocd` namespace. By filtering on Kubernetes labels, a single `ApplicationSet` automatically onboards new clusters as soon as they are registered.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: observability-agent
  namespace: argocd
spec:
  goTemplate: true
  goTemplateOptions: ["missingkey=error"]
  generators:
    - clusters:
        selector:
          matchLabels:
            env: production
          matchExpressions:
            - key: region
              operator: In
              values: ["us-east-1", "eu-west-1"]
        values:
          chartVersion: "58.2.1"
  template:
    metadata:
      name: "{{.name}}-otel-collector"
    spec:
      project: observability
      source:
        repoURL: ghcr.io/open-telemetry/opentelemetry-helm-charts
        chart: opentelemetry-collector
        targetRevision: "{{.values.chartVersion}}"
        helm:
          parameters:
            - name: clusterName
              value: "{{.name}}"
      destination:
        server: "{{.server}}"
        namespace: monitoring
      syncPolicy:
        automated:
          prune: true
          selfHeal: true
        syncOptions:
          - CreateNamespace=true
```

Notice that `.name` and `.server` come from the cluster `Secret`, while `.values.chartVersion` comes from the generator's `values` map. You can also reference cluster Secret labels via `{{.metadata.labels.region}}`.

### Git Directory and File Generators

The `git` generator discovers applications directly from repository structure:
- **Directory mode** scans paths matching glob patterns and exposes `{{.path.path}}`, `{{.path.basename}}`, and `{{.path.segments}}`.
- **File mode** reads JSON or YAML configuration files (such as `config.yaml`) and exposes every key inside the file to the template.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: tenant-services
  namespace: argocd
spec:
  goTemplate: true
  goTemplateOptions: ["missingkey=error"]
  generators:
    - git:
        repoURL: https://github.com/example-org/services-config.git
        revision: HEAD
        requeueAfterSeconds: 180
        files:
          - path: "apps/*/config.yaml"
  template:
    metadata:
      name: "{{.appName}}-{{.env}}"
    spec:
      project: "{{.project}}"
      source:
        repoURL: https://github.com/example-org/services-config.git
        targetRevision: HEAD
        path: "{{.path.path}}"
      destination:
        server: "{{.clusterServer}}"
        namespace: "{{.namespace}}"
      syncPolicy:
        automated:
          prune: true
          selfHeal: true
```

If `apps/checkout/config.yaml` contains `appName: checkout`, `env: prod`, `project: commerce`, `clusterServer: https://kubernetes.default.svc`, and `namespace: checkout-prod`, the controller generates `checkout-prod` pointing at `apps/checkout`.

### Matrix and Merge Generators

`matrix` computes the Cartesian product of two generators. `merge` takes a base generator and overrides fields where `mergeKeys` match.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: fleet-microservices
  namespace: argocd
spec:
  goTemplate: true
  goTemplateOptions: ["missingkey=error"]
  generators:
    - matrix:
        generators:
          - git:
              repoURL: https://github.com/example-org/workloads.git
              revision: main
              directories:
                - path: "services/*"
          - merge:
              mergeKeys:
                - name
              generators:
                - clusters:
                    selector:
                      matchLabels:
                        tier: workload
                    values:
                      replicas: "2"
                - list:
                    elements:
                      - name: prod-us-east
                        values:
                          replicas: "6"
  template:
    metadata:
      name: "{{.path.basename}}-{{.name}}"
    spec:
      project: workloads
      source:
        repoURL: https://github.com/example-org/workloads.git
        targetRevision: main
        path: "{{.path.path}}"
        helm:
          parameters:
            - name: replicaCount
              value: "{{.values.replicas}}"
      destination:
        server: "{{.server}}"
        namespace: "{{.path.basename}}"
```

In this configuration, every service under `services/*` is deployed to every cluster labeled `tier: workload`. All clusters default to `replicas: "2"`, while `prod-us-east` overrides `replicas` to `"6"`.

## Progressive Rollouts with RollingSync

Without a rollout strategy, updating an `ApplicationSet` template triggers simultaneous syncs across all generated Applications. `strategy.type: RollingSync` sequences updates into stages based on `matchExpressions` on Application labels, pausing between waves until every Application in the current wave reaches `Healthy` and `Synced`.

```yaml
spec:
  strategy:
    type: RollingSync
    rollingSync:
      steps:
        - matchExpressions:
            - key: env
              operator: In
              values: ["dev"]
        - matchExpressions:
            - key: env
              operator: In
              values: ["staging"]
          maxUpdate: 1
        - matchExpressions:
            - key: env
              operator: In
              values: ["prod"]
          maxUpdate: 20%
```

> [!NOTE]
> When using `RollingSync`, generated Applications must disable `automated` sync (or rely on the ApplicationSet controller to trigger syncs per step), because `automated` sync causes the `Application` controller to sync immediately without waiting for `RollingSync` step gates.

## Controlled Overrides with `ignoreApplicationDifferences`

Sometimes an `ApplicationSet` manages 50 Applications, but one Application needs a temporary hotfix `targetRevision` without altering the template for the other 49. `ignoreApplicationDifferences` prevents the `ApplicationSet` controller from reverting specific JSON paths on generated Applications:

```yaml
spec:
  ignoreApplicationDifferences:
    - jsonPointers:
        - /spec/source/targetRevision
      name: checkout-prod
```

## Verification and Troubleshooting

Inspect generator expansion and template rendering errors directly on the `ApplicationSet` status:

```bash
kubectl get applicationset -n argocd
kubectl describe applicationset fleet-microservices -n argocd
kubectl logs -n argocd deploy/argocd-applicationset-controller --tail=100
```

Common failure modes to check first:
- **`Parameters` or `ApplicationGenerationFromParamsError`**: Usually caused by `missingkey=error` catching a missing key in `config.yaml` or a cluster Secret missing an expected label.
- **Name collisions**: Kubernetes resource names must be lowercase RFC 1123 subdomains (<= 63 chars for labels). Normalize generated names using Sprig functions such as `{{.path.basename | lower | trunc 50}}`.
- **Stale `git` generator state**: Check `requeueAfterSeconds` or verify that Git webhooks reach `argocd-applicationset-controller` on `/api/webhook`.
