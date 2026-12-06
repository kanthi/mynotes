---
title: Canary Migration
---

# Canary Migration

Migrating a live production service from `Deployment` to `Rollout` does not require an all-or-nothing cutover. You can shift traffic progressively between the legacy `Deployment` and the new `Rollout`—or use `workloadRef` with `scaleDown: progressively`—so any misconfigured probe, resource limit, or traffic-routing annotation is caught while most traffic still hits the proven `Deployment` Pods.

## Strategy 1: Progressive Cutover with `workloadRef`

When you want the Rollouts controller to manage the gradual handoff automatically without changing your `Service` or `Ingress` topology, set `scaleDown: progressively` on `workloadRef`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: billing-api
  namespace: production
spec:
  replicas: 10
  workloadRef:
    apiVersion: apps/v1
    kind: Deployment
    name: billing-api
    scaleDown: progressively
  strategy:
    canary:
      steps:
        - setWeight: 10
        - pause: {duration: 5m}
        - setWeight: 50
        - pause: {duration: 5m}
```

During the initial `Rollout` reconciliation, the controller scales `Rollout` Pods up while scaling `deployment/billing-api` down proportionally so total capacity remains close to `10` Pods.

> [!NOTE]
> `scaleDown: progressively` controls Pod count ratios, not weighted ingress routing, during the initial adoption. If you need L7 weighted routing (for example, 5% via Gateway API `HTTPRoute` or Istio `VirtualService`) *between* the old `Deployment` and the new `Rollout`, use Strategy 2 below.

## Strategy 2: Traffic-Weighted Canary Between Deployment and Rollout

When migrating a critical service where you also introduce a traffic router (Gateway API `HTTPRoute`, Istio `VirtualService`, or NGINX Ingress), run the `Deployment` and `Rollout` behind separate `Service`s and shift weight at the router layer:

1. **Keep `Service/billing-v1`** selecting the existing `Deployment` (`app: billing-api, track: legacy`).
2. **Create `Service/billing-v2-canary` and `Service/billing-v2-stable`** for the new `Rollout` (`app: billing-api, track: rollout`).
3. **Shift weights in the router** (`HTTPRoute` or `VirtualService`): `95% -> billing-v1`, `5% -> billing-v2-stable`.
4. **Verify SLOs** (error rate, p99 latency, Pod memory/CPU) on `billing-v2-stable` for 15–30 minutes.
5. **Promote to `100%` `billing-v2-stable`**, wait for connection draining on `billing-v1`, then delete `Deployment/billing-api` and `Service/billing-v1`.

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: billing-api
  namespace: production
spec:
  parentRefs:
    - name: prod-gateway
      namespace: ingress
  rules:
    - backendRefs:
        - name: billing-v1
          port: 80
          weight: 90
        - name: billing-v2-stable
          port: 80
          weight: 10
```

## Validating Traffic Split Readiness Before Full Cutover

Before shifting 100% of traffic to the `Rollout`, verify that:

- **EndpointSlice population matches expectation:** Both `billing-v1` and `billing-v2-stable` have `Ready` endpoints.
- **Rollout controller owns the traffic router cleanly:** Once `billing-v1` is removed and the `Rollout` manages `HTTPRoute` via the Gateway API plugin, confirm the `Rollout` status shows no `TrafficRouting` errors.

```bash
kubectl get endpointslices -n production -l kubernetes.io/service-name=billing-v2-stable
kubectl argo rollouts status billing-api -n production
```

## Failure Modes During Canary Migration

- **Double `HTTPRoute` mutation:** Do not attach Argo Rollouts' `trafficRouting.plugins.argoproj-labs/gatewayAPI` to an `HTTPRoute` while you are still manually editing weights between `billing-v1` and `billing-v2-stable`. Let the `Rollout` take ownership of the `HTTPRoute` only after `billing-v1` is retired, or use a dedicated `Rollout` `HTTPRoute` behind a parent split.
- **Session affinity / sticky cookies:** If the legacy `Service` used `sessionAffinity: ClientIP` or ingress sticky cookies, existing clients may stay pinned to `billing-v1` even after weights shift, masking issues on `billing-v2-stable` until `billing-v1` scales down.
- **Premature `Deployment` deletion:** Deleting `Deployment/billing-api` while `HTTPRoute` still routes `10%` to `billing-v1` produces `503 Service Unavailable` responses for 10% of requests. Always set `billing-v1` weight to `0` and wait for route propagation before deleting the `Deployment`.
