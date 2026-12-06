---
title: K3s and kubectl
---
# K3s and kubectl

K3s packages a CNCF-conformant Kubernetes distribution into a single binary with `containerd`, Flannel CNI, CoreDNS, `local-path-provisioner`, and `metrics-server` preconfigured. Because it starts in seconds and avoids multi-VM overhead, it is well suited for running a local Argo CD control plane on Linux.

## Installing K3s for an Argo CD Lab

Before installing, decide whether you want K3s's bundled Traefik ingress controller. Keeping Traefik is convenient for quick lab Ingress testing; disabling it (`--disable=traefik`) is cleaner if you plan to install Ingress-NGINX or a Gateway API controller later.

```bash
# Install K3s with readable kubeconfig permissions for your user (lab convenience)
curl -sfL https://get.k3s.io | INSTALL_K3S_EXEC="server --write-kubeconfig-mode 644" sh -
```

> [!WARNING]
> Setting `--write-kubeconfig-mode 644` makes `/etc/rancher/k3s/k3s.yaml` readable by all local users on the host. Use this only on single-user development machines, never on shared servers or production nodes.

If you want to omit Traefik from the start:

```bash
curl -sfL https://get.k3s.io | INSTALL_K3S_EXEC="server --disable=traefik --write-kubeconfig-mode 644" sh -
```

Verify the systemd service is active:

```bash
sudo systemctl status k3s --no-pager
```

## Installing and Configuring `kubectl`

K3s bundles a `kubectl` subcommand (`k3s kubectl`), but Argo CD tooling and standard shell workflows expect a standalone `kubectl` binary reading `~/.kube/config`.

Install the matching `kubectl` release (for example `v1.32.x`) or symlink/copy your kubeconfig:

```bash
# Install kubectl (Linux x86_64)
KUBE_VER="$(curl -L -s https://dl.k8s.io/release/stable.txt)"
curl -LO "https://dl.k8s.io/release/${KUBE_VER}/bin/linux/amd64/kubectl"
curl -LO "https://dl.k8s.io/release/${KUBE_VER}/bin/linux/amd64/kubectl.sha256"
echo "$(cat kubectl.sha256)  kubectl" | sha256sum --check
sudo install -o root -g root -m 0755 kubectl /usr/local/bin/kubectl
rm -f kubectl kubectl.sha256
```

Copy the K3s kubeconfig into your user directory and restrict its permissions:

```bash
mkdir -p ~/.kube
cp /etc/rancher/k3s/k3s.yaml ~/.kube/config
chmod 600 ~/.kube/config
```

If you already manage multiple clusters in `~/.kube/config`, merge them instead of overwriting:

```bash
KUBECONFIG=~/.kube/config:/etc/rancher/k3s/k3s.yaml kubectl config view --flatten > ~/.kube/config.merged
mv ~/.kube/config.merged ~/.kube/config
chmod 600 ~/.kube/config
```

## Verifying Cluster Readiness

Do not install Argo CD until the node, DNS, and API server health probes are all green:

```bash
# 1. Node is Ready
kubectl get nodes -o wide

# 2. System pods (coredns, local-path-provisioner, metrics-server) are Running
kubectl get pods -n kube-system

# 3. API server readiness checks pass
kubectl get --raw='/readyz?verbose' | tail -n 10
```

Test pod-to-DNS resolution explicitly, because `argocd-repo-server` depends on CoreDNS to resolve external Git hosts and in-cluster Redis:

```bash
kubectl run dns-check --rm -it --restart=Never --image=busybox:1.36 -- nslookup kubernetes.default.svc.cluster.local
```

If `nslookup` times out, fix cluster networking before proceeding—Argo CD will not function without working CoreDNS.

## Common K3s Failure Modes

- **CoreDNS CrashLoopBackOff on `systemd-resolved` hosts**: If `/etc/resolv.conf` points to `127.0.0.53`, CoreDNS inside a pod forwards upstream queries to `127.0.0.53` (looping to itself) and exits with `Loop detected`. Point K3s at `/run/systemd/resolve/resolv.conf` via `--resolv-conf=/run/systemd/resolve/resolv.conf` in `/etc/systemd/system/k3s.service.env` or `INSTALL_K3S_EXEC`.
- **Firewall blocking pod-to-API traffic (`6443` / `10250` / VXLAN `8472`)**: On hosts running `ufw` or `firewalld`, pods may fail to reach `kubernetes.default.svc` (`10.43.0.1:443`) or `kubectl logs` may fail on port `10250`. Allow the `cni0` and `flannel.1` interfaces or open ports `6443/tcp`, `10250/tcp`, and `8472/udp`.
- **Stale `localhost:8080` error from `kubectl`**: `The connection to the server localhost:8080 was refused` means `kubectl` did not find `~/.kube/config` or `KUBECONFIG` is unset. Confirm `ls -l ~/.kube/config` and `kubectl config current-context`.
