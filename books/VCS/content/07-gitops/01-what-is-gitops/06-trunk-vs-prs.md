---
title: Trunk vs Pull Requests
---

# Trunk vs Pull Requests

GitOps reconciliation controllers watch a target Git reference—almost always `main`—and converge the cluster to match it. How commits land on that trunk branch determines your change velocity, auditability, and operational risk. Choosing between direct trunk commits, automated bot PRs, and human-gated PRs is a risk-management decision that varies by environment tier.

## Trunk-Based Direct Commits vs. Pull Request Gates

In both workflows, the cluster reconciles from `main` (trunk). The difference lies in the gate before a commit reaches `main`:

- **Direct-to-trunk (automated or push-on-green)**: CI or an image-automation controller commits directly to `main` after automated tests and policy checks pass. There is no human review step per deployment.
- **Pull request workflow**: Every change to `main`—whether human-authored or bot-generated—must pass status checks and receive required approvals on a PR before merging.

> [!NOTE]
> "Trunk-based GitOps" does not mean abandoning pull requests for application code. In practice, application repositories often use short-lived feature PRs merged to `main`, while the environment repository uses either automated commits for `dev` or gated PRs for `prod`.

## Choosing the Right Gate by Environment Tier

Applying identical approval rules to development sandboxes and production clusters either slows down iteration or weakens production controls.

| Environment | Recommended Gate | Rationale |
| :--- | :--- | :--- |
| **Ephemeral / Dev** | Direct commit or auto-merge bot PR | Maximizes developer feedback speed; failures have zero customer impact |
| **Staging / Pre-Prod** | Automated PR with CI validation (`kustomize build`, `kubeconform`, policy tests) | Catches manifest syntax and policy violations before promotion |
| **Production** | Required PR + `CODEOWNERS` + passing dry-run diff + signed commits | Enforces peer review, separation of duties, and blast-radius visibility |

## Essential Pre-Merge Checks for GitOps PRs

A pull request to an environment repository should never be merged on visual inspection alone. Automate deterministic validation on every PR before a human reviewer looks at it:

```yaml
# .github/workflows/env-pr-check.yaml
name: Validate Environment Manifests
on:
  pull_request:
    branches: [main]

jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Render Kustomize overlays
        run: |
          for dir in clusters/*/ ; do
            echo "Rendering $dir"
            kustomize build "$dir" > "/tmp/$(basename "$dir").yaml"
          done
      - name: Validate Kubernetes schemas
        run: kubeconform -strict -summary /tmp/*.yaml
      - name: Evaluate Kyverno policies
        run: kyverno apply policies/ --resource /tmp/prod-us-east.yaml
```

### What Pre-Merge Checks Catch

1. **Broken Kustomize or Helm rendering**: Missing patches, invalid YAML indentation, or nonexistent strategic merge targets fail in seconds during PR CI instead of stalling an in-cluster controller.
2. **API version deprecations**: Running `kubeconform -strict` against the target Kubernetes cluster version (for example, `1.31.0`) rejects removed APIs before merge.
3. **Policy violations**: Running Kyverno or OPA Conftest in CI blocks privileged containers, missing resource limits, or untrusted registries before they ever reach `main`.
4. **Live diff previews**: Tools like `flux diff kustomization` or Argo CD PR generators comment on the PR with the exact Kubernetes resource diff that will be applied upon merge.

> [!TIP]
> Enable GitHub or GitLab **merge queues** on high-traffic fleet monorepos. Merge queues serialize PRs against the latest `main` and re-run `kustomize build` + `kubeconform` before merging, preventing two valid PRs from silently producing a broken combined state on `main`.

## Handling Emergency Hotfixes Under PR Governance

During a P0 outage, waiting for two reviewers or a 10-minute CI queue can prolong downtime. Establish an explicit, auditable break-glass procedure rather than allowing ad-hoc `kubectl edit` commands:

- **Break-glass PR bypass**: Grant on-call leads temporary branch-protection bypass (logged by GitHub/GitLab audit logs) to merge a hotfix commit directly to `main`, or maintain a dedicated `emergency-override` reviewer group.
- **Post-incident reconciliation**: If an engineer must run `kubectl scale` or `kubectl patch` during an active incident to stop bleeding, suspend the Flux `Kustomization` (`flux suspend kustomization <name>`) first so the controller does not overwrite the mitigation, then immediately capture the fix in a PR and resume reconciliation.

## Failure Modes in Trunk and PR Workflows

### PR Bottlenecks Causing Batching

When PR reviews for production take hours or days, engineers batch unrelated changes into massive deployment PRs. Large batched diffs increase change failure rate and make `git revert` painful because reverting one broken service also reverts three healthy ones. Keep promotion PRs small, single-service, and automated where possible.

### Stale `main` Branches from Long-Lived Environment PRs

A PR that modifies a shared base or Helm values file and sits open for days drifts behind `main`. When merged without rebasing, it can silently overwrite newer image digests or replica counts. Require up-to-date branches before merge and auto-update bot PRs when `main` advances.

### Bypassing Git with Manual Cluster Edits

If operators routinely SSH or `kubectl edit` production without suspending or backporting to Git, the controller either reverts their fix on the next tick (causing a regression) or teams disable auto-sync permanently (abandoning GitOps). Treat every manual cluster mutation as a temporary mitigation that must be codified in Git before closing the incident.

## Related Chapters

- [Environment Repositories](05-environment-repos.md)
- [Deploy Faster, Recover Faster](03-benefits.md)
- [When to Use GitOps](08-when-to-use-gitops.md)
