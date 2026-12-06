---
title: The Four Pillars of GitOps
---

# The Four Pillars of GitOps

The CNCF OpenGitOps project formalizes GitOps around four non-negotiable principles. A workflow that stores YAML in Git but still pushes changes via `kubectl apply` from CI—or disables drift reconciliation—captures only part of the model and misses its core safety guarantees.

## 1. Declarative

**A system managed by GitOps must have its desired state expressed declaratively.**

Every workload, network policy, ingress rule, and infrastructure resource is described as a target state (YAML, JSON, Kustomize overlays, or rendered Helm manifests) rather than an imperative sequence of shell commands.

- **Valid**: Committing a Kubernetes `Deployment` or Crossplane `XR` that declares `replicas: 3` and `image: ghcr.io/org/api@sha256:...`.
- **Violation**: Committing a script that runs `kubectl scale` or passing ad-hoc `--set` overrides in a CI job that never get written back to Git.

Declarative state ensures that **the entire system can be reconstructed from the repository** without replaying historical scripts in a specific order.

## 2. Versioned and Immutable

**Desired state is stored in a way that enforces immutability and versioning, and retains a complete version history.**

Git is the canonical store because every commit is content-addressed by SHA, linked to its parent history, and auditable by author and timestamp. OCI registries storing signed manifest bundles also satisfy this pillar when paired with immutable digests.

- **Valid**: Storing environment manifests in a protected `main` branch where every production change is a reviewed, immutable commit, and referencing container images by `@sha256:` digest rather than `:latest`.
- **Violation**: Using mutable image tags like `:prod` or `:latest` inside manifests. If the `:prod` tag is overwritten in the registry, the Git commit stays identical while the actual workload changes—breaking immutability and making `git revert` unreliable.

> [!WARNING]
> Force-pushing (`git push --force`) to a branch that a GitOps controller watches destroys the audit trail and can confuse controller commit caches. Always enforce branch protection rules that forbid force-pushes and require linear or merge-commit history.

## 3. Pulled Automatically

**Software agents automatically pull the desired state declarations from the source.**

Instead of an external CI server pushing manifests into the cluster, an agent running *inside* the target environment (such as Flux's `source-controller` or Argo CD's `repo-server`) initiates outbound connections to fetch desired state from Git or an OCI registry.

Pull-based delivery provides two structural advantages:

1. **Zero inbound cluster credentials in CI**: CI runners never hold production kubeconfigs. Compromising a CI runner cannot directly mutate the cluster.
2. **Works behind NAT and firewalls**: Edge clusters, air-gapped networks, and private VPCs only need outbound HTTPS/SSH access to the Git or OCI source.

## 4. Continuously Reconciled

**Software agents continuously observe actual system state and attempt to apply the desired state.**

Reconciliation is not a one-time sync on commit; it is an ongoing control loop. The agent periodically compares the live cluster against the latest fetched Git commit:

- **Converging changes**: When a new commit lands in Git, the agent applies the diff and monitors resource health.
- **Self-healing drift**: If an operator modifies a live resource manually, the agent either reverts the cluster back to Git's declared state (auto-heal) or raises an `OutOfSync` alert for manual intervention.
- **Pruning deleted resources**: When a manifest is removed from Git, the agent deletes the corresponding resource from the cluster (when pruning is enabled) so orphaned workloads do not linger.

## Summary: Checking Your Pipeline Against the Four Pillars

| Pillar | Verification Question | Common Anti-Pattern |
| :--- | :--- | :--- |
| 1. Declarative | Can you rebuild the environment from Git files alone? | Imperative `kubectl`/`helm` flags in CI YAML |
| 2. Versioned & Immutable | Does a Git SHA uniquely determine what runs? | Mutable `:latest` container tags in manifests |
| 3. Pulled Automatically | Does the cluster pull state without external push access? | GitHub Actions running `kubectl apply` with `kubeconfig` secret |
| 4. Continuously Reconciled | Does manual `kubectl edit` get detected or reverted? | One-shot sync scripts with no background drift loop |
