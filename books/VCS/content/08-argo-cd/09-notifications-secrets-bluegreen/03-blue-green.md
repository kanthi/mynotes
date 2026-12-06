---
title: Blue-Green with Argo CD
---

# Blue-Green with Argo CD

A blue-green deployment runs two complete, isolated versions of an application side by side: the live environment serving production traffic (**blue**) and an idle environment running the candidate release (**green**). Traffic shifts from blue to green in a single atomic operation at the routing layer—a Kubernetes `Service` selector, an Ingress backend, or a Gateway API `HTTPRoute` weight—while the previous version remains warm on the cluster for instant rollback.

Argo CD does not include a built-in blue-green traffic controller. Its reconciliation loop is declarative: it compares the desired manifests in Git against live cluster state and applies differences. Implementing blue-green with pure Argo CD therefore requires encoding both slots and the active pointer in Git, or delegating progressive traffic orchestration to a dedicated controller such as Argo Rollouts.

## Native Kubernetes Blue-Green in Git

Without a progressive delivery controller, blue-green in Argo CD relies on two `Deployment` manifests (or a Helm/Kustomize parameterization generating both) and a `Service` whose `spec.selector` points to the active color label.

```yaml
# apps/payments/base/deployments.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: payments-blue
  labels:
    app: payments
    slot: blue
spec:
  replicas: 3
  selector:
    matchLabels:
      app: payments
      slot: blue
  template:
    metadata:
      labels:
        app: payments
        slot: blue
    spec:
      containers:
        - name: payments
          image: ghcr.io/acme/payments:v2.4.0
          ports:
            - containerPort: 8080
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8080
            initialDelaySeconds: 5
            periodSeconds: 5
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: payments-green
  labels:
    app: payments
    slot: green
spec:
  replicas: 3
  selector:
    matchLabels:
      app: payments
      slot: green
  template:
    metadata:
      labels:
        app: payments
        slot: green
    spec:
      containers:
        - name: payments
          image: ghcr.io/acme/payments:v2.5.0
          ports:
            - containerPort: 8080
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8080
            initialDelaySeconds: 5
            periodSeconds: 5
```

Two `Service` objects complete the topology: a production `Service` that routes live user traffic and a preview `Service` fixed to the standby slot for pre-cutover verification.

```yaml
# apps/payments/base/services.yaml
apiVersion: v1
kind: Service
metadata:
  name: payments-live
spec:
  selector:
    app: payments
    slot: blue
  ports:
    - name: http
      port: 80
      targetPort: 8080
---
apiVersion: v1
kind: Service
metadata:
  name: payments-preview
spec:
  selector:
    app: payments
    slot: green
  ports:
    - name: http
      port: 80
      targetPort: 8080
```

### Git-Driven Cutover Workflow

Because Argo CD reconciles Git commits, a native blue-green release is a two-commit (or two-PR) sequence:

1. **Deploy standby**: Update the inactive `Deployment` (`payments-green`) to `v2.5.0` and ensure `payments-preview` targets `slot: green`. Commit and let Argo CD sync.
2. **Verify standby**: Run smoke tests, contract tests, or synthetic checks against `payments-preview.prod.svc.cluster.local`.
3. **Flip active selector**: Update `payments-live` (`spec.selector.slot: green`) and `payments-preview` (`spec.selector.slot: blue`) in Git. Argo CD patches the `Service` endpoints, shifting traffic atomically once `kube-proxy` or the CNI dataplane updates its rules.
4. **Scale down or retain**: Keep `payments-blue` scaled up during the soak window for sub-second rollback (`git revert` on the selector commit), then scale it to `0` replicas to reclaim cluster capacity.

> [!NOTE]
> With Gateway API (`HTTPRoute`), the cutover flips `backendRefs` weights between `payments-blue` (`weight: 100`) and `payments-green` (`weight: 0`) rather than mutating a `Service` selector. Separate `Service` objects per slot avoid EndpointSlice churn during cutover.

