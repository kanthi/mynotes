---
title: Active and Preview Services
---

# Active and Preview Services

A Blue-Green `Rollout` requires at least an `activeService` and, in almost every production setup, a `previewService`. Argo Rollouts owns the `rollouts-pod-template-hash` key inside both services' `spec.selector` maps, shifting traffic without modifying pod labels or recreating `Service` objects.

## Service Manifests and Rollout Wiring

Both `Service` objects start with the base application selector (such as `app: billing-api`). Do not hardcode `rollouts-pod-template-hash` in your Git manifests—the Argo Rollouts controller injects and rotates that key automatically.

```yaml
apiVersion: v1
kind: Service
metadata:
  name: billing-api-active
  namespace: production
spec:
  selector:
    app: billing-api
  ports:
    - name: http
      port: 80
      targetPort: 8080
---
apiVersion: v1
kind: Service
metadata:
  name: billing-api-preview
  namespace: production
spec:
  selector:
    app: billing-api
  ports:
    - name: http
      port: 80
      targetPort: 8080
```

Reference both services under `spec.strategy.blueGreen` in the `Rollout`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: billing-api
  namespace: production
spec:
  replicas: 6
  revisionHistoryLimit: 4
  selector:
    matchLabels:
      app: billing-api
  template:
    metadata:
      labels:
        app: billing-api
    spec:
      containers:
        - name: billing-api
          image: ghcr.io/acme/billing-api:v1.8.0
          ports:
            - containerPort: 8080
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8080
            initialDelaySeconds: 5
            periodSeconds: 5
          resources:
            requests:
              cpu: 200m
              memory: 256Mi
  strategy:
    blueGreen:
      activeService: billing-api-active
      previewService: billing-api-preview
      previewReplicaCount: 2
      autoPromotionEnabled: false
      scaleDownDelaySeconds: 300
```

Key fields in `spec.strategy.blueGreen`:

- **`activeService`** (required): Receives production traffic from your Ingress, Gateway API `HTTPRoute`, or internal callers.
- **`previewService`** (optional, strongly recommended): Points exclusively to the new `ReplicaSet` while the rollout is paused or running pre-promotion checks.
- **`previewReplicaCount`** (optional): Runs a smaller pod count (here, `2` instead of `6`) on the preview `ReplicaSet` while paused. Once promoted, Argo Rollouts scales the preview `ReplicaSet` up to `spec.replicas` (`6`) *before* switching `activeService` so production never cuts over to an under-provisioned stack.
- **`autoPromotionEnabled: false`**: Pauses the rollout indefinitely after the preview stack is ready and `prePromotionAnalysis` succeeds, waiting for an explicit `promote` command.
- **`scaleDownDelaySeconds: 300`**: Keeps the previous active `ReplicaSet` running for 5 minutes after cutover to enable instantaneous rollback.

## Inspecting Selector Mutations Live

Trigger a rollout by updating the image and watch how the `rollouts-pod-template-hash` selector changes on each `Service`:

```bash
# Update the Rollout image
kubectl argo rollouts set image billing-api billing-api=ghcr.io/acme/billing-api:v1.9.0 -n production

# Watch the rollout pause at the preview stage
kubectl argo rollouts get rollout billing-api -n production --watch
```

While the rollout is paused before promotion, inspect both `Service` selectors:

```bash
kubectl get svc billing-api-active -n production -o jsonpath='{.spec.selector}{"\n"}'
kubectl get svc billing-api-preview -n production -o jsonpath='{.spec.selector}{"\n"}'
```

Output shows different `rollouts-pod-template-hash` values:

```text
{"app":"billing-api","rollouts-pod-template-hash":"7c9f5b8d4"}
{"app":"billing-api","rollouts-pod-template-hash":"64b8d9c7f2"}
```

Verify the preview stack directly before promoting by port-forwarding to `billing-api-preview` or routing an internal Ingress/Gateway hostname to it:

```bash
kubectl port-forward -n production svc/billing-api-preview 8080:80
curl -s http://localhost:8080/version
```

> [!TIP]
> Expose `previewService` through an internal-only Ingress or Gateway API `HTTPRoute` (for example, `billing-api-preview.internal.example.com`) so CI smoke tests and QA engineers can validate the new revision without `kubectl` access.

## Failure Modes and GitOps Drift

### Argo CD Reports `OutOfSync` on `Service` Selectors

Because Argo Rollouts mutates `spec.selector.rollouts-pod-template-hash` on `activeService` and `previewService` at runtime, GitOps controllers (such as Argo CD) compare the live `Service` against the Git manifest (which omits `rollouts-pod-template-hash`) and mark the `Service` as `OutOfSync`. Applying a sync strips `rollouts-pod-template-hash` and causes the `Service` to load-balance across *both* Blue and Green pods simultaneously.

Configure `ignoreDifferences` on the Argo CD `Application` for `Service` selectors managed by Argo Rollouts:

```yaml
spec:
  ignoreDifferences:
    - group: ""
      kind: Service
      jqPathExpressions:
        - .spec.selector["rollouts-pod-template-hash"]
```

### Sharing Selectors with External Deployments

Never point `activeService` or `previewService` at a selector label shared by a separate `Deployment` or `StatefulSet`. If another workload carries `app: billing-api` without `rollouts-pod-template-hash`, it will be excluded once Argo Rollouts injects the hash—or worse, if the hash is ever stripped, traffic will leak to the unrelated workload.

### `previewReplicaCount` Starvation Under Load Tests

If you run a high-concurrency load test against `previewService` while `previewReplicaCount: 1`, the single preview pod will saturate and fail latency checks even though production runs 10 replicas. Either omit `previewReplicaCount` so the preview stack runs at full `spec.replicas`, or size `previewReplicaCount` proportionally to your synthetic load generator.

With `activeService` and `previewService` separated, the next step is automating validation gates using [Promotion Analysis](02-promotion-analysis.md).
