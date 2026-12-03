---
title: Theory
---

# Theory: A Workflow is a Policy on Names, Not a Git Feature

Git has no built-in concept of a "feature branch," a "release branch," or "production." Internally, Git stores only immutable objects (`blob`, `tree`, `commit`, `tag`) in a Directed Acyclic Graph (DAG) and mutable pointers (`refs/heads/*`, `refs/tags/*`, `HEAD`) that reference commits. Every branching workflow—Git Flow, GitHub Flow, Trunk-Based Development, or Forking—is a **social and operational policy** layered on top of those pointers:

1. **Naming conventions**: What `refs/heads/<name>` means (`main`, `release/*`, `hotfix/*`, `feat/*`).
2. **Lifetime rules**: How long a branch may exist before it must be integrated or deleted.
3. **Direction of integration**: Which branches may merge into which, and whether history is preserved with merge commits, squashed, or rebased.
4. **Automation triggers**: Which ref updates trigger CI tests, artifact builds, security scans, or production deployments.

Treating a workflow as a Git command sequence instead of a delivery policy leads teams to copy rituals that slow them down.

## Integration Delay and Conflict Probability

Every unmerged branch represents **inventory**: code that exists in isolation, untested against changes landing from the rest of the team.

Let $n$ be the number of concurrent active branches and $T$ be their average lifetime before merging to the integration branch. As $n$ or $T$ grows:

- **Textual conflict surface grows super-linearly**: Two developers editing the same module for 10 days touch far more overlapping lines than two developers merging daily.
- **Semantic conflicts escape textual merges**: Even when `git merge` succeeds cleanly with zero conflict markers, Branch A may rename a function signature or change a database column while Branch B adds a new caller using the old contract. Only running tests *after* both changes are combined catches semantic conflicts.
- **Integration risk compounds**: Merging 500-line diffs after two weeks turns code review into rubber-stamping and makes root-causing regressions with `git bisect` slower.

```text
Short-lived branches (hours):   main ──●──●──●──●──●──●──▶  (small batches, fast feedback)
                                      └─●─┘ └─●─┘ └─●─┘

Long-lived branches (weeks):    main ──●──────────────────●──▶  (large batch, high conflict risk)
                                      └─●──●──●──●──●──●──┘
```

## Policy Enforcement Mechanisms

Modern Git platforms (GitHub, GitLab, Forgejo, Bitbucket) enforce branching policies server-side so individual developers do not have to rely on memory:

| Mechanism | What It Enforces |
| --- | --- |
| **Branch Rulesets / Protected Branches** | Blocks direct pushes and force-pushes to `main` or `release/*`; requires Pull Requests |
| **Required Status Checks** | Rejects merges until CI tests, linters, and security scans pass on the latest commit |
| **Require Up-to-Date Branch / Merge Queue** | Prevents semantic conflicts by ensuring the PR is tested against the current target tip before landing |
| **Linear History Enforcement** | Requires squash-merge or fast-forward/rebase-merge, disallowing merge commits on `main` |
| **CODEOWNERS** | Routes changes to sensitive paths (auth, infra, migrations) to designated reviewers |
| **Signed Commits / Push Rules** | Verifies commit provenance via SSH/GPG keys and enforces conventional commit or secret-scanning checks |

> [!NOTE]
> Local Git hooks (`.git/hooks/pre-push`) can be bypassed with `--no-verify` and are not shared automatically on `git clone`. Treat local hooks as developer convenience and server-side rulesets as the actual security and policy boundary.

## Branching Topology and DORA Metrics

Engineering delivery performance is commonly measured with the four DORA metrics:

1. **Deployment Frequency**: How often code reaches production.
2. **Lead Time for Changes**: Time from commit to running in production.
3. **Change Failure Rate**: Percentage of deployments causing a production incident or rollback.
4. **Time to Restore Service**: How fast a failure is mitigated (via rollback or hotfix).

Branching policy directly controls **Lead Time** and **Change Failure Rate**:

- Multi-stage promotion branches (`feature` -> `dev` -> `qa` -> `staging` -> `main`) add manual gates and batch changes together, inflating Lead Time and making failures harder to isolate.
- Short-lived branches paired with automated CI, feature flags, and fast rollbacks shrink batch size, which simultaneously improves Deployment Frequency, Lead Time, and Change Failure Rate.

## Failure Modes of Misaligned Workflows

- **Cargo-culting process without automation**: Adopting Trunk-Based Development without fast CI or feature flags breaks `main` constantly. Adopting Git Flow for a continuously deployed SaaS app creates pointless merge-back ceremonies.
- **Environment branches (`dev`, `staging`, `prod`)**: Using Git branches to represent deployment environments forces cherry-picks and merge-backs that cause code drift between environments. Modern pipelines build an immutable artifact once from `main` and promote that artifact across environments via configuration or GitOps manifests.
- **Unbounded branch sprawl**: Leaving hundreds of stale branches on `origin` slows down `git fetch`, clutters ref resolution, and hides active work. Enable automatic branch deletion on PR merge.

## Related Chapters

- [Git Flow: The Classic Model](01-git-flow.md) examines multi-branch release workflows for versioned software.
- [GitHub Flow and Trunk-Based Development](02-github-flow-and-trunk.md) covers high-velocity single-trunk workflows.
- [Choosing a Strategy](05-choosing-a-strategy.md) provides a decision matrix and migration path.
