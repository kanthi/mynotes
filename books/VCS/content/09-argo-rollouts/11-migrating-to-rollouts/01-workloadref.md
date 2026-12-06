---
title: Migration and workloadRef
---

# Migration and workloadRef

Using `spec.workloadRef`, an existing `Deployment` continues to act as the source of truth for the container spec, environment variables, volumes, and labels, while a companion `Rollout` takes over Pod scheduling and progressive delivery.

## Baseline Deployment and Service

Assume an existing `checkout-api` service managed by a standard `Deployment`:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: checkout-api
  namespace: production
spec:
  replicas: 4
  selector:
    matchLabels:
      app: checkout-api
  template:
    metadata:
      labels:
        app: checkout-api
    spec:
      containers:
        - name: api
          image: ghcr.io/example/checkout-api:1.12.0
          ports:
            - containerPort: 8080
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8080
---
apiVersion: v1
kind: Service
metadata:
  name: checkout-api
  namespace: production
spec:
  selector:
    app: checkout-api
  ports:
    - port: 80
      targetPort: 8080
```

## Adding the Companion Rollout

Create a `Rollout` in the same namespace with `spec.workloadRef` pointing to `checkout-api`. Omit `spec.template` and `spec.selector` so the controller derives them from the `Deployment`.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: checkout-api
  namespace: production
spec:
  replicas: 4
  workloadRef:
    apiVersion: apps/v1
    kind: Deployment
    name: checkout-api
    scaleDown: onsuccess
  strategy:
    canary:
      steps:
        - setWeight: 25
        - pause: {duration: 2m}
        - setWeight: 50
        - pause: {duration: 2m}
```

Apply the `Rollout` and watch the handoff:

```bash
kubectl apply -f checkout-rollout.yaml
kubectl argo rollouts get rollout checkout-api -n production --watch
```

With `scaleDown: onsuccess`:

1. The `Rollout` creates its initial `ReplicaSet` with 4 Pods and waits for all 4 to pass readiness probes.
2. During this bootstrap phase, the `Deployment` still runs its 4 Pods, so the `Service` serves traffic across 8 healthy Pods with zero drop in capacity.
3. Once the `Rollout` enters `Healthy`, the controller patches `deployment/checkout-api` to `spec.replicas: 0`.

> [!TIP]
> Use `scaleDown: progressively` instead of `onsuccess` if your cluster cannot tolerate `2x` Pods during the initial cutover or if the service holds per-Pod database connection pools near the database `max_connections` limit.

## Configuring Argo CD `ignoreDifferences`

When Argo CD manages the `Deployment` with automated sync and `selfHeal: true`, scaling the `Deployment` to `0` triggers an immediate `OutOfSync` state unless Argo CD ignores `/spec/replicas` on `Deployment` resources.

Configure this in the Argo CD `Application` manifest:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: checkout-api
  namespace: argocd
spec:
  ignoreDifferences:
    - group: apps
      kind: Deployment
      name: checkout-api
      jsonPointers:
        - /spec/replicas
```

> [!WARNING]
> If `Deployment` also has a `HorizontalPodAutoscaler` (`autoscaling/v2`) targeting `kind: Deployment`, the HPA will scale the `Deployment` back above `0` after `scaleDown` completes. Update the HPA's `spec.scaleTargetRef` to `kind: Rollout`, `apiVersion: argoproj.io/v1alpha1`, `name: checkout-api` before or alongside applying the `Rollout`.

## Updating the Application After Migration

After the `Deployment` is scaled to `0`, future releases still update `deployment.spec.template.spec.containers[0].image` (for example, via Helm `values.yaml` or Kustomize `images:`):

1. GitOps syncs the updated `Deployment` template.
2. Because `deployment.spec.replicas` is `0` (and ignored by Argo CD), the `Deployment` controller creates no Pods.
3. The Argo Rollouts controller detects the template change on the watched `Deployment`, computes a new `rollouts-pod-template-hash`, and executes the `Rollout` canary or blue-green strategy.

## Failure Modes to Watch

- **Helm `Deployment` with `replicas` omitted:** If your Helm chart omits `spec.replicas` (relying on HPA) and you set `scaleDown: onsuccess`, patching `replicas: 0` works, but re-check that Argo CD `RespectIgnoreDifferences=true` is enabled in `syncOptions` so Argo CD does not overwrite `replicas: 0` with `null` during sync.
- **PodDisruptionBudget (`PDB`) starvation:** A `PDB` matching `app: checkout-api` covers both `Deployment` and `Rollout` Pods simultaneously. Ensure `minAvailable` or `maxUnavailable` allows the `Deployment` `ReplicaSet` to scale down cleanly once the `Rollout` Pods are ready.
- **Notification template assumptions:** As noted in [Triggers, Templates, Slack](../10-rollout-notifications/02-triggers-and-slack.md), templates reading `.rollout.spec.template` receive an empty struct when `workloadRef` is used.
