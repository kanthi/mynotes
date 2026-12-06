---
title: Diff Algorithms
---

# Diff Algorithms

Argo CD determines whether an `Application` is `Synced` or `OutOfSync` by comparing the **desired state** (manifests rendered by the `repo-server` from Git, Helm, or Kustomize) against the **live state** (objects fetched from the target Kubernetes API server and cached by the `application-controller`). Because Kubernetes mutates objects on admission—injecting defaults, status subresources, service account tokens, and controller-managed fields—a naive byte-for-byte or raw JSON comparison would report permanent drift on every resource.

Argo CD solves this with a normalized diff pipeline that supports both client-side structural diffing and **Server-Side Diff (SSD)**, paired with fine-grained `ignoreDifferences` rules.

## How the Diff Pipeline Works

Before comparing fields, the `application-controller` normalizes both the desired and live manifests:

1. **Strip cluster-owned metadata:** Fields such as `metadata.uid`, `metadata.resourceVersion`, `metadata.generation`, `metadata.creationTimestamp`, `metadata.managedFields`, and the entire `status` subresource are excluded from comparison.
2. **Apply resource-specific normalizers:** Built-in normalizers handle known Kubernetes quirks, such as normalizing empty maps/slices vs `nil`, ignoring `Service.spec.clusterIP` when omitted in Git, or ignoring `Secret.data` mutations when appropriate.
3. **Apply `ignoreDifferences` rules:** Any user-defined `jsonPointers`, `jqPathExpressions`, or `managedFieldsManagers` exclusions are stripped from both sides before the diff engine runs.
4. **Compute the structural diff:** Depending on configuration, Argo CD executes either the **legacy client-side diff** or **Server-Side Diff**.

```text
Git Manifests ──► repo-server (render) ──► Normalize ──┐
                                                       ├──► Diff Engine ──► Synced / OutOfSync
Live Cluster  ──► controller (cache)   ──► Normalize ──┘
```

## Client-Side Diff vs. Server-Side Diff

### Client-Side Diff (Legacy Default)

By default, Argo CD performs a **two-way / three-way structural diff** in memory inside the `application-controller`:

- **Two-way diff:** Compares the desired manifest directly against the live object. Any field present in the desired manifest must match the live object; extra fields present only in the live object (such as defaulted fields) are ignored unless they conflict with a desired field.
- **Three-way diff (when `last-applied-configuration` exists):** If the live object carries the `kubectl.kubernetes.io/last-applied-configuration` annotation, Argo CD uses it to detect fields that were previously managed in Git and subsequently removed from Git, ensuring those deletions are surfaced as `OutOfSync`.

Client-side diffing breaks down when **mutating admission webhooks**, **CRD defaulting**, or **Server-Side Apply (`ServerSideApply=true`)** are in play:

- If a mutating webhook (for example, Istio sidecar injection, Kyverno, or a cloud provider storage mutator) modifies a field that *is* specified in Git—or if a CRD schema adds nested defaults inside a list item—client-side diffing has no visibility into what the API server would actually produce upon admission.
- When `ServerSideApply=true` is enabled on an `Application`, `kubectl.kubernetes.io/last-applied-configuration` is no longer written, making three-way client-side diffing unable to track field ownership accurately.

### Server-Side Diff (SSD)

**Server-Side Diff** delegates the prediction of the post-admission object to the Kubernetes API server itself. Instead of guessing how webhooks and OpenAPI schema defaults will transform a manifest, Argo CD sends a `ServerSideApply` **dry-run** (`?dryRun=All&fieldManager=argocd-controller`) request to the target cluster's API server.

The API server runs authentication, authorization, mutating webhooks, validating webhooks, and schema defaulting without persisting anything to etcd, returning the exact **predicted live object**. Argo CD then diffs the current live object against that predicted live object.

> [!IMPORTANT]
> Server-Side Diff requires Kubernetes API server support for dry-run Server-Side Apply (standard in all supported Kubernetes versions) and ensures that `OutOfSync` reflects *actual* cluster divergence rather than webhook or defaulting artifacts.

You can enable Server-Side Diff globally in the `argocd-cmd-params-cm` ConfigMap or per `Application` via an annotation:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: argocd-cmd-params-cm
  namespace: argocd
data:
  controller.diff.server.side: "true"
```

Or per `Application` using the `argocd.argoproj.io/compare-options` annotation:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: payments-api
  namespace: argocd
  annotations:
    argocd.argoproj.io/compare-options: ServerSideDiff=true
spec:
  syncPolicy:
    syncOptions:
      - ServerSideApply=true
```

> [!TIP]
> Always pair `ServerSideApply=true` with `ServerSideDiff=true`. Using client-side diffing with Server-Side Apply leads to false `OutOfSync` states when field ownership transfers from `kubectl` to `argocd-controller` or when mutating webhooks alter applied fields.

## Ignoring Expected Drift with `ignoreDifferences`

Even with Server-Side Diff, external controllers legitimately mutate fields after an object is persisted. Common examples include:

- **HorizontalPodAutoscaler (HPA)** or **KEDA** updating `spec.replicas` on a `Deployment`.
- **cert-manager** or **External Secrets Operator** injecting `caBundle` into a `MutatingWebhookConfiguration` or `CustomResourceDefinition`.
- **Service meshes** or **LoadBalancer controllers** annotating `Service` objects.

