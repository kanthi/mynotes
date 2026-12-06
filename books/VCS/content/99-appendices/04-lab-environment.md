---
title: Lab Environment Reference
---

# Lab Environment Reference

This reference defines a reproducible local environment for practicing Git internals, GitHub Actions workflows, Argo CD GitOps reconciliation, and Argo Rollouts progressive delivery without cloud costs.

## Tooling Baseline and Verification

Verify that all required CLI tools are installed and meet minimum 2025-2026 version baselines:

```bash
cat <<'EOF' > /tmp/check-lab-tools.sh
#!/usr/bin/env bash
set -euo pipefail

for cmd in git gh jq kubectl kind helm argocd; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "MISSING: $cmd"
  else
    printf "%-10s -> %s\n" "$cmd" "$("$cmd" version --short 2>/dev/null || "$cmd" --version | head -n1)"
  fi
done

if kubectl argo rollouts version >/dev/null 2>&1; then
  printf "%-10s -> %s\n" "rollouts" "$(kubectl argo rollouts version --short 2>/dev/null || kubectl argo rollouts version | head -n1)"
else
  echo "MISSING: kubectl-argo-rollouts plugin"
fi
EOF
chmod +x /tmp/check-lab-tools.sh && /tmp/check-lab-tools.sh
```

Recommended minimum versions:
- `git` >= 2.43 (for `zdiff3`, `--force-if-includes`, `fsmonitor`, `gpg.format = ssh`)
- `git-filter-repo` >= 2.38 (for history sanitization labs)
- `kind` >= 0.23 and `kubectl` >= 1.30
- `argocd` CLI >= 2.12 and `kubectl-argo-rollouts` >= 1.7

## Modern Global Git Configuration

Apply these baseline settings to `~/.gitconfig` for safer merges, faster status checks, and clean branch workflows:

```ini
[init]
    defaultBranch = main
[core]
    editor = vim
    untrackedCache = true
[pull]
    rebase = true
[rebase]
    autoStash = true
    autoSquash = true
[merge]
    conflictStyle = zdiff3
[diff]
    algorithm = histogram
    colorMoved = default
[rerere]
    enabled = true
[push]
    autoSetupRemote = true
[fetch]
    prune = true
    writeCommitGraph = true
```

## Disposable Multi-Clone Git Sandbox

Use this script to create an isolated bare remote and two developer clones (`dev-a` and `dev-b`) under `/tmp/git-lab` for testing `force-with-lease`, `rerere`, `bisect`, and merge conflicts offline:

```bash
rm -rf /tmp/git-lab && mkdir -p /tmp/git-lab
git init --bare /tmp/git-lab/origin.git

git clone /tmp/git-lab/origin.git /tmp/git-lab/dev-a
git -C /tmp/git-lab/dev-a config user.name "Dev A"
git -C /tmp/git-lab/dev-a config user.email "deva@example.local"
printf "# Lab Repo\n" > /tmp/git-lab/dev-a/README.md
git -C /tmp/git-lab/dev-a add README.md
git -C /tmp/git-lab/dev-a commit -m "init: bootstrap repository"
git -C /tmp/git-lab/dev-a push -u origin main

git clone /tmp/git-lab/origin.git /tmp/git-lab/dev-b
git -C /tmp/git-lab/dev-b config user.name "Dev B"
git -C /tmp/git-lab/dev-b config user.email "devb@example.local"
```

## Local Kubernetes, Argo CD, and Argo Rollouts Stack

Create a local `kind` cluster configured with port mappings for ingress/Gateway API testing, then install Argo CD and Argo Rollouts:

```yaml
# /tmp/kind-gitops.yaml
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
name: gitops-lab
nodes:
  - role: control-plane
    extraPortMappings:
      - containerPort: 30080
        hostPort: 8080
        protocol: TCP
      - containerPort: 30443
        hostPort: 8443
        protocol: TCP
```

Bootstrap the cluster and controllers:

```bash
kind create cluster --config /tmp/kind-gitops.yaml

# Install Argo CD
kubectl create namespace argocd
kubectl apply -n argocd -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml

# Install Argo Rollouts
kubectl create namespace argo-rollouts
kubectl apply -n argo-rollouts -f https://github.com/argoproj/argo-rollouts/releases/latest/download/install.yaml

# Wait for control-plane readiness
kubectl wait --for=condition=Available deployment/argocd-server -n argocd --timeout=180s
kubectl wait --for=condition=Available deployment/argo-rollouts -n argo-rollouts --timeout=180s
```

Retrieve the initial Argo CD admin password and port-forward the UI/API:

```bash
argocd admin initial-password -n argocd
kubectl port-forward svc/argocd-server -n argocd 8081:443
```

> [!NOTE]
> For Prometheus `AnalysisTemplate` labs inside `kind`, install `kube-prometheus-stack` via Helm into a `monitoring` namespace with Prometheus retention set to `6h` and `scrapeInterval: 15s` so canary metrics populate rapidly.

## Teardown and Troubleshooting

Reset the entire lab cleanly at any time:

```bash
rm -rf /tmp/git-lab
kind delete cluster --name gitops-lab
```

| Lab Symptom | Likely Cause | Fix |
| :--- | :--- | :--- |
| **`Too many open files` in `kind` nodes** | Host kernel `inotify` limits exhausted by multiple containers. | Increase `fs.inotify.max_user_watches=524288` and `fs.inotify.max_user_instances=512` in `/etc/sysctl.d/`. |
| **`port 8080 already in use`** | Local proxy or another container bound to `8080`. | Change `hostPort` in `/tmp/kind-gitops.yaml` (e.g., to `18080`). |
| **Pods stuck in `ImagePullBackOff`** | Docker Hub anonymous pull rate limit or offline environment. | Pre-load images with `kind load docker-image <image:tag> --name gitops-lab`. |
