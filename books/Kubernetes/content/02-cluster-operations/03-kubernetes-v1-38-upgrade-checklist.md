# Kubernetes v1.38: what graduated, what was removed, and what to check before upgrading

Kubernetes v1.38 was released on 16 December 2026 with 69 enhancements: 12 graduating to Stable, 28 to Beta, and 29 entering Alpha. This chapter is the operator's short version — the Stable features worth adopting, the removals that can break an upgrade, and a pre-upgrade checklist. The full detail is in the [official release announcement](https://kubernetes.io/blog/2026/12/16/kubernetes-v1-38-release/).

## Stable features worth knowing

### Pod-level resources and in-place resize

Until now, CPU and memory requests and limits were set per container, even when the real budget belonged to the Pod as a whole (a main container plus sidecars that should share one envelope). In v1.38 you can set a shared budget with `spec.resources` on the Pod, and containers inside it share that budget. In-place Pod-level resize also graduates to Stable, so the Pod's CPU and memory requests and limits can be adjusted on a running Pod instead of recreating it. Both are enabled by default on Linux nodes; resizing needs a container runtime that implements `UpdatePodSandboxResources`, which containerd and CRI-O do.

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: shared-budget
spec:
  resources:
    requests:
      cpu: "500m"
      memory: "512Mi"
    limits:
      cpu: "1"
      memory: "1Gi"
  containers:
    - name: app
      image: example/app:1.0
    - name: sidecar
      image: example/sidecar:1.0
```

> [!WARNING]
> On Linux nodes using `LimitedSwap`, a Pod whose pod-level memory request equals its memory limit now gets no swap at all — for the Pod or any container — even if a container's own request is below its limit. Check swap-dependent workloads before upgrading.

### DRA: partitionable devices, consumable capacity, binding conditions

Three Dynamic Resource Allocation features graduate to Stable. Partitionable devices let a driver advertise ways of splitting a physical device (for example, GPU partitions), so a workload can request a whole device or a smaller partition while the scheduler prevents conflicting partitions from being allocated together; the `DRAPartitionableDevices` gate is locked on. Consumable capacity lets independent ResourceClaims each take a share of one device, with the scheduler keeping the total within what the device offers. Device binding conditions let the scheduler delay binding a Pod until an external resource — a fabric-attached GPU or an FPGA that needs reprogramming — reports ready.

### kubectl streaming moves to WebSockets for good

`kubectl exec`, `attach`, `cp`, and `port-forward` stream data in both directions. That used SPDY for years, which many proxies and load balancers no longer support. kubectl has preferred WebSockets by default since v1.30 (v1.31 for port-forward); in v1.38 the feature is Stable, the API server and kubelet gates can no longer be disabled, and kubectl tries WebSockets first, falling back to SPDY only when the server cannot handle it.

### kuberc, streaming lists, and stricter IP/CIDR validation

The optional `kuberc` file — personal kubectl aliases, default flags, and a credential-plugin allowlist policy, kept out of kubeconfig — graduates to Stable with the `kubectl.config.k8s.io/v1` API. Streaming list for informers is Stable: informers open a watch fulfilled from the API server's watch cache and receive existing objects as a stream ending in a bookmark event, instead of paging through etcd, which cuts API server memory pressure on large clusters. IP and CIDR validation improvements are also Stable, so ambiguous values are rejected more consistently.

## Beta and Alpha to watch, not yet to depend on

Workload-aware scheduling is the headline Beta work: topology-aware scheduling, the CompositePodGroup API, reusable scheduling APIs for workload controllers, and Job integration (through a Job's `spec.scheduling` field) join gang scheduling and workload-aware preemption in Beta, so the whole core is Beta for the first time. It remains opt-in — feature gates are disabled by default — and General Availability is now targeted for v1.39. See the [workload-aware scheduling post](https://kubernetes.io/blog/2026/12/17/kubernetes-v1-38-workload-aware-scheduling/) for the details.

In Alpha, Dynamic Pods (`pods/dynamic`) lets eligible running Linux Pods add and remove regular containers behind the `DynamicContainers` gate, aimed at workloads such as AI agents that start many short-lived tasks. Treat Alpha features as test-cluster material only.

## Removals that can break an upgrade

- **WebSocket opt-out variables are gone.** `KUBECTL_REMOTE_COMMAND_WEBSOCKETS` and `KUBECTL_PORT_FORWARD_WEBSOCKETS` no longer do anything; delete them from scripts and CI pipelines.
- **kuberc allowlist entries use `command` only.** The old `name` alias (deprecated since v1.36) is removed from the Stable API; switch any entries still using it.
- **kubectl no longer uses `/openapi/v2`.** `apply`, `create`, `replace`, and `diff` use `/openapi/v3` with server-side validation, and `kubectl explain` no longer falls back to v2. The `--output=plaintext-openapiv2` option is deprecated.
- **Two API versions are removed.** `metrics.k8s.io/v1alpha1` (move to `metrics.k8s.io/v1`) and `apidiscovery.k8s.io/v2beta1` (move to `apidiscovery.k8s.io/v2`) are gone.
- **Feature gates for long-stable features are removed**, including `DynamicResourceAllocation`, `NodeSwap`, `SeparateTaintEvictionController`, and `PodSchedulingReadiness`. The features stay; only the switches go. Remove them from `--feature-gates` flags and component config files before upgrading, or components may refuse to start.

## Pre-upgrade checklist

1. Read the urgent upgrade notes in the v1.38 release notes in full, not just this summary.
2. Search manifests, scripts, and component configs for the removed feature gates, the two kubectl WebSocket environment variables, and kuberc `name` entries.
3. Check whether anything still calls `metrics.k8s.io/v1alpha1` or `apidiscovery.k8s.io/v2beta1`.
4. If nodes use `LimitedSwap`, identify Pods that rely on swap and check their pod-level memory request/limit settings.
5. Validate IP and CIDR values in new or changed manifests against the stricter validation.
6. Upgrade a non-production cluster first, one minor version at a time, following your distribution's supported path — see [Choosing and bootstrapping a cluster](01-cluster-bootstrap.md) for why the lab and the production claim stay separate.

## Sources

- [Kubernetes v1.38: The Lotus of the Heart](https://kubernetes.io/blog/2026/12/16/kubernetes-v1-38-release/) — official release announcement, 16 December 2026.
- [Kubernetes v1.38: Workload-Aware Scheduling Core Is Now Beta](https://kubernetes.io/blog/2026/12/17/kubernetes-v1-38-workload-aware-scheduling/) — official Kubernetes blog, 17 December 2026.
