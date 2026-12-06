---
title: Command Quick Reference and Glossary
---

# Command Quick Reference and Glossary

## Git Command Quick Reference

### Inspection and Archaeology

| Command | Purpose |
| :--- | :--- |
| `git status -sb` | Compact branch tracking and working-tree/index status. |
| `git log --oneline --graph --decorate -n 20` | Visual DAG of the last 20 commits with branch/tag pointers. |
| `git log -S "<string>" -p` | Pickaxe search: commits that added or removed occurrences of `<string>`. |
| `git log -L :<func>:<file>` | Evolution of a specific function across commits and renames. |
| `git blame -w -C -C -C <file>` | Line-by-line attribution ignoring whitespace and tracking copied/moved blocks. |
| `git show <sha>:<path>` | Print the exact file contents at `<sha>` without checking it out. |

### Staging, Branching, and Worktrees

| Command | Purpose |
| :--- | :--- |
| `git add -p` | Interactively stage individual diff hunks for atomic commits. |
| `git restore --staged <path>` | Unstage a file from the index without modifying the working tree. |
| `git restore <path>` | Discard unstaged working-tree edits (irreversible for uncommitted edits). |
| `git switch -c <branch> [start]` | Create and switch to a new branch from `HEAD` or `[start]`. |
| `git worktree add ../wt-<name> <branch>` | Check out another branch in a parallel directory sharing `.git`. |

### Merging, Rebasing, and Recovery

| Command | Purpose |
| :--- | :--- |
| `git rebase -i --autosquash <base>` | Interactively reorder, squash, or apply `fixup!` commits onto `<base>`. |
| `git range-diff A..B C..D` | Compare two versions of a commit series (e.g., before and after rebase). |
| `git push --force-with-lease --force-if-includes` | Safely force-push a rewritten branch without clobbering uninspected remote commits. |
| `git reflog` | View local `HEAD` and branch pointer history to recover lost commits. |
| `git bisect run <script>` | Binary-search history to isolate the commit that introduced a failure. |

## Git Revision and Range Syntax

| Expression | Meaning |
| :--- | :--- |
| `HEAD~3` | First-parent ancestor 3 generations back from `HEAD`. |
| `HEAD^2` | Second parent of a merge commit at `HEAD`. |
| `main..feature` | Commits reachable from `feature` but **not** from `main`. |
| `main...feature` | Symmetric difference: commits reachable from either `main` or `feature`, excluding their merge base. |
| `git diff main...feature` | Diff between the merge base of `main`/`feature` and the tip of `feature` (standard PR diff). |
| `@{u}` / `@{upstream}` | Configured remote-tracking branch for the current branch. |
| `HEAD@{2}` | Position of `HEAD` 2 reflog entries ago. |

## Argo CD and Argo Rollouts CLI Quick Reference

| Command | Purpose |
| :--- | :--- |
| `argocd app get <app>` | Show sync status, health status, and managed resource tree. |
| `argocd app diff <app>` | Preview exact manifest drift between Git and live Kubernetes state. |
| `argocd app sync <app> --prune` | Reconcile live cluster resources to match Git and delete removed resources. |
| `kubectl argo rollouts get rollout <name> -w` | Live terminal dashboard of `ReplicaSet`s, traffic weights, and `AnalysisRun`s. |
| `kubectl argo rollouts promote <name>` | Advance a `Rollout` past its current `pause` step. |
| `kubectl argo rollouts abort <name>` | Immediately shift traffic back to `stableRS` and mark the `Rollout` aborted. |
| `kubectl argo rollouts retry rollout <name>` | Re-run an aborted `Rollout` without changing `spec.template`. |
| `kubectl argo rollouts undo <name>` | Roll back `spec.template` to a prior revision (avoid when GitOps `selfHeal` is active; revert in Git instead). |

## Technical Glossary

- **AnalysisRun:** An immutable Kubernetes resource instantiated from an `AnalysisTemplate` to execute metric queries and determine whether a rollout revision passes or fails.
- **AnalysisTemplate / ClusterAnalysisTemplate:** A reusable specification defining metric providers (such as Prometheus), PromQL queries, evaluation intervals, and failure thresholds.
- **Blob:** A Git object storing raw file contents, compressed and addressed by its cryptographic hash, with no filename or permissions metadata.
- **Canary:** A progressive delivery strategy that routes a small, increasing percentage of live traffic (or specific headers) to a new revision before full promotion.
- **DAG (Directed Acyclic Graph):** The mathematical structure of Git commit history, where each commit points backward to zero, one, or multiple parent commits without cycles.
- **Drift:** Divergence between the desired state declared in Git and the live state running in a Kubernetes cluster.
- **Experiment:** An Argo Rollouts resource that runs ephemeral `ReplicaSet`s side by side with `AnalysisTemplate`s independently of a `Rollout`'s traffic steps.
- **Gateway API (`HTTPRoute`):** The standard Kubernetes ingress/routing API supporting weighted `backendRefs` and header-based matching for traffic splitting.
- **OIDC (OpenID Connect):** Federated identity protocol allowing CI runners (such as GitHub Actions) to exchange short-lived signed JWTs for temporary cloud credentials.
- **Packfile:** A compressed archive (`.pack` + `.idx`) storing multiple Git objects using delta compression to minimize disk and network transfer size.
- **Partial Clone:** A clone (`--filter=blob:none` or `--filter=tree:0`) that fetches commit/tree metadata upfront and downloads file blobs lazily on demand.
- **Reconciliation Loop:** A continuous control loop that compares desired state against observed state and applies corrective actions until they converge.
- **Reflog:** A local, non-shared log recording every movement of `HEAD` and branch refs, enabling recovery after resets or rebases.
- **Rerere (Reuse Recorded Resolution):** A Git feature that caches conflict resolutions and automatically reapplies them when identical conflicts recur.
- **Sparse Checkout:** A Git feature (`git sparse-checkout`) that restricts the working tree to a subset of directories in a large monorepo.
- **Tree:** A Git object representing a directory snapshot, mapping filenames and file modes to `blob` and nested `tree` hashes.
