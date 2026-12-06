---
title: Larger Environments
---

# Larger Environments

Scaling progressive delivery from a single cluster and a handful of services to an enterprise fleet introduces four new constraints: cross-cluster blast-radius isolation, high-replica HPA coordination, multi-tenant governance, and controller API throughput. Production platforms solve these constraints by layering cluster-level progression in Argo CD over pod-level progression in Argo Rollouts.

## Multi-Cluster Progressive Sync with ApplicationSet

A single-cluster canary protects against bad code, but it cannot protect against a bad cluster-wide configuration, regional ingress failure, or secret rotation issue. In multi-cluster environments, Argo CD `ApplicationSet` orchestrates cluster-by-cluster rollouts using the `RollingSync` strategy before Argo Rollouts executes pod-level traffic shifting inside each cluster.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: checkout-api-fleet
  namespace: argocd
spec:
  goTemplate: true
  goTemplateOptions: ["missingkey=error"]
  strategy:
    type: RollingSync
    rollingSync:
      steps:
        - matchExpressions:
            - key: env
              operator: In
              values: ["canary"]
          maxUpdate: 1
        - matchExpressions:
            - key: env
              operator: In
              values: ["prod-us"]
          maxUpdate: 50%
        - matchExpressions:
            - key: env
              operator: In
              values: ["prod-eu"]
          maxUpdate: 100%
  generators:
    - clusters:
        selector:
          matchLabels:
            workload-tier: payments
  template:
    metadata:
      name: "checkout-api-{{.name}}"
      labels:
        env: "{{index .metadata.labels \"env\"}}"
    spec:
      project: payments
      source:
        repoURL: https://github.com/acme/platform-gitops.git
        targetRevision: main
        path: "apps/checkout-api/overlays/{{.name}}"
      destination:
        server: "{{.server}}"
        namespace: payments
      syncPolicy:
        automated:
          prune: true
          selfHeal: true
```

In this topology, Argo CD waits for the `Rollout` in the `canary` cluster to reach `Healthy` (meaning its internal canary steps and `AnalysisRun`s succeeded) before updating `prod-us` or `prod-eu`. If the `canary` cluster's `Rollout` enters `Degraded`, `ApplicationSet` halts progression across the remaining fleet automatically.

> [!WARNING]
> Ensure Argo CD custom health checks for `argoproj.io/Rollout` are active (included by default in modern Argo CD versions). If a `Rollout` reports `Healthy` while paused indefinitely, `RollingSync` will prematurely advance to the next cluster tier.

## High-Replica Services and HPA Decoupling

For services running 50 to 500 pods under a `HorizontalPodAutoscaler` (HPA), naive canary scaling creates two failure modes:
- **Canary starvation:** Scaling a canary `ReplicaSet` proportionally to `setWeight: 5` on a 100-pod service leaves 5 canary pods serving 5% of traffic, which works, but on a 10-pod service `5%` rounds to 1 pod—creating a single point of failure for canary traffic.
- **HPA thrashing:** If the HPA targets the `Rollout` while `dynamicStableScale` is disabled, adding canary pods increases total CPU capacity, causing the HPA to scale *down* the stable `ReplicaSet` mid-rollout. If the rollout aborts, the remaining stable pods face an immediate capacity deficit.

Use `setCanaryScale` to decouple replica count from traffic weight, and `dynamicStableScale: true` only when cluster capacity is strictly bounded and traffic routing is active:

```yaml
spec:
  strategy:
    canary:
      dynamicStableScale: false
      trafficRouting:
        plugins:
          argoproj-labs/gatewayAPI:
            httpRoute: checkout-api-route
            namespace: payments
      steps:
        # Spin up 4 canary pods with 0% production weight for header-based dogfooding
        - setCanaryScale:
            replicas: 4
        - setHeaderRoute:
            name: internal-qa
            match:
              - headerName: X-Canary-Opt-In
                headerValue:
                  exact: "true"
        - pause: { duration: 5m }
        # Shift 5% of live traffic while keeping 4 canary pods (decoupled from weight)
        - setWeight: 5
        - pause: { duration: 10m }
        # Return replica scaling to match traffic weight for the remainder of the rollout
        - setCanaryScale:
            matchTrafficWeight: true
        - setWeight: 50
        - pause: { duration: 10m }
