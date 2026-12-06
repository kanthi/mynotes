---
title: Istio Traffic Management
---

# Istio Traffic Management

Argo Rollouts supports two Istio traffic-splitting patterns: **host-level splitting** (routing between two separate Kubernetes `Service` objects) and **subset-level splitting** (routing to `stable` and `canary` subsets inside a `DestinationRule`). Host-level splitting requires fewer moving parts because the controller only patches `VirtualService` weights while managing the pod selectors of two `Service`s.

## Prerequisites and Mesh Plumbing

For Istio to enforce `VirtualService` weights:

1. The target namespace must have Istio sidecar injection enabled (`istio-injection=enabled`) or use Istio Ambient mode with a waypoint proxy deployed for the namespace.
2. Traffic must enter through an Istio-managed proxy—either an `IngressGateway` / Kubernetes `Gateway` or an in-mesh client pod with a sidecar.
3. The Argo Rollouts controller `ClusterRole` must have `get`, `list`, `watch`, `update`, and `patch` permissions on `virtualservices.networking.istio.io` (included in the default Argo Rollouts install).

## Host-Level Splitting Manifests

In host-level splitting, you define two `Service` objects—`checkout-stable` and `checkout-canary`—and reference both in the `Rollout` under `spec.strategy.canary.stableService` and `canaryService`. Argo Rollouts automatically injects `rollouts-pod-template-hash` into each `Service`'s `spec.selector` so `checkout-stable` only selects stable pods and `checkout-canary` only selects canary pods.

```yaml
apiVersion: v1
kind: Service
metadata:
  name: checkout-stable
  namespace: shop
spec:
  selector:
    app: checkout
  ports:
    - name: http
      port: 80
      targetPort: 8080
---
apiVersion: v1
kind: Service
metadata:
  name: checkout-canary
  namespace: shop
spec:
  selector:
    app: checkout
  ports:
    - name: http
      port: 80
      targetPort: 8080
```

Next, create a `VirtualService` with a named `http` route (`primary`) whose `route` destinations match those two `Service` hosts. Notice that `checkout-stable` starts at `weight: 100` and `checkout-canary` at `weight: 0`:

```yaml
apiVersion: networking.istio.io/v1
kind: VirtualService
metadata:
  name: checkout-vs
  namespace: shop
spec:
  hosts:
    - checkout-stable
    - checkout.example.com
  gateways:
    - mesh
    - istio-system/public-gateway
  http:
    - name: primary
      route:
        - destination:
            host: checkout-stable
            port:
              number: 80
          weight: 100
        - destination:
            host: checkout-canary
            port:
              number: 80
          weight: 0
```

> [!NOTE]
> Including `mesh` in `VirtualService.spec.gateways` ensures east-west (pod-to-pod) calls to `checkout-stable` inside the cluster obey the canary weights, while `istio-system/public-gateway` applies the same split to north-south ingress traffic.

Finally, bind the `Rollout` to `checkout-vs` and its `primary` route:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: checkout
  namespace: shop
spec:
  replicas: 4
  selector:
    matchLabels:
      app: checkout
  template:
    metadata:
      labels:
        app: checkout
    spec:
      containers:
        - name: app
          image: argoproj/rollouts-demo:blue
          ports:
            - containerPort: 8080
  strategy:
    canary:
      stableService: checkout-stable
      canaryService: checkout-canary
      trafficRouting:
        istio:
          virtualService:
            name: checkout-vs
            routes:
              - primary
      steps:
        - setWeight: 5
        - pause:
            duration: 2m
        - setWeight: 25
        - pause: {}
```

## Verifying Weight Convergence

Trigger a canary and watch both the `Rollout` and the `VirtualService`:

```bash
kubectl -n shop argo rollouts set image checkout app=argoproj/rollouts-demo:green
kubectl -n shop get virtualservice checkout-vs -o jsonpath='{.spec.http[0].route}'; echo
```

During `setWeight: 5`, the `VirtualService` updates to `weight: 95` on `checkout-stable` and `weight: 5` on `checkout-canary`, while `checkout` keeps `4` stable pods and `1` canary pod running.

To verify that Envoy proxies actually received the updated xDS route weights, inspect a client sidecar or the ingress gateway with `istioctl`:

```bash
istioctl proxy-config routes deploy/istio-ingressgateway -n istio-system --name http.80 -o json
```

Look for `weightedClusters` in the output showing `checkout-stable.shop.svc.cluster.local` at `95` and `checkout-canary.shop.svc.cluster.local` at `5`.

## Common Istio Integration Failures

### Route Name Mismatch

If `trafficRouting.istio.virtualService.routes` specifies `- primary`, the `VirtualService` must have `http[].name: primary`. If `name` is omitted or misspelled in the `VirtualService`, the `Rollout` transitions to `Degraded` with `VirtualServiceRouteNotFound`.

### Multiple `http` Match Blocks

If your `VirtualService` has separate `http` blocks (for example, `header-match` for internal QA and `primary` for general users), list every route name that Argo Rollouts should update under `routes`. Any `http` block not listed in `routes` keeps its static weights untouched.

### GitOps Overwriting `VirtualService` Weights

When Argo CD manages `checkout-vs`, its Git manifest says `weight: 100` / `weight: 0`. During a canary, Argo Rollouts mutates those weights to `95` / `5`, which Argo CD flags as `OutOfSync` and reverts if auto-sync is enabled. Configure `ignoreDifferences` on the Argo CD `Application` for `networking.istio.io/VirtualService` JSON pointers `/spec/http/0/route/0/weight` and `/spec/http/0/route/1/weight` (or use `jqPathExpressions: ['.spec.http[].route[].weight']`).

### Missing `mesh` Gateway

Omitting `mesh` from `VirtualService.spec.gateways` when `gateways` is non-empty restricts the `VirtualService` exclusively to the named ingress gateway. East-west callers inside the cluster will bypass the canary split and hit `checkout-stable` at `100%` regardless of `setWeight`.
