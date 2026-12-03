---
title: k3s (optional awareness)
---

# k3s (optional awareness)

NixOS already provides atomic system upgrades, declarative service composition, and reproducible closures at the host level. Introducing Kubernetes on top of NixOS adds a second scheduler, container runtime, and state store (`etcd` or SQLite). Deploy `services.k3s` only when workloads genuinely require Kubernetes APIs—such as Custom Resource Definitions (CRDs), Helm chart ecosystems, multi-node pod rescheduling, or API parity with managed cloud clusters.

## How k3s integrates with NixOS

`services.k3s` packages the single-binary K3s distribution (API server, controller manager, scheduler, `containerd`, Flannel CNI, CoreDNS, and `klipper-lb`) as a `systemd` service (`k3s.service`). NixOS manages:

- Kernel modules and `sysctl` parameters required for container networking (`br_netfilter`, `overlay`, IP forwarding).
- The `k3s` binary version pinned in `nixpkgs`.
- Declarative Kubernetes manifests under `/var/lib/rancher/k3s/server/manifests` via `services.k3s.manifests`.
- Declarative Helm chart installations via `services.k3s.autoDeployCharts`.

> [!NOTE]
> Unlike `nixos-containers` or Podman Quadlets, pod state and cluster data in `/var/lib/rancher/k3s` are mutable and imperative once K3s starts. A `nixos-rebuild switch` updates the K3s binary and restarts `k3s.service`, but it does not prune deleted Helm releases or manually applied `kubectl` objects unless you manage them through a GitOps controller such as Flux or Argo CD.

## Single-node and HA cluster configuration

### Single-node server

A single-node server uses embedded SQLite by default and requires a secret cluster token stored outside the Nix store. Never pass a literal string to `services.k3s.token`, because that writes the cluster join secret world-readably into `/nix/store`. Always use `tokenFile` provisioned via `sops-nix` or `agenix`:

```nix
{ config, pkgs, ... }:
{
  # Kernel prerequisites for containerd and Flannel CNI
  boot.kernelModules = [ "br_netfilter" "overlay" ];
  boot.kernel.sysctl = {
    "net.bridge.bridge-nf-call-iptables" = 1;
    "net.bridge.bridge-nf-call-ip6tables" = 1;
    "net.ipv4.ip_forward" = 1;
  };

  # Allow API server and pod-to-pod CNI traffic
  networking.firewall = {
    allowedTCPPorts = [
      6443 # Kubernetes API server
      80
      443
    ];
    allowedUDPPorts = [
      8472 # Flannel VXLAN
    ];
    trustedInterfaces = [
      "cni0"
      "flannel.1"
    ];
  };

  services.k3s = {
    enable = true;
    role = "server";
    package = pkgs.k3s_1_32; # Pin minor release intentionally
    tokenFile = config.sops.secrets."k3s/token".path;
    extraFlags = toString [
      "--write-kubeconfig-mode=0640"
      "--tls-san=k3s.internal.example"
      "--disable=traefik" # Omit if deploying ingress-nginx or Cilium/Envoy Gateway
    ];
  };

  environment.systemPackages = [ pkgs.kubectl pkgs.kubernetes-helm ];
}
```

### Multi-node embedded etcd HA

For a three-node control plane with embedded `etcd`, initialize the **first** server node with `clusterInit = true`, and point the remaining two servers at its URL:

```nix
{ config, pkgs, ... }:
{
  networking.firewall.allowedTCPPorts = [
    6443  # API server
    2379  # etcd client
    2380  # etcd peer
    10250 # kubelet metrics
  ];
  networking.firewall.allowedUDPPorts = [ 8472 ];
  networking.firewall.trustedInterfaces = [ "cni0" "flannel.1" ];

  services.k3s = {
    enable = true;
    role = "server";
    package = pkgs.k3s_1_32;
    tokenFile = config.sops.secrets."k3s/token".path;
    # Set clusterInit = true ONLY on the bootstrap node (e.g. node-1):
    # clusterInit = true;
    # On node-2 and node-3, point to node-1 instead:
    serverAddr = "https://10.100.0.11:6443";
  };
}
```

> [!WARNING]
> Do not leave `clusterInit = true` and `serverAddr` enabled simultaneously on the same node, and never run `clusterInit = true` on two uncoordinated nodes—they will form two split-brain `etcd` clusters that cannot merge.

## Declarative manifests and Helm charts

NixOS can render Kubernetes YAML manifests directly from Nix attribute sets into `/var/lib/rancher/k3s/server/manifests/`:

```nix
{ ... }:
{
  services.k3s.manifests.whoami-namespace.content = {
    apiVersion = "v1";
    kind = "Namespace";
    metadata.name = "apps";
  };

  services.k3s.autoDeployCharts.ingress-nginx = {
    name = "ingress-nginx";
    repo = "https://kubernetes.github.io/ingress-nginx";
    version = "4.12.0";
    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
    targetNamespace = "ingress-nginx";
    createNamespace = true;
    values = {
      controller.service.type = "LoadBalancer";
    };
  };
}
```

Because `autoDeployCharts` fetches the chart as a fixed-output derivation during the Nix build, the cluster does not need outbound internet access to download Helm charts at runtime.

## Storage, upgrades, and failure modes

| Failure mode | Symptom | Root cause | Fix |
| :--- | :--- | :--- | :--- |
| Pods cannot reach DNS or API server | `CrashLoopBackOff` on `coredns` with `i/o timeout` to `10.43.0.1:443` | NixOS firewall drops forwarded CNI packets | Add `"cni0"` and `"flannel.1"` to `networking.firewall.trustedInterfaces` |
| Asymmetric routing drops NodePort traffic | External NodePort requests time out intermittently | `networking.firewall.checkReversePath = "strict"` drops multi-homed CNI return traffic | Set `checkReversePath = "loose"` on multi-NIC or WireGuard-routed nodes |
| Root filesystem fills up | `kubelet` triggers `DiskPressure` taint and evicts pods | `containerd` image layers in `/var/lib/rancher/k3s` grow unbounded | Mount a dedicated ZFS dataset or partition at `/var/lib/rancher/k3s` |
| Unintended Kubernetes minor upgrade | Nodes fail to rejoin after `flake.lock` update | `services.k3s.package` defaulted to `pkgs.k3s`, jumping two minor versions | Pin `pkgs.k3s_1_32` explicitly and upgrade one minor version at a time |
| Token leaked in `/nix/store` | `nix-store` world-readable files contain cluster join secret | Used `services.k3s.token = "..."` instead of `tokenFile` | Switch to `tokenFile` managed by `sops-nix` or `agenix` and rotate the token |

Verify cluster health and CNI connectivity from the server node:

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
kubectl get nodes -o wide
kubectl get pods -A
systemctl status k3s --no-pager
```

Related chapters: [Secrets with sops-nix](02-sops-nix.md) and [Secrets with agenix](03-agenix.md) cover provisioning `tokenFile` safely; [Podman and Docker](09-podman-docker.md) covers lighter-weight container workloads when Kubernetes orchestration is unnecessary.
