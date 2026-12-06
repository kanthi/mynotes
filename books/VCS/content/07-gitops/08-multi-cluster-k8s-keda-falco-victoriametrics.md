---
title: 'Project: Multi-Cluster K8s Stack with KEDA, Falco & VictoriaMetrics'
---

# Project: Multi-Cluster K8s Stack with KEDA, Falco & VictoriaMetrics

Multi-cluster Kubernetes platforms require three operational pillars to run reliably in production: continuous observability that survives network partitions, event-driven autoscaling tied to real workload backlogs, and kernel-level runtime security without kernel module compilation headaches. Combining **VictoriaMetrics**, **KEDA**, and **Falco** under a single GitOps repository lets platform teams roll out identical telemetry, scaling, and detection baselines across development, staging, and production clusters while keeping cluster-specific overrides isolated in overlays.

This project builds a hub-and-spoke GitOps stack using Flux v2 (`flux2` v2.4+ / OCI-backed `GitRepository` or `OCIRepository` sources). Spoke clusters run workloads, KEDA, Falco (using the modern CO-RE eBPF probe), and `vmagent`. The hub cluster runs VictoriaMetrics (`vmsingle` or `vmcluster` for HA) and `Alertmanager` / `Falcosidekick` aggregation.

## Repository Layout and Fleet Topology

Separating shared platform charts from per-cluster overlays prevents copy-paste drift across clusters. Each spoke cluster runs an independent Flux instance bootstrapping from `clusters/<env>/`.

```text
gitops-platform/
├── clusters/
│   ├── hub-observability/
│   │   ├── flux-system/
│   │   ├── infrastructure.yaml
│   │   └── victoriametrics-hub.yaml
│   ├── spoke-prod-eu/
│   │   ├── flux-system/
│   │   ├── platform-sources.yaml
│   │   ├── observability-agent.yaml
│   │   ├── keda.yaml
│   │   ├── falco.yaml
│   │   └── workloads.yaml
│   └── spoke-staging/
│       └── ...
├── infrastructure/
│   ├── base/
│   │   ├── keda/
│   │   │   ├── namespace.yaml
│   │   │   ├── helmrepository.yaml
│   │   │   └── helmrelease.yaml
│   │   ├── falco/
│   │   │   ├── namespace.yaml
│   │   │   ├── helmrepository.yaml
│   │   │   ├── helmrelease.yaml
│   │   │   └── custom-rules.yaml
│   │   └── victoriametrics/
│   │       ├── namespace.yaml
│   │       ├── helmrepository.yaml
│   │       └── vmagent-release.yaml
│   └── overlays/
│       ├── prod-eu/
│       │   ├── vmagent-values.yaml
│       │   └── falco-values.yaml
│       └── staging/
│           └── ...
└── apps/
    └── queue-worker/
        ├── deployment.yaml
        └── scaledobject.yaml
```

> [!IMPORTANT]
> Pin every `HelmRelease` to an explicit chart version and enable `driftDetection` (Flux `v2.2+` Helm controller) or server-side apply so manual `kubectl edit` changes on production clusters are reverted automatically.

## Hub-and-Spoke Telemetry with VictoriaMetrics

Each spoke cluster runs `vmagent` as a lightweight stateless scraper that remote-writes metrics over mTLS or an internal WireGuard/Tailscale mesh to the hub's `vminsert` (or `vmsingle`) endpoint. Using `vmagent` with a persistent disk-backed queue (`-remoteWrite.tmpDataPath`) ensures that if the hub or WAN link drops for 30 minutes, spoke clusters buffer samples locally and drain them in order once connectivity returns.

Define the `HelmRepository` and base `HelmRelease` for `vmagent` in `infrastructure/base/victoriametrics/vmagent-release.yaml`:

```yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: victoriametrics
  namespace: monitoring
spec:
  interval: 1h
  url: https://victoriametrics.github.io/helm-charts/
---
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: vmagent
  namespace: monitoring
spec:
  interval: 15m
  chart:
    spec:
      chart: victoria-metrics-agent
      version: "0.14.x"
      sourceRef:
        kind: HelmRepository
        name: victoriametrics
        namespace: monitoring
  install:
    remediation:
      retries: 3
  upgrade:
    remediation:
      retries: 3
  values:
    remoteWrite:
      - url: https://vm-insert.hub.internal:8480/insert/0/prometheus/api/v1/write
        tlsConfig:
          caFile: /etc/vmagent/certs/ca.crt
          certFile: /etc/vmagent/certs/tls.crt
          keyFile: /etc/vmagent/certs/tls.key
    extraArgs:
      remoteWrite.tmpDataPath: /var/lib/vmagent-remotewrite-data
      remoteWrite.maxDiskUsagePerURL: "2GiB"
      remoteWrite.queues: "4"
    persistence:
      enabled: true
      size: 4Gi
```

In `clusters/spoke-prod-eu/observability-agent.yaml`, attach a `postBuild` or Kustomize strategic merge patch that injects the `cluster="prod-eu"` external label on every scraped series so hub queries can isolate or aggregate across clusters:

```yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: observability-agent
  namespace: flux-system
spec:
  interval: 10m
  path: ./infrastructure/overlays/prod-eu/victoriametrics
  prune: true
  sourceRef:
    kind: GitRepository
    name: flux-system
  healthChecks:
    - apiVersion: apps/v1
      kind: Deployment
      name: vmagent-victoria-metrics-agent
      namespace: monitoring
```

Inside `infrastructure/overlays/prod-eu/victoriametrics/vmagent-patch.yaml`, add the cluster label:

```yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: vmagent
  namespace: monitoring
spec:
  values:
    extraArgs:
      remoteWrite.label: "cluster=prod-eu"
```

## Event-Driven Autoscaling with KEDA

Standard Horizontal Pod Autoscalers (HPAs) react to CPU and memory, which lag behind actual queue depth or request saturation. KEDA (`v2.16+`) bridges external event sources and PromQL/MetricsQL endpoints into Kubernetes HPA `autoscaling/v2` objects, including scaling down to zero replicas when idle.

Deploy KEDA via `infrastructure/base/keda/helmrelease.yaml`:

```yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: kedacore
  namespace: keda
spec:
  interval: 1h
  url: https://kedacore.github.io/charts
---
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: keda
  namespace: keda
spec:
  interval: 15m
  chart:
    spec:
      chart: keda
      version: "2.16.x"
      sourceRef:
        kind: HelmRepository
        name: kedacore
        namespace: keda
  values:
    prometheus:
      metricServer:
        enabled: true
      operator:
        enabled: true
    resources:
      operator:
        requests:
          cpu: 100m
          memory: 128Mi
        limits:
          memory: 512Mi
```

Then bind a workload's `ScaledObject` (`apps/queue-worker/scaledobject.yaml`) to VictoriaMetrics' Prometheus-compatible query endpoint (`vmselect` on the hub, or a local `vmsingle` cache for ultra-low latency). Notice the `cluster="prod-eu"` filter matching the `vmagent` external label:

```yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata:
  name: queue-worker-scaler
  namespace: workloads
spec:
  scaleTargetRef:
    name: queue-worker
  pollingInterval: 15
  cooldownPeriod: 120
  minReplicaCount: 0
  maxReplicaCount: 40
  fallback:
    failureThreshold: 3
    replicas: 4
  triggers:
    - type: prometheus
      metadata:
        serverAddress: https://vm-select.hub.internal:8481/select/0/prometheus
        metricName: rabbitmq_queue_messages_ready
        query: |
          sum(rabbitmq_queue_messages_ready{cluster="prod-eu",queue="orders"})
        threshold: "25"
        activationThreshold: "1"
```

> [!TIP]
> Always configure `spec.fallback` on Prometheus-backed `ScaledObject` resources. If the hub `vmselect` endpoint becomes unreachable, KEDA holds the deployment at a safe baseline (`replicas: 4`) instead of failing open to zero or freezing at an arbitrary replica count.

## Kernel Runtime Security with Falco

Modern Linux nodes (kernel 5.8+) support Falco's `modern_ebpf` driver, which uses CO-RE (Compile Once – Run Everywhere) eBPF probes embedded directly in the Falco binary. This eliminates out-of-tree kernel module builds (`falco-driver-loader`), avoids init-container failures on immutable OS distributions like Talos or Bottlerocket, and keeps syscall overhead predictable.

