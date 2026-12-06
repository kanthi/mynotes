---
title: Rollouts Lab Stack
---
# Rollouts Lab Stack

A complete local Argo Rollouts lab requires four components: a local Kubernetes cluster (`kind`), the Argo Rollouts controller and CRDs, the `kubectl argo rollouts` CLI plugin, and an ingress or Gateway API traffic router for exact percentage splits.

## Prerequisites

Install the core binaries on Linux (or equivalent package manager on macOS):

```bash
# kind, kubectl, and helm
curl -fsSL https://kind.sigs.k8s.io/dl/v0.27.0/kind-linux-amd64 -o ~/.local/bin/kind
chmod +x ~/.local/bin/kind

# kubectl-argo-rollouts CLI plugin
curl -fsSL https://github.com/argoproj/argo-rollouts/releases/latest/download/kubectl-argo-rollouts-linux-amd64 \
  -o ~/.local/bin/kubectl-argo-rollouts
chmod +x ~/.local/bin/kubectl-argo-rollouts

kubectl argo rollouts version
```

## 1. Create a `kind` Cluster with Port Mappings

Expose ports `80` and `443` on `localhost` so ingress or Gateway traffic reaches the cluster directly without `port-forward` drops during pod restarts:

```yaml
# kind-rollouts.yaml
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
name: rollouts-lab
nodes:
  - role: control-plane
    extraPortMappings:
      - containerPort: 30080
        hostPort: 8080
        protocol: TCP
```

Create the cluster and verify node readiness:

```bash
kind create cluster --config kind-rollouts.yaml
kubectl get nodes -o wide
```

## 2. Install Argo Rollouts Controller and CRDs

Install Argo Rollouts into its dedicated namespace using the official release manifests (or the `argo/argo-rollouts` Helm chart):

```bash
kubectl create namespace argo-rollouts
kubectl apply -n argo-rollouts -f https://github.com/argoproj/argo-rollouts/releases/latest/download/install.yaml
kubectl rollout status deployment/argo-rollouts -n argo-rollouts --timeout=120s
```

Verify that all five Argo Rollouts CRDs are established:

```bash
kubectl get crd | grep argoproj.io
```

Expected output:

```text
analysisruns.argoproj.io
analysistemplates.argoproj.io
clusteranalysistemplates.argoproj.io
experiments.argoproj.io
rollouts.argoproj.io
```

## 3. Install a Traffic Router (Gateway API + Envoy Gateway)

For 2025–2026 deployments, Kubernetes Gateway API (`gateway.networking.k8s.io`) is the standard vendor-neutral traffic router. Install Gateway API CRDs and Envoy Gateway (or NGINX Ingress if you prefer `Ingress` resources):

```bash
helm install eg oci://docker.elastic.co/envoyproxy/gateway-helm --version v1.3.0 \
  -n envoy-gateway-system --create-namespace
kubectl rollout status deployment/envoy-gateway -n envoy-gateway-system --timeout=120s
```

> [!TIP]
> If you run the Gateway API plugin for Argo Rollouts, verify the Argo Rollouts Gateway API plugin is configured in `argo-rollouts-config` `ConfigMap` (`trafficRouterPlugins`), or start with replica-based splitting if you want to validate basic `Rollout` lifecycle mechanics first.

## 4. Optional: Argo Rollouts Dashboard

Argo Rollouts ships a local web UI inside the `kubectl` plugin for visualizing live `ReplicaSet`s, traffic weights, and `AnalysisRun` measurements:

```bash
kubectl argo rollouts dashboard --port 3100
```

Open `http://localhost:3100` in a browser while running rollouts in the lab.

## Common Local Stack Failure Modes

- **`ImagePullBackOff` on air-gapped or rate-limited networks:** Pre-pull `argoproj/rollouts-demo:blue`, `green`, `yellow`, and `red` on the host and load them into `kind` directly:
  ```bash
  docker pull argoproj/rollouts-demo:blue
  kind load docker-image argoproj/rollouts-demo:blue --name rollouts-lab
  ```
- **Controller crash on `inotify` exhaustion:** Running `kind` alongside Prometheus and Envoy Gateway can exhaust Linux `fs.inotify.max_user_watches`. Increase `fs.inotify.max_user_watches=524288` and `fs.inotify.max_user_instances=512` via `sysctl`.
- **Plugin not found (`unknown command "argo"`):** Ensure `~/.local/bin` is on `PATH` and the binary is named `kubectl-argo-rollouts` (with hyphens).

Next, deploy the baseline application manifests and verify steady-state routing in [Manifests and Verify](02-manifests-and-verify.md).
