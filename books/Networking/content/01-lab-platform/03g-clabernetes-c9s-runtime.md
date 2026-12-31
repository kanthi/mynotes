---
title: 'Clabernetes (c9s): Running Containerlab Topologies on Kubernetes'
---

# Clabernetes (c9s): Running Containerlab Topologies on Kubernetes

Containerlab excels on a single Linux host, but large fabrics—30+ Arista cEOS, Nokia SR Linux, or FRRouting nodes—quickly exhaust one machine's memory and CPU. **Clabernetes (`c9s`)** is a Kubernetes operator maintained by the `srl-labs` ecosystem that schedules each Containerlab node as a Kubernetes Pod across a multi-node cluster while preserving point-to-point Layer 2 links over VXLAN tunnels.

## Architecture and Reconciliation Flow

Clabernetes decouples topology definition from single-host container runtime execution. Instead of creating local Linux `veth` pairs between containers on one kernel, `c9s` translates a topology into standard Kubernetes primitives managed by the `clabernetes-manager` controller:

```text
  Topology CR (.clab.yml embedded)
         │
         ▼
  clabernetes-manager (Controller)
    ├──► ConfigMap          (startup-config, license, cert files)
    ├──► Deployment / Pod   (1 Pod per NOS node, running c9s launcher)
    ├──► Service (headless) (DNS + LoadBalancer/NodePort for SSH/gNMI)
    └──► Connectivity CR    (point-to-point VXLAN tunnel endpoints)
```

Each node Pod does not run the NOS image directly as PID 1 without orchestration. Instead, `clabernetes` injects a **launcher** entrypoint that:

1. Pulls or mounts the target NOS image (running it via Docker-in-Docker, containerd, or native container mode depending on the NOS kind).
2. Reads `Connectivity` Custom Resources to establish UDP-encapsulated VXLAN tunnels (`slurpeeth`) to peer Pods on any Kubernetes worker node.
3. Maps those VXLAN interfaces into the NOS container namespace as `eth1`, `eth2`, and so on, matching the link names in your `.clab.yml`.

> [!NOTE]
> Because inter-node links ride over VXLAN tunnels inside the Kubernetes Pod network, worker nodes do not need shared Layer 2 adjacency or custom CNI plugins like Multus. Any standard CNI (Cilium, Calico, Flannel) works as long as Pod-to-Pod UDP traffic is permitted.

## Prerequisites and Installation

A functional `c9s` environment requires:

- A Kubernetes cluster (v1.28+ recommended; `k3s`, `kind`, or multi-node bare-metal/cloud clusters).
- Helm v3 for deploying the operator.
- `clabverter` (optional CLI) to convert existing `.clab.yml` files into `Topology` manifests.

Install the Clabernetes operator via Helm from the OCI registry:

```bash
helm upgrade --install clabernetes \
  oci://ghcr.io/srl-labs/clabernetes/clabernetes-chart \
  --namespace clabernetes \
  --create-namespace
```

Verify the controller is ready:

```bash
kubectl -n clabernetes rollout status deployment/clabernetes-manager
kubectl get crds | grep clabernetes
```

Expected CRDs include `topologies.clabernetes.containerlab.dev`, `connectivities.clabernetes.containerlab.dev`, and `imagerequests.clabernetes.containerlab.dev`.

> [!IMPORTANT]
> NOS containers typically require `NET_ADMIN` and `SYS_ADMIN` capabilities (and Docker-in-Docker launchers require privileged mode). If your cluster enforces Kubernetes Pod Security Admission (PSA), label the target lab namespace with `pod-security.kubernetes.io/enforce=privileged`.

## Deploying a Topology CR

You can wrap a standard Containerlab YAML directly inside a `Topology` manifest under `spec.definition.containerlab`. Save the following as `srl-leaf-spine.yaml`:

```yaml
apiVersion: clabernetes.containerlab.dev/v1alpha1
kind: Topology
metadata:
  name: srl-two-node
  namespace: netlab
spec:
  deployment:
    resources:
      srl1:
        requests:
          cpu: "1000m"
          memory: "2Gi"
        limits:
          memory: "3Gi"
      srl2:
        requests:
          cpu: "1000m"
          memory: "2Gi"
        limits:
          memory: "3Gi"
  definition:
    containerlab: |
      name: srl-two-node
      topology:
        nodes:
          srl1:
            kind: nokia_srlinux
            image: ghcr.io/nokia/srlinux:24.10.1
          srl2:
            kind: nokia_srlinux
            image: ghcr.io/nokia/srlinux:24.10.1
        links:
          - endpoints: ["srl1:e1-1", "srl2:e1-1"]
```

Create the namespace with privileged PSA labels and apply the topology:

```bash
kubectl create namespace netlab
kubectl label namespace netlab pod-security.kubernetes.io/enforce=privileged
kubectl apply -f srl-leaf-spine.yaml
```

If you already have an existing `.clab.yml` file with startup configs, `clabverter` automates generating the `Topology` and `ConfigMap` manifests:

```bash
clabverter --topologyFile lab.clab.yml --namespace netlab --stdout | kubectl apply -f -
```

## Inspecting Pods, Links, and Access

Check the reconciled Pods, Services, and `Connectivity` objects:

