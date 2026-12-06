---
title: Lab Shape
---
# Lab Shape

A useful Argo CD lab mirrors production boundaries—separate namespaces, real Git commits, RBAC, and TLS-aware routing—without requiring cloud accounts or multi-node clusters. Designing the lab layout upfront prevents the most common local-lab dead ends, especially container networking traps between pods and Git repositories on your host machine.

## Target Topology

A single-node Kubernetes cluster running locally (with K3s, `kind`, or `k3d`) provides everything required to exercise Argo CD end-to-end:

```text
Host Machine (Linux / macOS VM)
 ├── kubectl + argocd CLI
 ├── Local Git working copy ──────► Remote Git (GitHub / GitLab / LAN Gitea)
 │                                         ▲
 └── K3s Single-Node Cluster               │ HTTPS / SSH pull (repo-server)
      ├── kube-system (CoreDNS, Traefik)   │
      ├── argocd (Argo CD control plane) ──┘
      ├── demo-dev (target namespace)
      └── demo-prod (target namespace)
```

Keep three rules consistent across the lab:
1. **Isolate the control plane**: Argo CD runs exclusively in the `argocd` namespace. Never deploy workload pods into `argocd`.
2. **Use separate target namespaces**: Deploy workloads into `demo-dev` and `demo-prod` so you can test `AppProject` namespace restrictions, RBAC, and multi-environment promotion without spinning up a second cluster.
3. **Keep a real Git remote**: `argocd-repo-server` runs inside a pod and clones repositories over HTTPS or SSH. It cannot read a local directory like `~/repos/my-app` on your laptop filesystem.

## Why `localhost` Git Servers Break Inside Pods

A frequent trap in local labs is running Gitea or a bare Git daemon on `http://localhost:3000` on the host and pointing an Argo CD `Application` at `http://localhost:3000/user/repo.git`. Inside the `argocd-repo-server` pod, `localhost` (`127.0.0.1`) resolves to **the pod's own loopback interface**, not your host machine, so every sync fails with `connection refused`.

Choose one of two clean patterns:
- **Hosted Git (simplest)**: Push your lab repository to GitHub, GitLab, or Codeberg and connect over HTTPS (with a fine-grained Personal Access Token for private repos, or no credentials for public repos).
- **In-cluster Git (fully offline)**: Run Gitea or Forgejo inside a `git` namespace in K3s and point `repoURL` at its cluster DNS name (`http://gitea-http.git.svc.cluster.local:3000/lab/app.git`).

> [!TIP]
> If you use a hosted Git repository for a local lab, keep secrets out of the repo from day one—even for throwaway demos. Public repos are indexed rapidly by scanners.

## Resource Sizing

Argo CD's standard non-HA installation runs seven deployments/statefulsets (`server`, `repo-server`, `application-controller`, `redis`, `dex-server`, `notifications-controller`, `applicationset-controller`). Combined with K3s system components (`coredns`, `local-path-provisioner`, `metrics-server`, `traefik`), baseline usage looks like this:

| Component | Idle RAM | Recommended Lab Allocation |
| --- | --- | --- |
| K3s control plane + system pods | ~550 MB | 1 vCPU, 1 GB |
| Argo CD core (`install.yaml`) | ~700–900 MB | 1 vCPU, 1.5 GB |
| Sample workloads (`demo-dev`, `demo-prod`) | ~200–500 MB | 0.5–1 vCPU, 1 GB |
| **Total minimum host headroom** | **~1.5 GB** | **2 vCPU, 4 GB RAM, 20 GB disk** |

On a machine with less than 4 GB of free RAM, `argocd-application-controller` and `argocd-repo-server` will experience OOMKills during Helm or Kustomize renders.

## Clean Reset Discipline

Lab clusters accumulate stale `Application` finalizers, orphaned namespaces, and test secrets. Structure your setup so you can destroy and recreate the cluster in under two minutes:
- Keep all lab `Application`, `AppProject`, and sample manifests in a single Git repository.
- Never make manual `kubectl edit` fixes in `argocd` without recording them in Git or an install script.
- Verify that `k3s-uninstall.sh` (or `kind delete cluster`) followed by a fresh bootstrap reproduces your exact state.
