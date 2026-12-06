---
title: 'Project: Multi-Cluster GitOps IDP with Argo CD ApplicationSets & Crossplane'
---

# Project: Multi-Cluster GitOps IDP with Argo CD ApplicationSets & Crossplane

An Internal Developer Platform (IDP) unifies cloud infrastructure provisioning and Kubernetes workload delivery behind self-service declarative APIs. This project implements a hub-and-spoke IDP on a management cluster running **Crossplane** (with Composition Functions) and **Argo CD** (`ApplicationSet` generators and progressive syncs). Platform engineers define golden infrastructure compositions; product teams declare lightweight claims in Git, and both cloud resources and multi-cluster workloads reconcile continuously.

## Hub-and-Spoke Architecture

The management cluster acts as the single control plane:

1. **Crossplane** reconciles `CompositeResourceDefinition` (XRD) claims into cloud infrastructure (EKS/GKE clusters, RDS PostgreSQL instances, S3 buckets, IAM roles) and writes cluster connection secrets to `argocd` namespace in a format Argo CD recognizes.
2. **Argo CD ApplicationSets** watch cluster secrets labeled by environment and region, automatically bootstrapping platform add-ons (Cilium, Cert-Manager, External-Secrets, Prometheus) and deploying application workloads across the fleet.
3. **AppProjects** enforce tenant boundaries so a product team's `ApplicationSet` can only deploy to its assigned namespaces and clusters.

```text
management-cluster
├── crossplane-system/
│   ├── Provider AWS / GCP
│   ├── XRD: XPostgreSQL, XKubernetesCluster
│   └── Composition (function-patch-and-transform + function-go-templating)
└── argocd/
    ├── Secret (cluster-prod-us-east-1, labels: env=prod, tier=platform)
    ├── ApplicationSet: platform-addons (Cluster Generator)
    └── ApplicationSet: tenant-apps (Matrix: Cluster x Git Generator)
```

## Crossplane Composition with Functions

Modern Crossplane (v1.17+ / v2) replaces monolithic patch-and-transform arrays with **Composition Functions** pipelines. Define an XRD for a self-service PostgreSQL database and compose it using `function-patch-and-transform` and `function-auto-ready`:

```yaml
apiVersion: apiextensions.crossplane.io/v1
kind: CompositeResourceDefinition
metadata:
  name: xdatabases.platform.example.com
spec:
  group: platform.example.com
  names:
    kind: XDatabase
    plural: xdatabases
  claimNames:
    kind: Database
    plural: databases
  versions:
    - name: v1alpha1
      served: true
      referenceable: true
      schema:
        openAPIV3Schema:
          type: object
          properties:
            spec:
              type: object
              required: [engineVersion, storageGB, tier]
              properties:
                engineVersion:
                  type: string
                  enum: ["16.4", "17.2"]
                storageGB:
                  type: integer
                  minimum: 20
                  maximum: 2000
                tier:
                  type: string
                  enum: [dev, prod]
```

The `Composition` uses `mode: Pipeline` to map the claim into an AWS RDS `Instance` and `SubnetGroup`, automatically marking the composite resource ready once all composed resources report healthy:

```yaml
apiVersion: apiextensions.crossplane.io/v1
kind: Composition
metadata:
  name: aws-postgres-pipeline
spec:
  compositeTypeRef:
    apiVersion: platform.example.com/v1alpha1
    kind: XDatabase
  mode: Pipeline
  pipeline:
    - step: patch-and-transform
      functionRef:
        name: function-patch-and-transform
      input:
        apiVersion: pt.fn.crossplane.io/v1beta1
        kind: Resources
        resources:
          - name: rds-instance
            base:
              apiVersion: rds.aws.upbound.io/v1beta2
              kind: Instance
              spec:
                forProvider:
                  engine: postgres
                  publiclyAccessible: false
                  storageEncrypted: true
                  skipFinalSnapshot: false
            patches:
              - type: FromCompositeFieldPath
                fromFieldPath: spec.engineVersion
                toFieldPath: spec.forProvider.engineVersion
              - type: FromCompositeFieldPath
                fromFieldPath: spec.storageGB
                toFieldPath: spec.forProvider.allocatedStorage
              - type: FromCompositeFieldPath
                fromFieldPath: spec.tier
                toFieldPath: spec.forProvider.instanceClass
                transforms:
                  - type: map
                    map:
                      dev: db.t4g.medium
                      prod: db.r7g.large
    - step: automatically-detect-readiness
      functionRef:
        name: function-auto-ready
```