```bash
kubectl -n netlab get pods -o wide
kubectl -n netlab get svc
kubectl -n netlab get connectivities.clabernetes.containerlab.dev
```

Access the NOS CLI inside a Pod via `kubectl exec`:

```bash
SRL1_POD=$(kubectl -n netlab get pod -l clabernetes/topologyNode=srl1 -o jsonpath='{.items[0].metadata.name}')
kubectl -n netlab exec -it "$SRL1_POD" -- docker exec -it clab-srl-two-node-srl1 sr_cli
```

For external SSH, gNMI (`57400`), or eAPI access, `c9s` creates a LoadBalancer/NodePort Service per node (`<topology>-<node>`). On clusters without a cloud LoadBalancer (such as `kind` or single-node `k3s`), use `kubectl port-forward`:

```bash
kubectl -n netlab port-forward svc/srl-two-node-srl1 57400:57400 2222:22
```

## Image Pulls, Private Registries, and Native Mode

Pulling multi-gigabyte NOS images inside every DinD Pod on every restart is slow and saturates WAN links. Production `c9s` deployments mitigate this in two ways:

1. **Image Pull-Through (`imagePullThrough`)**: Configure `c9s` to pull the NOS image using the Kubernetes node's `kubelet`/containerd cache or a cluster-local registry mirror (such as Harbor or `registry:2` pull-through cache) rather than fetching from external registries inside each Pod.
2. **Image Pull Secrets**: For private registries hosting commercial images (e.g., Arista cEOS or Cisco XRd), attach `imagePullSecrets` in `spec.imagePull.pullSecrets` on the `Topology` CR.
3. **Native Mode**: Lightweight Linux-based nodes (FRR, Alpine, `network-multitool`) can run without DinD overhead when configured appropriately, reducing per-Pod memory overhead.

## Failure-Mode Analysis

### Pods Stuck in CreateContainerConfigError or Forbidden

- **Symptom**: `kubectl describe topology` or `ReplicaSet` events report `violates PodSecurity "restricted:latest": privileged`.
- **Cause**: The target namespace enforces `baseline` or `restricted` Pod Security Admission, blocking `NET_ADMIN` or DinD privileged containers.
- **Fix**: Apply `pod-security.kubernetes.io/enforce=privileged` to the lab namespace, or deploy labs only into dedicated pre-labeled namespaces.

### VXLAN Overlay MTU Blackholing

- **Symptom**: `e1-1` shows `up/up` and ARP resolves, but BGP sessions stall in `OpenConfirm` or OSPF stalls in `ExStart` (large DBD packets drop).
- **Cause**: Clabernetes encapsulates lab frames inside VXLAN over the cluster Pod network. If the cluster CNI MTU is `1500` (or `1450` on overlay CNIs like Flannel/Calico VXLAN), adding another 50-byte `c9s` VXLAN header drops 1500-byte inner frames.
- **Fix**: Raise the underlying Kubernetes node/CNI MTU to `1600+` (or `9000` jumbo frames in bare-metal labs), or lower the NOS interface IP/L2 MTU inside the lab topology to `1350–1400`.

### Missing Link Traffic Between Nodes

- **Symptom**: Interface counters show TX incrementing on `srl1:e1-1` and `0` RX on `srl2:e1-1`.
- **Cause**: A `NetworkPolicy` or host firewall (`ufw`, `firewalld`, cloud security group) drops UDP VXLAN traffic between worker nodes, or DNS resolution for the peer headless Service fails.
- **Fix**: Inspect `kubectl -n netlab logs "$SRL1_POD"` for tunnel creation errors, verify CoreDNS resolution of `<topology>-<node>.<namespace>.svc.cluster.local`, and allow Pod-to-Pod UDP traffic across worker nodes.

### OOMKills During Parallel NOS Boot

- **Symptom**: Pods restart repeatedly with `Reason: OOMKilled` (`Exit Code 137`) during initial control-plane convergence.
- **Cause**: `spec.deployment.resources` was omitted or set too low for memory-heavy NOS images (e.g., cEOS or SR Linux booting simultaneously on one worker).
- **Fix**: Set explicit `requests` and `limits` per node kind (see [Free Image Matrix & Resources](04-free-image-matrix.md)) so the Kubernetes scheduler spreads Pods across worker nodes according to real memory availability.

## Containerlab v0.84.0 & Clabernetes 0.11.0 Updates

Containerlab **v0.84.0** upgrades its bundled Clabernetes integration to **v0.11.0** and closes several parity gaps between local Docker/Podman topologies and the `c9s` Kubernetes runtime:

- **Declarative link impairments (`netem`) on `c9s`:** Link impairments declared in `.clab.yml` are now honored by the `c9s` runtime rather than requiring manual `tc` commands inside Pods.
- **Magic variable and environment expansion:** Topology magic variables and environment-variable expansion now behave consistently on the `c9s` runtime as well as local runtimes.
- **Cancelled `exec` race fix:** Fixes a data race when reading output from a cancelled `exec` call under Clabernetes.

## Related Chapters

- [Containerlab Fundamentals](03-containerlab-fundamentals.md)
- [Free Image Matrix & Resources](04-free-image-matrix.md)
- [Linux Networking for Lab Hosts](05-linux-networking-for-labs.md)
