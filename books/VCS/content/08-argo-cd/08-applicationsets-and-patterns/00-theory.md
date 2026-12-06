---
title: Theory
---

# Theory: ApplicationSets are Generators of Applications

An Argo CD `Application` binds one source (a Git repository, Helm chart, or OCI artifact at a specific revision and path) to one destination (a cluster API server and namespace). That 1:1 binding is ideal for a single service in a single environment, because reconciliation, health, diffing, and RBAC all map cleanly to one Kubernetes custom resource.

When an organization scales to dozens of clusters, hundreds of microservices, or ephemeral pull-request environments, authoring and maintaining individual `Application` manifests by hand breaks down. Copy-pasted YAML drifts across environments, onboarding a new cluster requires editing dozens of files, and deleting a microservice leaves stale `Application` definitions behind.

The `ApplicationSet` controller solves this by acting as a **parameterized factory for `Application` resources**. Rather than reconciling workloads directly, an `ApplicationSet` evaluates one or more *generators* to produce a list of key-value parameter maps, renders an `Application` *template* for each parameter map, and reconciles the resulting `Application` objects in the Argo CD namespace.

## Separation of Responsibilities

Argo CD splits fleet-scale automation across two independent controllers:

1. **`argocd-applicationset-controller`**: Watches `ApplicationSet` custom resources, queries generator sources (Kubernetes cluster Secrets, Git repositories, SCM pull-request APIs, or static lists), renders `Application` manifests, and creates, updates, or deletes `Application` CRs.
2. **`argocd-application-controller`**: Watches `Application` custom resources (whether created manually or by an `ApplicationSet`), pulls desired state via `argocd-repo-server`, compares it against live cluster state, and syncs Kubernetes resources.

```text
+-------------------+       evaluates        +------------------------+
|  ApplicationSet   | ---------------------> |  Generators            |
|  (Factory Spec)   |                        |  (Git, Clusters, PRs)  |
+-------------------+                        +------------------------+
          |                                              |
          | renders template per parameter set           | parameter maps
          v                                              v
+---------------------------------------------------------------------+
|                argocd-applicationset-controller                     |
+---------------------------------------------------------------------+
          | creates / updates / deletes (via ownerReferences)
          v
+-------------------+     +-------------------+     +-------------------+
|  Application A    |     |  Application B    |     |  Application C    |
+-------------------+     +-------------------+     +-------------------+
          |                         |                         |
          +-------------------------+-------------------------+
                                    |
                                    v
              argocd-application-controller reconciles workloads
```

Because the `ApplicationSet` controller only manages `Application` CRs, it never talks directly to target workload clusters' application namespaces. All cluster sync permissions, `AppProject` boundaries, and sync waves remain enforced by the `Application` controller.

## The Reconciliation Loop of an ApplicationSet

Every reconciliation cycle of `argocd-applicationset-controller` follows five deterministic steps:

1. **Generator evaluation**: Each configured generator runs and emits a list of parameter maps (for example, `{"cluster": "prod-eu", "server": "https://10.0.1.5:6443", "env": "prod"}`). Composite generators (`matrix` and `merge`) combine or overlay outputs from child generators.
2. **Template rendering**: For each parameter map, the controller substitutes values into `spec.template` (and applies any `spec.templatePatch` overrides). With `spec.goTemplate: true`, Go's `text/template` engine and Sprig functions evaluate the template.
3. **Ownership stamping**: Each rendered `Application` receives an `ownerReferences` entry pointing back to the parent `ApplicationSet` (unless `preserveResourcesOnDeletion` alters cleanup behavior).
4. **Policy-gated mutation**: The controller compares the desired `Application` spec against existing `Application` objects owned by that `ApplicationSet` and applies changes according to `spec.syncPolicy.applicationsSync`:
   - `create-only`: Creates new `Application` CRs, never updates or deletes existing ones.
   - `create-update`: Creates and updates `Application` CRs, never deletes them when a generator stops emitting their parameters.
   - `create-delete`: Creates and deletes `Application` CRs, never updates existing ones.
   - `sync` (the default): Full lifecycle management—creates, updates, and deletes `Application` CRs to match generator output.
5. **Cascading cleanup**: When an `Application` is deleted by the controller (and carries `resources-finalizer.argocd.argoproj.io`), the `Application` controller prunes all Kubernetes workloads managed by that `Application` before removing the `Application` CR.

> [!CAUTION]
> Because `sync` is the default `applicationsSync` policy and `ownerReferences` link every generated `Application` to the `ApplicationSet`, deleting an `ApplicationSet`—or having a generator temporarily return an empty list—can cascade-delete every generated `Application` and all of their cluster workloads.

## Generator Categories and Data Flow

Generators fall into three operational categories based on where truth originates:

| Category | Generators | Source of Truth | Refresh Mechanism |
| :--- | :--- | :--- | :--- |
| Static / Explicit | `list` | Inline YAML in `ApplicationSet` | Kubernetes watch on `ApplicationSet` |
| Cluster-Driven | `clusters` | Argo CD cluster `Secret`s | Kubernetes watch on `Secret`s |
| Repository / SCM-Driven | `git`, `pullRequest`, `scmProvider` | Git tree or Git provider API | Polling (`requeueAfterSeconds`) + webhooks |
| Extensible / Composite | `plugin`, `matrix`, `merge`, `clusterDecisionResource` | Custom HTTP service or child generators | Child refresh + `requeueAfterSeconds` |

Composite generators do not fetch external state themselves:
- **`matrix`** computes the Cartesian product of two child generators (for example, *every* service directory in Git deployed to *every* cluster matching a label).
- **`merge`** takes a base generator and overlays matching entries from subsequent generators using `mergeKeys`, enabling environment-specific overrides without duplicating templates.

## Failure Modes and Blast Radius

Understanding where `ApplicationSet` fails in production prevents fleet-wide outages:

1. **Transient empty generator output**: If a `git` or `scmProvider` generator encounters a misconfigured filter or a bug in a custom `plugin` generator that returns `[]` instead of an error, `applicationsSync: sync` interprets the empty list as "delete all generated Applications." Mitigation: set `spec.syncPolicy.preserveResourcesOnDeletion: true` for production workloads, or restrict `applicationsSync: create-update` and handle decommissioning explicitly.
2. **SCM API rate-limiting**: `pullRequest` and `scmProvider` generators query GitHub/GitLab APIs on `requeueAfterSeconds` intervals (default 30 minutes). Without a GitHub App installation token and webhook triggers, large organizations exhaust API quotas and stall PR environment creation.
3. **Missing template keys**: Legacy fast-template mode (`goTemplate: false`) silently leaves unresolved `{{foo}}` strings or produces malformed resource names. Always enable `goTemplate: true` with `goTemplateOptions: ["missingkey=error"]` so missing parameters fail loudly in controller status instead of deploying broken manifests.
4. **Cartesian explosion in `matrix` generators**: Combining 50 clusters with 100 services generates 5,000 `Application` objects in a single namespace, saturating `argocd-application-controller` memory and `argocd-repo-server` concurrency if sharding and `controller.status.processors` are not tuned.
5. **Unintended template drift**: Editing a generated `Application` directly via `kubectl` or the Argo CD UI is immediately overwritten on the next `ApplicationSet` reconciliation unless `spec.ignoreApplicationDifferences` explicitly exempts those fields.