Argo CD provides `spec.ignoreDifferences` on the `Application` manifest with three matching mechanisms:

### 1. `jsonPointers` (RFC 6901)

Exact path matching using JSON Pointer syntax (where `/` in key names is escaped as `~1` and `~` as `~0`):

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: checkout-service
  namespace: argocd
spec:
  ignoreDifferences:
    - group: apps
      kind: Deployment
      name: checkout-api
      jsonPointers:
        - /spec/replicas
    - group: admissionregistration.k8s.io
      kind: MutatingWebhookConfiguration
      jqPathExpressions:
        - .webhooks[]?.clientConfig.caBundle
```

### 2. `jqPathExpressions`

When fields live inside arrays of unknown length or index (such as webhook entries, containers, or volume mounts), `jqPathExpressions` evaluate a jq filter against both desired and live objects:

```yaml
ignoreDifferences:
  - group: apps
    kind: Deployment
    jqPathExpressions:
      - .spec.template.spec.containers[].resources
      - .spec.template.metadata.annotations."kubectl.kubernetes.io/restartedAt"
```

### 3. `managedFieldsManagers`

Instead of listing individual paths, you can tell Argo CD to ignore *any* field owned by a specific Kubernetes Server-Side Apply `fieldManager` (found in `metadata.managedFields[].manager`):

```yaml
ignoreDifferences:
  - group: apps
    kind: Deployment
    managedFieldsManagers:
      - kube-controller-manager
      - cluster-autoscaler
```

To inspect which managers own fields on a live resource, query `managedFields`:

```bash
kubectl get deployment checkout-api -n prod -o jsonpath='{.metadata.managedFields[*].manager}'
```

### Global Overrides in `argocd-cm`

For cluster-wide policies—such as ignoring `caBundle` on every `ValidatingWebhookConfiguration` across all applications—configure `resource.customizations.ignoreDifferences` in `argocd-cm`:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: argocd-cm
  namespace: argocd
data:
  resource.customizations.ignoreDifferences.admissionregistration.k8s.io_ValidatingWebhookConfiguration: |
    jqPathExpressions:
    - '.webhooks[]?.clientConfig.caBundle'
  resource.customizations.ignoreDifferences.all: |
    managedFieldsManagers:
    - kube-controller-manager
```

## The `RespectIgnoreDifferences` Trap

By default, `ignoreDifferences` only affects **comparison** (`Synced` vs `OutOfSync`), **not** what Argo CD sends during a sync operation. If you ignore `/spec/replicas` because an HPA manages it, and another field in the `Deployment` (such as the container image) changes in Git, Argo CD will apply the entire manifest from Git—including `spec.replicas: 2`—overwriting the HPA's scaled replica count (for example, `18`) back down to `2` during the deploy.

To prevent Argo CD from overwriting ignored fields during sync, add `RespectIgnoreDifferences=true` to `spec.syncPolicy.syncOptions`:

```yaml
spec:
  ignoreDifferences:
    - group: apps
      kind: Deployment
      jsonPointers:
        - /spec/replicas
  syncPolicy:
    syncOptions:
      - RespectIgnoreDifferences=true
```

With `RespectIgnoreDifferences=true`, Argo CD patches the desired manifest with the live values of the ignored fields right before applying it to the cluster.

> [!WARNING]
> If you omit `spec.replicas` from your Git `Deployment` manifest entirely when an HPA is attached, you do not need `ignoreDifferences` at all—both client-side diff and Server-Side Apply will leave the HPA-managed `spec.replicas` untouched.

## Diagnosing Diff Failures

When an application remains stuck in `OutOfSync` after a successful sync, inspect the exact diff Argo CD sees rather than guessing:

```bash
# View the exact normalized diff for an application
argocd app diff payments-api

# Include the live vs. predicted/desired JSON side-by-side
argocd app manifests payments-api --source live > /tmp/live.yaml
argocd app manifests payments-api --source git > /tmp/git.yaml
```

Common failure modes and their resolutions:

| Symptom | Root Cause | Resolution |
| :--- | :--- | :--- |
| `OutOfSync` immediately after sync on webhook-injected fields | Mutating webhook alters fields present in Git; client-side diff cannot predict it | Enable `ServerSideDiff=true` |
| `OutOfSync` on `spec.replicas` after HPA scales | `spec.replicas` is hardcoded in Git | Remove `spec.replicas` from Git, or add `ignoreDifferences` + `RespectIgnoreDifferences=true` |
| `OutOfSync` on `ServiceAccount` or `Secret` annotations | External controller adds annotations or tokens | Exclude via `jqPathExpressions` or `managedFieldsManagers` |
| `ServerSideDiff=true` causes API server throttling | Dry-run SSA requests hit the API server on every refresh for large apps | Increase `controller.status.processors` cautiously, use webhooks instead of short polling, and cache effectively |
| `argocd app diff` shows `nil` vs `{}` or `0` vs `"0"` | Type mismatch in YAML (e.g., string `"8080"` vs integer `8080`, or empty map `{}`) | Fix the manifest type in Git to match the OpenAPI schema |

## Additional Resources

- [Cluster Registration](01-cluster-registration.md)
- [Polling vs Webhooks](02-polling-vs-webhooks.md)
- [Application Health](04-application-health.md)
