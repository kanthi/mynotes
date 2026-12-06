---
title: Understanding Questions and Answers
---

# Understanding Questions and Answers

## Git Internals and Object Storage

### Why does Git store full snapshots instead of file deltas in its commit model?

Every `commit` points to a root `tree` object, which recursively references `tree` and `blob` objects by their cryptographic hash (SHA-1 or SHA-256). Storing snapshots makes `git checkout`, `git switch`, `git diff A B`, and `git merge` fast O(changed-trees) operations because Git never has to replay a chain of deltas from the initial commit to reconstruct a file. Storage efficiency is handled separately at the packfile layer (`.git/objects/pack/*.pack`), where `git gc` and `git repack` delta-compress similar objects transparently.

### What is the difference between `git status` speed on a 10,000-file repo vs a 200,000-file monorepo?

By default, `git status` calls `lstat()` on every tracked path in `.git/index` and scans directories for untracked files. At 200,000+ files, `lstat()` latency dominates. Modern Git (2.37+) eliminates this bottleneck using three mechanisms:

```bash
# Enable OS-level filesystem change watching instead of full-tree lstat scans
git config core.fsmonitor true

# Cache directory modification times to skip scanning unchanged directories
git config core.untrackedCache true

# Maintain the binary commit-graph file for instant log/merge-base traversal
git config fetch.writeCommitGraph true
git commit-graph write --reachable --changed-paths
```

### How do SHA-256 repositories affect compatibility with existing remotes?

Git supports `--object-format=sha256` (`git init --object-format=sha256`), which eliminates SHA-1 collision risks. However, SHA-1 and SHA-256 object databases cannot be mixed directly in a single push/fetch without an explicit interoperability mapping layer on the host. Verify remote support (GitLab, self-hosted Forgejo/Gitea, or GitHub's roadmap status) before initializing production repositories with SHA-256.

## Branching, Merging, and History Rewriting

### How do `git merge --no-ff`, `git rebase`, and `git merge --squash` differ for `git bisect`?

- **`git merge --no-ff`:** Preserves the exact feature branch commits and adds a two-parent merge commit. If individual feature commits do not compile or pass tests, `git bisect` can land on a broken intermediate commit unless `--first-parent` is used.
- **`git rebase`:** Replays commits linearly onto `main`. Every commit in the rebased series should build cleanly so `git bisect` remains deterministic.
- **`git merge --squash`:** Collapses the entire feature branch into a single commit on `main`. `git bisect` has coarse granularity (only per-PR), and the original branch's parent link is not recorded—meaning the source branch must be deleted after merging to avoid future merge-base conflicts.

### Why can `git push --force-with-lease` still overwrite remote commits?

`--force-with-lease` checks that the remote-tracking ref (`refs/remotes/origin/<branch>`) in your local repository matches the current tip on the remote server. If an IDE plugin or background `git fetch` updates `origin/<branch>` without you inspecting or integrating those commits, `--force-with-lease` sees a match and overwrites the remote work.

```bash
# Require that the remote tip is also reachable from your local reflog/history
git push --force-with-lease --force-if-includes
```

Adding `--force-if-includes` (Git 2.30+) verifies that the remote-tracking ref's commit actually exists in your local branch's reflog before allowing the force push.

### When is `git revert -m 1 <merge-sha>` required, and what trap does it create?

Reverting a merge commit requires `-m 1` (or `-m 2`) to tell Git which parent represents the mainline branch you want to keep. The trap occurs later when the original feature branch is fixed and merged again: because the original feature commits are already ancestors of `main`, Git sees them as already merged and silently drops all changes from the first attempt. To re-introduce the work, you must either revert the revert commit (`git revert <revert-sha>`) before merging the fix, or rebase the feature branch onto `main` using `git rebase --no-ff` / `git cherry-pick` to generate fresh commit hashes.

## GitHub Actions and Supply-Chain Security

### Why should third-party Actions be pinned to a full 40-character commit SHA instead of a tag?

Git tags are mutable pointers. If a third-party Action maintainer's account is compromised, an attacker can force-push a malicious commit to an existing tag like `v4` or `v4.1.0`, affecting every workflow that references `@v4`. Pinning to a full commit SHA makes the dependency immutable:

```yaml
steps:
  # Pinned to an immutable commit SHA with a human-readable version comment
  - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
```

Combine SHA pinning with Dependabot (`package-ecosystem: "github-actions"`) so security patches are still proposed via automated pull requests.

### How does OIDC eliminate static cloud credentials in CI?

Instead of storing long-lived AWS IAM keys or GCP service account JSONs in GitHub Secrets, the workflow requests a short-lived signed JWT from GitHub's OIDC provider (`permissions: id-token: write`). The cloud provider's IAM trust policy validates the JWT claims (`sub`, `repository`, `ref`, `environment`) and issues temporary STS credentials valid only for that job.

## Argo CD and GitOps Reconciliation

### Why does `argocd app sync` report `OutOfSync` when a `Deployment` or `Rollout` looks unchanged?

Three common causes trigger persistent `OutOfSync` drift:
1. **Defaulted fields or mutating webhooks:** A Kubernetes admission webhook (e.g., Istio sidecar injector, Vault agent injector, or Kyverno) injects containers, annotations, or resource limits that are absent from Git.
2. **Controller-managed fields:** Argo Rollouts mutates `HTTPRoute` or `VirtualService` weights during a canary.
3. **Server-side apply vs client-side diffing:** Differences in null/empty map serialization.

Fix intentional cluster-side mutations with `ignoreDifferences` on the `Application` (never by disabling `selfHeal` globally):

```yaml
spec:
  ignoreDifferences:
    - group: gateway.networking.k8s.io
      kind: HTTPRoute
      jqPathExpressions:
        - .spec.rules[].backendRefs[].weight
```

### What is the difference between Sync Waves and Sync Hooks?

- **Sync Waves (`argocd.argoproj.io/sync-wave: "-1"`):** Integer ordering applied to *managed* Kubernetes resources (namespaces, CRDs, ConfigMaps, Deployments). Argo CD applies wave `N` and waits for all resources in wave `N` to become `Healthy` before applying wave `N+1`.
- **Sync Hooks (`argocd.argoproj.io/hook: PreSync | Sync | PostSync | SyncFail`):** Ephemeral resources (typically `Job`s) executed at lifecycle boundaries—such as running a database schema migration in `PreSync` or a smoke test in `PostSync`—and deleted according to `hook-delete-policy`.

## Argo Rollouts and Progressive Delivery

### Why should `Rollout` not be combined with a separate `Deployment` for the same workload?

A `Rollout` is a full replacement for `Deployment`, not a wrapper around it. Running both creates duplicate pods, splits label-selector traffic unpredictably, and causes `ReplicaSet` ownership conflicts. When migrating an existing `Deployment`, either convert the manifest directly to `kind: Rollout` or use `spec.workloadRef` temporarily during migration before scaling the `Deployment` to `0`.

### When should you use an `Experiment` instead of an inline `AnalysisRun`?

- **`AnalysisRun` (inside `Rollout`):** Evaluates the live canary `ReplicaSet` against the stable `ReplicaSet` as part of a deployment promotion.
- **`Experiment`:** Spins up one or more ephemeral `ReplicaSet`s (for example, a baseline pod running the current production image alongside a canary pod) purely to run an `AnalysisTemplate` comparison under identical conditions—without altering the `Rollout`'s `stableRS` or routing production traffic through the `Rollout` steps. Once the `Experiment` finishes, its `ReplicaSet`s are automatically scaled down and cleaned up.
