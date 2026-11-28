---
title: 'Project: Multi-Cluster K8s Stack with KEDA, Falco & VictoriaMetrics'
---

# Project: Multi-Cluster K8s Stack with KEDA, Falco & VictoriaMetrics

Operate a multi-cluster Kubernetes platform where **Helm** charts and **Argo CD** deploy stateful workloads alongside **KEDA** event-driven autoscaling, automated **cert-manager** TLS issuance, **Falco** eBPF runtime security alerts, and centralized **VictoriaMetrics + Loki** dashboards.

## Stack Architecture

```text
GitOps Repo (Helm umbrella + per-cluster values)
        │
        ▼
Argo CD (Cluster A + Cluster B)
   ├── Stateful Workload (StatefulSet + PVC + cert-manager Certificate)
   ├── KEDA ScaledObject (scales on queue depth / VictoriaMetrics PromQL)
   ├── Falco DaemonSet (modern_ebpf driver -> Falcosidekick -> Alertmanager/Slack)
   └── vmagent + Promtail/Alloy ---> Central VictoriaMetrics + Loki + Grafana
```

## Step 1: Stateful Helm Deployment & `cert-manager` TLS

Manage workload TLS declaratively so Argo CD never stores private keys in Git. Pair a `StatefulSet` with a `cert-manager` `Certificate` backed by an ACME or internal Vault `ClusterIssuer`:

```yaml
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: orders-db-tls
  namespace: orders
spec:
  secretName: orders-db-tls-secret
  duration: 720h    # 30d
  renewBefore: 240h # renew at 20d
  commonName: orders-db.orders.svc.cluster.local
  dnsNames:
    - orders-db.orders.svc.cluster.local
    - "*.orders-db-headless.orders.svc.cluster.local"
  issuerRef:
    name: internal-vault-ca
    kind: ClusterIssuer
```

## Step 2: KEDA Autoscaling Backed by VictoriaMetrics

Point KEDA's `prometheus` trigger at VictoriaMetrics' `vmselect` / `vmsingle` PromQL endpoint (`http://vmsingle-k8s.monitoring:8429/prometheus`) so worker pods scale cleanly from `1` to `12` based on queue lag without deploying a duplicate Prometheus server:

```yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata:
  name: ingest-worker-scaler
  namespace: orders
spec:
  scaleTargetRef:
    name: ingest-worker
  minReplicaCount: 1
  maxReplicaCount: 12
  pollingInterval: 15
  cooldownPeriod: 120
  triggers:
    - type: prometheus
      metadata:
        serverAddress: http://vmsingle-k8s.monitoring:8429/prometheus
        metricName: nats_consumer_num_pending
        query: sum(nats_consumer_num_pending{stream="ORDERS"})
        threshold: "50"
```

## Step 3: Falco Runtime Rules & VictoriaMetrics / Loki Correlation

Enable Falco with the `modern_ebpf` kernel driver and ship custom rules that catch unexpected shells or outbound tool downloads inside stateful/worker pods, forwarding events via Falcosidekick to Loki and Alertmanager:

```yaml
# falco-custom-rules.yaml
- rule: Unexpected Shell in Production Workload Pod
  desc: Detect interactive shell execution inside orders namespace containers
  condition: >
    spawned_process and container and
    k8s.ns.name = "orders" and
    proc.name in (sh, bash, dash, zsh, curl, wget)
  output: >
    Shell or downloader spawned in orders pod
    (pod=%k8s.pod.name container=%container.name user=%user.name cmd=%proc.cmdline)
  priority: CRITICAL
  tags: [runtime, container, mitre_execution]
```

> [!TIP]
> Route both `vmagent` remote-write metrics (labeled with `cluster="eu-west-1"`) and Falco JSON alerts (shipped to Loki with `cluster`, `namespace`, and `pod` labels) into a single Grafana dashboard so on-call engineers correlate CPU/queue spikes with runtime anomalies in one view.

## Acceptance Drills

- Deploy the stack to two clusters via Argo CD (`kind-a` and `kind-b`), force TLS rotation by deleting `orders-db-tls-secret`, and verify `cert-manager` re-issues a valid leaf certificate within 30 seconds.
- Publish 500 messages to the `ORDERS` queue, confirm KEDA scales `ingest-worker` pods up via VictoriaMetrics metrics, and verify pods scale back to `minReplicaCount: 1` after draining.
- Run `kubectl exec -n orders deploy/ingest-worker -- sh -c id` and verify Falco emits a `CRITICAL` event visible in Loki and Grafana within 5 seconds.
