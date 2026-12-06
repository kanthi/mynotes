---
title: Subsets and Weighted Traffic
---

# Subsets and Weighted Traffic

Instead of maintaining two Kubernetes `Service` objects (`stable` and `canary`), Istio subset-level splitting uses a **single** `Service` paired with an Istio `DestinationRule`. The Argo Rollouts controller updates the `DestinationRule` subsets with the active `rollouts-pod-template-hash` labels while patching the `VirtualService` weights.

## How Subset-Level Splitting Works

1. A single `Service` (`orders`) selects all pods with `app: orders` (both stable and canary revisions).
2. A `DestinationRule` defines two subsets—`stable` and `canary`—whose `labels` are dynamically managed by Argo Rollouts.
3. A `VirtualService` splits traffic between `subset: stable` and `subset: canary` on the `orders` host.

When a new canary revision starts, the controller patches `DestinationRule.spec.subsets` so `stable` matches `rollouts-pod-template-hash: <old-hash>` and `canary` matches `rollouts-pod-template-hash: <new-hash>`, then updates the `VirtualService` weights.

## Runnable Subset-Based Manifests

First, create the single `Service` and the `DestinationRule`. You can include connection-pool, TLS, or outlier-detection policies in `trafficPolicy`—Argo Rollouts preserves `trafficPolicy` and only mutates `subsets[].labels`.

```yaml
apiVersion: v1
kind: Service
metadata:
  name: orders
  namespace: shop
spec:
  selector:
    app: orders
  ports:
    - name: http
      port: 80
      targetPort: 8080
---
apiVersion: networking.istio.io/v1
kind: DestinationRule
metadata:
  name: orders-dr
  namespace: shop
spec:
  host: orders
  trafficPolicy:
    connectionPool:
      http:
        http1MaxPendingRequests: 100
        maxRequestsPerConnection: 10
  subsets:
    - name: stable
      labels:
        app: orders
    - name: canary
      labels:
        app: orders
```

Next, define the `VirtualService` referencing the `stable` and `canary` subsets:

```yaml
apiVersion: networking.istio.io/v1
kind: VirtualService
metadata:
  name: orders-vs
  namespace: shop
spec:
  hosts:
    - orders
  gateways:
    - mesh
  http:
    - name: primary
      route:
        - destination:
            host: orders
            subset: stable
          weight: 100
        - destination:
            host: orders
            subset: canary
          weight: 0
```

Finally, configure `trafficRouting.istio.destinationRule` alongside `virtualService` in the `Rollout`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: orders
  namespace: shop
spec:
  replicas: 4
  selector:
    matchLabels:
      app: orders
  template:
    metadata:
      labels:
        app: orders
    spec:
      containers:
        - name: app
          image: argoproj/rollouts-demo:blue
          ports:
            - containerPort: 8080
  strategy:
    canary:
      trafficRouting:
        istio:
          virtualService:
            name: orders-vs
            routes:
              - primary
          destinationRule:
            name: orders-dr
            canarySubsetName: canary
            stableSubsetName: stable
      steps:
        - setWeight: 10
        - pause:
            duration: 2m
        - setWeight: 50
        - pause: {}
```

Notice that `stableService` and `canaryService` are **omitted** in this configuration because subset routing uses the single `orders` `Service`.

## Inspecting Subset Mutations

During an active canary, inspect `orders-dr` to verify that Argo Rollouts injected `rollouts-pod-template-hash` into both subsets:

```bash
kubectl -n shop get destinationrule orders-dr -o yaml
```

```yaml
spec:
  host: orders
  subsets:
  - labels:
      app: orders
      rollouts-pod-template-hash: 5c8d4f6a91
    name: stable
  - labels:
      app: orders
      rollouts-pod-template-hash: 7b6f9d8c4b
    name: canary
```

When the canary completes and promotes to `stable`, the controller updates the `stable` subset's `rollouts-pod-template-hash` to `7b6f9d8c4b` and resets `VirtualService` weights to `100` / `0`.

## Host-Level vs Subset-Level Trade-offs

| Dimension | Host-Level (`stableService` + `canaryService`) | Subset-Level (`DestinationRule`) |
| :--- | :--- | :--- |
| **Kubernetes Services** | Two `Service` objects and two `EndpointSlice` sets. | One `Service` object and one `EndpointSlice` set. |
| **Istio CRDs mutated** | `VirtualService` only. | `VirtualService` and `DestinationRule`. |
| **GitOps `ignoreDifferences`** | Ignore `VirtualService` route weights only. | Ignore both `VirtualService` weights and `DestinationRule` `subsets[].labels`. |
| **Istio Ambient compatibility** | Works cleanly with Gateway API / `Service`-based waypoints. | Designed for Envoy sidecar / classic `DestinationRule` subset routing. |

## Failure Modes

### GitOps Reverting `DestinationRule` Subsets

If Argo CD syncs `orders-dr` without ignoring `/spec/subsets`, Argo CD strips `rollouts-pod-template-hash` from the `stable` and `canary` subsets mid-rollout. Both subsets then match **all** pods (`app: orders`), silently turning a `10%` canary into a `50%` (or replica-weighted) split. Always configure `ignoreDifferences` for `networking.istio.io/DestinationRule` on `/spec/subsets` when using subset routing under GitOps.

### `503 No Healthy Upstream` (`UH`) During Transitions

If `VirtualService` sends non-zero weight to `subset: canary` while the `canary` subset has zero `Ready` endpoints (for example, if a user manually patches weights or `abortScaleDownDelaySeconds` scales pods down before weights reset), Envoy returns `503 UH`. Argo Rollouts prevents this by waiting for canary pod readiness before increasing `VirtualService` weight and resetting `VirtualService` weight to `0` before scaling canary pods down on `abort`.

### Subset Name Mismatch

The strings in `destinationRule.canarySubsetName` and `destinationRule.stableSubsetName` must match both `DestinationRule.spec.subsets[].name` and `VirtualService.spec.http[].route[].destination.subset`. A typo causes `DestinationRuleSubsetNotFound` and puts the `Rollout` into `Degraded`.
