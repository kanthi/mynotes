---
title: End-to-End Architecture
---

# End-to-End Architecture

Progressive delivery couples source control, GitOps reconciliation, Kubernetes workload management, traffic routing, and automated metric verification into a single closed-loop control system. Every deployment flows through four distinct control planes—Git, Argo CD, Argo Rollouts, and the traffic/telemetry layer—where each layer owns a narrow set of Kubernetes resources and delegates downstream state transitions to the next layer.

## End-to-End Control Loop

When an engineer merges a pull request that updates a container image tag in Git, four independent reconciliation loops execute in sequence:

1. **GitOps Reconciliation (Argo CD):** The Argo CD `Application` controller detects the new Git commit (via webhook or polling), renders the Helm chart or Kustomize overlay, and applies the updated `Rollout` manifest to the cluster. Argo CD's responsibility ends once the `Rollout` spec in `etcd` matches Git.
2. **Workload Reconciliation (Argo Rollouts):** The Argo Rollouts controller watches the `Rollout` resource. Detecting a change in `spec.template`, it creates a new canary `ReplicaSet` while keeping the existing stable `ReplicaSet` intact.
3. **Traffic Shaping (Gateway API / Service Mesh / Ingress):** As the `Rollout` steps through `spec.strategy.canary.steps`, the controller mutates the traffic router (for example, adjusting weights on a Kubernetes Gateway API `HTTPRoute` or an Istio `VirtualService`) to shift a controlled percentage of requests to the canary `ReplicaSet`.
4. **Metric Verification (AnalysisRun):** At designated steps or continuously in the background, the controller instantiates an `AnalysisRun` from an `AnalysisTemplate`. The `AnalysisRun` queries Prometheus (or another metric provider) and returns `Successful`, `Failed`, or `Inconclusive`.

```text
Git Commit (new image tag)
   │
   ▼  (Argo CD syncs Rollout spec)
Rollout Controller
   ├──► Pod State Machine: creates Canary ReplicaSet alongside Stable ReplicaSet
   ├──► Traffic State Machine: mutates HTTPRoute / VirtualService weights
   └──► Verification State Machine: creates AnalysisRun ──► Prometheus Query
                                                              │
              ┌───────────────────────────────────────────────┴──────────────────┐
              ▼ (Metrics pass)                                                   ▼ (Metrics fail)
   Advance steps -> 100% weight -> Promote Canary to Stable           Abort -> 0% canary weight -> Scale down Canary RS
```

> [!IMPORTANT]
> Argo CD does not manage individual canary weights or `ReplicaSet` scaling. If Argo CD attempts to reconcile fields mutated by the Rollouts controller (such as `HTTPRoute` backend weights), both controllers will fight over the same resource.

## Three Independent State Machines

Treating a `Rollout` as a single monolithic state transition obscures why rollouts pause, degrade, or hang. Internally, the Argo Rollouts controller coordinates three separate state machines:

### 1. Pod Lifecycle State Machine

Unlike a standard Kubernetes `Deployment`, a `Rollout` directly owns `ReplicaSet`s and tracks two hashes in `.status`:
- `status.stableRS`: The pod template hash of the known-good revision.
- `status.currentPodHash`: The pod template hash of the newest desired revision.

During an update, the controller keeps `stableRS` at full capacity (unless `maxUnavailable` or `setCanaryScale` reduces it) and scales up the new `ReplicaSet`. Once the canary completes all steps and passes analysis, `status.stableRS` is updated to match `status.currentPodHash`. Old `ReplicaSet`s are retained for `scaleDownDelaySeconds` (default `30s`) before scaling to zero so that traffic routers and kube-proxy endpoint tables finish draining in-flight connections.

### 2. Traffic Routing State Machine

When traffic routing is configured (such as Gateway API via `argo-rollouts-gatewayapi-plugin` or Istio `VirtualService`), pod count and traffic weight are decoupled:
- **Without traffic routing:** A `setWeight: 20` step forces the controller to approximate 20% traffic by scaling the canary `ReplicaSet` to 20% of total replicas.
- **With traffic routing:** The controller sets exact weights on the router's `backendRefs` (for example, `weight: 80` on `svc-stable` and `weight: 20` on `svc-canary`) while `setCanaryScale` or `dynamicStableScale` independently controls how many canary pods run.

### 3. Verification State Machine

An `AnalysisTemplate` defines *what* to measure; an `AnalysisRun` is the immutable execution instance bound to a specific rollout revision. Each `metric` inside the template evaluates on an `interval` up to `count` times (or indefinitely for background analysis) and enforces:
- `successCondition`: CEL/expr predicate that must evaluate to `true` (e.g., `result[0] <= 0.01`).
- `failureLimit`: Number of failed measurements before the `AnalysisRun` transitions to `Failed` and triggers an automatic rollback.
- `inconclusiveLimit`: Number of `Inconclusive` measurements (for example, `NaN` or missing data) before halting.
- `consecutiveErrorLimit`: Number of provider transport errors (e.g., Prometheus HTTP 503) tolerated before aborting.

## Production Canary Specification

The following manifests illustrate a 2025-2026 production pattern using Kubernetes Gateway API (`HTTPRoute`) for traffic splitting, Prometheus for golden-signal verification, and an inline/background `AnalysisTemplate`.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: http-golden-signals
  namespace: payments