Define the Falco `HelmRelease` (`infrastructure/base/falco/helmrelease.yaml`) with `modern_ebpf` enabled and `falcosidekick` forwarding alerts to Alertmanager or a central webhook:

```yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: falcosecurity
  namespace: falco
spec:
  interval: 1h
  url: https://falcosecurity.github.io/charts
---
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: falco
  namespace: falco
spec:
  interval: 15m
  chart:
    spec:
      chart: falco
      version: "4.18.x"
      sourceRef:
        kind: HelmRepository
        name: falcosecurity
        namespace: falco
  values:
    driver:
      kind: modern_ebpf
    collectors:
      kubernetes:
        enabled: true
    falcosidekick:
      enabled: true
      config:
        alertmanager:
          hostport: "http://alertmanager.hub.internal:9093"
          minimumpriority: "warning"
    customRules:
      rules-gitops.yaml: |-
        - rule: Unexpected Outbound Package Manager in Container
          desc: Detect apt, apk, or pip execution inside a running production container
          condition: >
            spawned_process and container and
            proc.name in (apt, apt-get, apk, pip, pip3, npm) and
            not k8s.ns.name in (kube-system, flux-system)
          output: >
            Package manager executed in container
            (user=%user.name command=%proc.cmdline container=%container.name
            image=%container.image.repository ns=%k8s.ns.name pod=%k8s.pod.name)
          priority: WARNING
          tags: [container, supply-chain, runtime]
```

## Verification and Smoke Testing

Once Flux reconciles the spoke cluster, verify that all three subsystems are healthy, metrics are arriving at the hub with the expected `cluster` label, and KEDA can query `vmselect`:

```bash
# 1. Confirm Flux Kustomizations and HelmReleases are Ready
flux get kustomizations -A
flux get helmreleases -A

# 2. Verify Falco modern_ebpf DaemonSet is running without driver-loader errors
kubectl -n falco rollout status ds/falco
kubectl -n falco logs ds/falco -c falco --tail=30 | grep -E "modern_ebpf|Enabled event"

# 3. Query VictoriaMetrics hub for spoke metrics
curl -sG 'https://vm-select.hub.internal:8481/select/0/prometheus/api/v1/query' \
  --data-urlencode 'query=up{cluster="prod-eu"}' | jq '.data.result | length'

# 4. Inspect KEDA ScaledObject and generated HPA
kubectl -n workloads get scaledobject queue-worker-scaler -o wide
kubectl -n workloads get hpa keda-hpa-queue-worker-scaler
```

## Failure Modes and Production Hardening

Multi-cluster stacks fail at the boundaries between components rather than inside a single pod. The most common failure modes in this architecture require explicit guardrails:

| Failure Mode | Symptom | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| **Remote-write disk exhaustion** | `vmagent` pod `CrashLoopBackOff` or dropped samples | Hub `vminsert` outage exceeds `maxDiskUsagePerURL` | Size PVC to `2x` `maxDiskUsagePerURL`; alert on `vmagent_remotewrite_pending_data_bytes` |
| **KEDA scale-to-zero thrashing** | Pods constantly cycling `0 -> 1 -> 0` | `pollingInterval` shorter than scrape interval or `cooldownPeriod` too low | Set `cooldownPeriod >= 120` and align `pollingInterval` with `vmagent` scrape interval |
| **Falco syscall ring-buffer drops** | Missing runtime alerts during traffic spikes | Default eBPF ring-buffer too small for high-syscall nodes | Increase `falco.modern_ebpf.buf_size_preset` and filter noisy namespaces in rules |
| **Flux Helm upgrade deadlock** | `HelmRelease` stuck in `UpgradeFailed` | CRD schema mismatch or immutable field change | Enable `upgrade.crds: CreateReplace` and `remediation.retries: 3` |
| **Stale hub queries scaling wrong cluster** | `prod-eu` scales on `staging` queue depth | Missing `cluster` external label on `vmagent` | Enforce `remoteWrite.label: "cluster=<name>"` in every cluster overlay |
