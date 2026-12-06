---
title: Theory
---

# Theory: Diff Algorithms Decide What “Out of Sync” Means

Every Argo CD reconciliation cycle answers a single question: does the live state in Kubernetes match the desired state rendered from Git? Answering that question is harder than running `diff -u` on two YAML files. If the diff algorithm is too naive, Argo CD reports constant false-positive `OutOfSync` drift and triggers destructive self-heal loops; if it is too permissive, real configuration drift goes unnoticed.

## Why Desired State and Live State Never Match Byte-for-Byte

When you submit a 20-line `Deployment` YAML to the Kubernetes API server, the stored object in `etcd` comes back significantly larger and structurally different:

1. **API server defaults:** Kubernetes injects omitted defaults such as `spec.progressDeadlineSeconds: 600`, `spec.revisionHistoryLimit: 10`, `terminationMessagePath: /dev/termination-log`, and `imagePullPolicy: IfNotPresent`.
2. **Mutating admission webhooks:** Service meshes (Istio, Linkerd), secret injectors (Vault), and policy engines (Kyverno) add sidecar containers, volume mounts, and annotations that do not exist in Git.
3. **Controller mutations:** HorizontalPodAutoscalers overwrite `spec.replicas`, Ingress controllers populate `status.loadBalancer`, and Certificate controllers inject `caBundle` into webhooks.
4. **Canonicalization:** Quantities like `1000m` CPU normalize to `1`, `1024Mi` normalizes to `1Gi`, and empty maps or `null` fields are stripped.

Comparing raw Git YAML directly against the live object would mark almost every Kubernetes resource `OutOfSync` immediately after creation.

## How Argo CD Computes a Diff

Argo CD's `argocd-application-controller` supports two primary diff strategies, selected per cluster, globally, or per application:

### Client-Side Three-Way Diff (Legacy Default)

The traditional diff compares three inputs:
- **Desired:** Manifests rendered by `argocd-repo-server`.
- **Live:** The current object fetched from the target cluster's API server.
- **Last Applied:** The `kubectl.kubernetes.io/last-applied-configuration` annotation on the live object.

Argo CD strips fields present in **Live** that were never in **Desired** or **Last Applied** (such as server-side defaults and status), then diffs the normalized **Desired** against the stripped **Live** object. This works well for simple workloads, but breaks down when multiple field managers (Helm hooks, HPA, operators) touch nested lists or when objects exceed the 262 KB annotation limit.

### Server-Side Diff (`ServerSideDiff=true`)

Introduced to pair with Kubernetes Server-Side Apply, `ServerSideDiff=true` sends the rendered **Desired** manifest to the Kubernetes API server with `?dryRun=All&fieldManager=argocd-controller`. The API server runs all OpenAPI schema defaults, type conversions, and mutating webhooks in memory—without persisting to `etcd`—and returns the exact object that would result from applying it. Argo CD then compares that dry-run result against the live object.

Enable Server-Side Diff globally in `argocd-cmd-params-cm`:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: argocd-cmd-params-cm
  namespace: argocd
data:
  controller.diff.server.side: "true"
```

Or per `Application` via annotation:

```yaml
metadata:
  annotations:
    argocd.argoproj.io/compare-options: ServerSideDiff=true,IncludeMutationWebhook=true
```

`IncludeMutationWebhook=true` ensures mutating webhooks are simulated during the dry-run comparison, eliminating false-positive `OutOfSync` states caused by injected sidecars.

## Explicit Exclusions: `ignoreDifferences`

Even with Server-Side Diff, external controllers legitimately own certain live fields—most commonly `spec.replicas` when an HPA is attached, or `webhooks[*].clientConfig.caBundle` managed by `cert-manager`.

Declare explicit exclusions in `spec.ignoreDifferences` on the `Application`:

```yaml
spec:
  ignoreDifferences:
    - group: apps
      kind: Deployment
      name: payments-api
      jsonPointers:
        - /spec/replicas
    - group: admissionregistration.k8s.io
      kind: ValidatingWebhookConfiguration
      jqPathExpressions:
        - .webhooks[]?.clientConfig.caBundle
```

> [!IMPORTANT]
> `spec.ignoreDifferences` only tells Argo CD to ignore those fields during **comparison**. If you also want Argo CD to avoid overwriting `spec.replicas` during a **sync**, you must add `RespectIgnoreDifferences=true` to `spec.syncPolicy.syncOptions` (covered in [Retries and Sync Options](../03-applications-and-sync/04-retries-and-sync-options.md)).

## Common Failure Modes

- **HPA vs. `selfHeal` tug-of-war:** Omitting `/spec/replicas` from `ignoreDifferences` when an HPA scales a Deployment from 2 to 8 pods causes `selfHeal: true` to force replicas back to 2 on every sync cycle.
- **Overly broad `jqPathExpressions`:** Writing `.spec` in `ignoreDifferences` hides real image tag or environment variable drift, defeating GitOps observability. Always scope JSON pointers or `jq` expressions to the exact field owned by the external controller.
- **Dry-run rate limiting under `ServerSideDiff=true`:** Because Server-Side Diff sends a dry-run API request per resource on refresh, large multi-cluster installations should combine `ServerSideDiff=true` with webhook-driven refreshes rather than aggressive polling.