```

To prevent HPA interference during a rollout, target the HPA at the `Rollout` only when using `matchTrafficWeight: true` or keep `minReplicas` high enough that aborting never under-provisions the stable `ReplicaSet`.

## Multi-Tenant Governance and ClusterAnalysisTemplate

In large organizations, individual application teams should not author raw PromQL queries for SLO enforcement. Platform teams standardize golden-signal checks using `ClusterAnalysisTemplate`, while application teams reference them by name and pass only service-specific arguments:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ClusterAnalysisTemplate
metadata:
  name: platform-slo-gate
spec:
  args:
    - name: namespace
    - name: service
  metrics:
    - name: availability-slo
      interval: 1m
      failureLimit: 1
      successCondition: result[0] >= 0.995
      provider:
        prometheus:
          address: http://thanos-querier.monitoring.svc:9090
          query: |
            1 - (
              sum(rate(http_requests_total{namespace="{{args.namespace}}",service="{{args.service}}",status=~"5.."}[3m]))
              /
              clamp_min(sum(rate(http_requests_total{namespace="{{args.namespace}}",service="{{args.service}}"}[3m])), 1)
            )
```

Application teams reference the cluster-scoped template with `clusterScope: true`:

```yaml
analysis:
  templates:
    - templateName: platform-slo-gate
      clusterScope: true
  args:
    - name: namespace
      valueFrom:
        fieldRef:
          fieldPath: metadata.namespace
    - name: service
      value: checkout-api-canary
```

### RBAC Isolation

When running a single cluster-wide Argo Rollouts controller across dozens of teams:
- Grant app teams `get`, `list`, `watch` on `Rollout`, `AnalysisRun`, and `Experiment`, plus `patch` on `rollouts/status` (or restrict manual promotions to CI/GitOps service accounts).
- Restrict `ClusterAnalysisTemplate` write permissions exclusively to the platform engineering role so teams cannot weaken SLO thresholds.
- For strict blast-radius isolation (such as PCI or regulated namespaces), deploy a dedicated namespace-scoped controller using `--namespaced` and `--instance-id <tenant>` so each `Rollout` carries `argo-rollouts.argoproj.io/managed-by: <tenant>`.

## GitOps Auditability and State Drift

Running `kubectl argo rollouts promote` mutates live cluster state (`status.pauseConditions`) without creating a Git commit. In regulated environments:
- **Short-lived pauses (`pause: { duration: 10m }`):** Safe for automated progressive delivery because Git remains the sole trigger and the rollout completes deterministically.
- **Manual approval gates (`pause: {}`):** Pair manual promotions with Argo Rollouts Notifications (`on-rollout-paused`, `on-rollout-completed`, `on-rollout-aborted`) writing immutable audit events to Slack, PagerDuty, or an external SIEM webhook.
- **Git-backed promotion:** For teams requiring a Git commit per stage, replace `pause: {}` across environments with separate GitOps promotions (for example, Kustomize overlay updates in `dev` -> `staging` -> `prod` via automated PRs).

## Controller Scale and Operational Limits

As a cluster grows beyond hundreds of `Rollout` objects, the controller's Kubernetes API watch cache and Prometheus query fan-out become bottlenecks. Tune the controller deployment flags and resource hygiene proactively:

```bash
# Recommended controller flags for clusters with 500+ Rollouts
--k8s-request-qps=100
--k8s-request-burst=200
--rollout-threads=20
--analysis-threads=20
--experiment-threads=10
```

| Bottleneck | Failure Symptom | Production Fix |
| :--- | :--- | :--- |
| **Unbounded `AnalysisRun` history** | `etcd` object count balloons; `kubectl get analysisrun` times out. | Set `spec.revisionHistoryLimit: 3` on every `Rollout`; Rollouts garbage-collects old `AnalysisRun`s tied to pruned `ReplicaSet`s. |
| **Cross-cluster metric collisions** | Thanos/Mimir aggregates `pod_template_hash` across clusters, mixing healthy and broken regions. | Include `cluster="{{args.cluster}}"` in every federated PromQL query. |
| **API server rate-limiting** | Rollouts queues back up; canary weight shifts lag behind `pause` timers by minutes. | Increase `--k8s-request-qps` and `--k8s-request-burst`, and shard high-density clusters using `--instance-id`. |
| **Stalled `RollingSync` fleet** | One non-critical cluster fails analysis and blocks global rollout indefinitely. | Separate critical regions into distinct `ApplicationSet`s or use `maxUpdate` per failure domain. |