## Argo CD Cluster Registration and `ApplicationSet` Matrix

When Crossplane provisions a new workload cluster, it writes a Kubernetes `Secret` into the `argocd` namespace with `argocd.argoproj.io/secret-type: cluster` and topology labels (`env: staging`, `region: us-east-1`).

An `ApplicationSet` with a **Matrix Generator** combines the Cluster Generator with a Git File/Directory Generator and rolls out updates using a **Progressive Sync** (`rollingSync`) strategy—staging clusters first, then production regions one at a time:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: core-services-fleet
  namespace: argocd
spec:
  goTemplate: true
  goTemplateOptions: ["missingkey=error"]
  strategy:
    type: RollingSync
    rollingSync:
      steps:
        - matchExpressions:
            - key: env
              operator: In
              values: ["staging"]
        - matchExpressions:
            - key: env
              operator: In
              values: ["prod"]
          maxUpdate: 1
  generators:
    - matrix:
        generators:
          - clusters:
              selector:
                matchLabels:
                  fleet: managed
          - git:
              repoURL: https://github.com/org/platform-apps.git
              revision: main
              directories:
                - path: "services/*"
  template:
    metadata:
      name: "{{.path.basename}}-{{.name}}"
      labels:
        env: "{{.metadata.labels.env}}"
    spec:
      project: platform-core
      source:
        repoURL: https://github.com/org/platform-apps.git
        targetRevision: main
        path: "{{.path.path}}/overlays/{{.metadata.labels.env}}"
      destination:
        server: "{{.server}}"
        namespace: "{{.path.basename}}"
      syncPolicy:
        automated:
          prune: true
          selfHeal: true
        syncOptions:
          - CreateNamespace=true
          - ServerSideApply=true
```

## Tenant Isolation with `AppProject`

Every team receives a dedicated `AppProject` restricting allowed Git repositories, target clusters, and namespace destinations:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata:
  name: team-payments
  namespace: argocd
spec:
  description: "Payments engineering workloads"
  sourceRepos:
    - "https://github.com/org/payments-*"
  destinations:
    - namespace: "payments-*"
      name: "prod-us-*"
    - namespace: "payments-*"
      name: "staging-*"
  clusterResourceWhitelist: []
  namespaceResourceBlacklist:
    - group: ""
      kind: ResourceQuota
```

> [!WARNING]
> Leave `clusterResourceWhitelist` empty for tenant `AppProject`s. Granting cluster-scoped resource creation (such as `ClusterRole` or `ValidatingWebhookConfiguration`) allows a tenant Application to escalate privileges across the entire cluster.

## Verification and Failure Modes

Validate Crossplane compositions offline before committing using the Crossplane CLI `render` command, and verify `ApplicationSet` template expansion with `argocd appset generate`:

```bash
# Render Crossplane composition locally without a live cluster
crossplane render examples/db-claim.yaml composition.yaml functions.yaml

# Preview generated Argo CD Applications before applying
argocd appset generate core-services-fleet.yaml -o yaml
```

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| Accidental fleet-wide deletion | Removing a cluster label or Git directory deletes all generated `Application`s | Set `syncPolicy.preserveResourcesOnDeletion: true` on `ApplicationSet`s for critical stateful workloads |
| Crossplane API throttling | Hundreds of managed resources reconcile simultaneously against AWS/GCP | Configure `--max-reconcile-rate=10` on Provider `DeploymentRuntimeConfig` and use `managementPolicies: ["Observe"]` for shared read-only resources |
| Circular bootstrap deadlock | Argo CD tries to deploy apps to a cluster whose CNI/storage isn't ready | Gate `RollingSync` steps on Argo CD `Application` health checks and deploy CNI/CSI in Wave `-1` |
| Out-of-band console drift | Operator modifies RDS storage in AWS Console; Crossplane reverts it | Restrict cloud IAM write access to the Crossplane Provider role and alert on `Synced=False` events |