spec:
  args:
    - name: service-name
    - name: canary-hash
  metrics:
    - name: error-rate-5xx
      interval: 30s
      failureLimit: 2
      inconclusiveLimit: 3
      successCondition: result[0] <= 0.01
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc:9090
          query: |
            sum(rate(http_requests_total{service="{{args.service-name}}",pod_template_hash="{{args.canary-hash}}",status=~"5.."}[2m]))
            /
            clamp_min(sum(rate(http_requests_total{service="{{args.service-name}}",pod_template_hash="{{args.canary-hash}}"}[2m])), 1)
    - name: latency-p99-seconds
      interval: 30s
      failureLimit: 2
      inconclusiveLimit: 3
      successCondition: result[0] <= 0.250
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc:9090
          query: |
            histogram_quantile(0.99,
              sum by (le) (
                rate(http_request_duration_seconds_bucket{service="{{args.service-name}}",pod_template_hash="{{args.canary-hash}}"}[2m])
              )
            )
```

> [!TIP]
> Wrapping the denominator in `clamp_min(..., 1)` prevents division by zero (`NaN`) during low-traffic windows. Without `clamp_min` or `or vector(0)`, Prometheus returns an empty vector or `NaN`, causing the `AnalysisRun` to become `Inconclusive` and stall the rollout.

Attach the template to a `Rollout` using `trafficRouting.plugins` for Gateway API:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: checkout-api
  namespace: payments
spec:
  replicas: 6
  revisionHistoryLimit: 3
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
          image: ghcr.io/acme/checkout-api:v2.4.1
          ports:
            - containerPort: 8080
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8080
            periodSeconds: 5
  strategy:
    canary:
      canaryService: checkout-api-canary
      stableService: checkout-api-stable
      scaleDownDelaySeconds: 30
      abortScaleDownDelaySeconds: 30
      trafficRouting:
        plugins:
          argoproj-labs/gatewayAPI:
            httpRoute: checkout-api-route
            namespace: payments
      analysis:
        templates:
          - templateName: http-golden-signals
        startingStep: 1
        args:
          - name: service-name
            value: checkout-api-canary
          - name: canary-hash
            valueFrom:
              podTemplateHashValue: Latest
      steps:
        - setWeight: 10
        - pause: { duration: 2m }
        - setWeight: 30
        - pause: { duration: 5m }
        - setWeight: 60
        - pause: {}
```

## Observing Live Transitions

Inspect the combined state of pods, traffic weights, and analysis runs using the `kubectl argo rollouts` plugin:

```bash
# Watch live step progression, ReplicaSet revisions, and AnalysisRun status
kubectl argo rollouts get rollout checkout-api -n payments --watch

# Inspect the exact HTTPRoute weights mutated by the controller
kubectl get httproute checkout-api-route -n payments -o jsonpath='{.spec.rules[0].backendRefs}' | jq .

# Promote past the indefinite pause step after verifying metrics
kubectl argo rollouts promote checkout-api -n payments

# Trigger an immediate rollback if an anomaly is observed
kubectl argo rollouts abort checkout-api -n payments
```

When `abort` runs (either manually or via a failed `AnalysisRun`), the controller immediately resets the `HTTPRoute` canary weight to `0` and stable weight to `100`, marks the `Rollout` condition `Progressing=False` (`RolloutAborted`), and waits `abortScaleDownDelaySeconds` before scaling down the bad `ReplicaSet`. The `Rollout` remains in `Degraded` state until a new revision is committed to Git and synced by Argo CD, preventing Argo CD from re-promoting the broken image.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Symptom | Mitigation |
| :--- | :--- | :--- | :--- |
| **Controller weight tug-of-war** | Argo CD `selfHeal: true` overwrites `HTTPRoute` or `VirtualService` weights set by Rollouts. | Traffic snaps back to 100/0 every 3 minutes; `Application` oscillates between `Synced` and `OutOfSync`. | Add `ignoreDifferences` in the Argo CD `Application` for `/spec/rules/*/backendRefs/*/weight` (Gateway API) or `/spec/http/*/route/*/weight` (Istio). |
| **Dropped connections on scale-down** | `scaleDownDelaySeconds` is shorter than Envoy/kube-proxy endpoint propagation and graceful shutdown. | Intermittent HTTP 502/503 errors immediately after promotion or abort. | Set `scaleDownDelaySeconds: 30` (or higher for long-lived connections) and configure `terminationGracePeriodSeconds` with a `preStop` sleep hook. |
| **False-positive `AnalysisRun` aborts** | `histogram_quantile` returns `NaN` when canary receives zero requests during a low-traffic period. | Rollout aborts with `Inconclusive` or `Failed` despite zero errors. | Gate latency queries or increase `inconclusiveLimit`, and ensure readiness probes plus minimum traffic volume before `startingStep`. |
| **Stuck `Progressing` after aborted sync** | Engineer reverts Git commit, but `Rollout` spec still differs only in image tag ordering or paused state. | `Rollout` stays `Degraded` even after `git revert`. | Verify `kubectl argo rollouts status` and confirm Argo CD synced the reverted pod template hash; Rollouts automatically clears `Aborted` when `spec.template` changes to a new or stable hash. |