## Sync Waves and Pre-Cutover Verification

Argo CD sync waves (`argocd.argoproj.io/sync-wave`) and resource hooks (`PreSync`, `Sync`, `PostSync`) can automate verification inside a single sync operation, though they do not pause indefinitely for manual approval on their own.

```yaml
# apps/payments/base/smoke-test-job.yaml
apiVersion: batch/v1
kind: Job
metadata:
  name: payments-preview-smoke
  annotations:
    argocd.argoproj.io/hook: PreSync
    argocd.argoproj.io/hook-delete-policy: BeforeHookCreation
spec:
  backoffLimit: 1
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: smoke
          image: curlimages/curl:8.11.1
          command:
            - sh
            - -c
            - |
              set -eu
              curl -fsS --max-time 5 http://payments-preview.payments.svc.cluster.local/healthz
              curl -fsS --max-time 5 http://payments-preview.payments.svc.cluster.local/readyz
```

If the `PreSync` hook fails, Argo CD aborts the sync before applying the updated `Service` selector. However, `PreSync` runs *before* any `Sync`-wave manifests in that same commit are applied—meaning the new `green` image must already be running from an earlier commit, or you must place the `Deployment` in wave `0`, the verification `Job` in wave `1`, and the `Service` cutover in wave `2`.

> [!WARNING]
> Putting `Deployment` (wave `0`), smoke `Job` (wave `1`), and `Service` cutover (wave `2`) in a single Git commit creates a subtle failure mode: if wave `1` fails, the `Deployment` in wave `0` is already mutated on the cluster, leaving the `Application` in an `OutOfSync` / `Degraded` state until you revert Git.

## Operational Limitations of Pure Argo CD Blue-Green

Managing two `Deployment` resources in Git works for low-frequency releases or workloads that require strict Git-auditable cutovers, but it breaks down under high deployment velocity:

- **Duplicate resource overhead**: Running 100% capacity on both blue and green doubles CPU and memory reservations unless you explicitly scale the standby slot to `0` between releases, adding extra commits.
- **No automated metric gates**: Argo CD checks Kubernetes resource `Health` (for example, `Deployment` available replicas), not application-level error rates, p99 latency, or business KPIs.
- **No in-flight connection draining awareness**: Flipping a `Service` selector updates `EndpointSlice` objects immediately; long-lived HTTP/2 or gRPC connections may stay pinned to old pods unless clients reconnect or the ingress controller drains gracefully.
- **Git noise**: Every release generates multiple commits (deploy green, flip selector, scale down blue), polluting `git log` and triggering unnecessary CI pipelines if path filters are not configured.

For teams needing automated metric analysis, instant controller-managed rollback without waiting for a Git commit, and single-manifest ergonomics, Argo Rollouts replaces the pair of `Deployment` manifests with a `Rollout` CRD while Argo CD continues to reconcile the `Rollout` spec from Git.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| Cutover routes to unready pods | `Service` selector flipped before `green` pods passed `readinessProbe` | Gate cutover in a separate commit after `Application` reports `Healthy`, or use sync wave `0`/`1`/`2` with `readinessProbe` |
| Stale gRPC connections hit old slot | HTTP/2 / gRPC multiplexes over persistent TCP connections | Configure `maxConnectionAge` on gRPC servers or use L7 proxy routing (`HTTPRoute`) |
| Preview traffic leaks to production | Ingress or NetworkPolicy exposes `payments-preview` externally | Restrict `payments-preview` with `NetworkPolicy` or internal-only Gateway listener |
| Database schema incompatibility | Green `v2.5.0` drops a column still read by Blue `v2.4.0` | Enforce expand-and-contract migrations: additive schema changes first, destructive cleanup after rollback window closes |
| Accidental double-active slots | Manual `kubectl patch` on `Service` selector outside Git | Enable Argo CD `selfHeal: true` so out-of-band selector edits are reverted |
