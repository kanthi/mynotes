---
title: Enforcement Implications
---

# Enforcement Implications

Every server-side governance predicate trades developer velocity, runner capacity, and operational simplicity for stronger invariants on `main` and release refs. Enforcing rules without modeling their second-order effects produces slow pushes, CI queue backlogs, and informal bypasses that leave repositories less secure than before.

## Synchronous Push Latency and Hook Budgets

Server-side `pre-receive` hooks execute synchronously in the critical path of `git push`. While `pre-receive` runs, the client's SSH or HTTPS connection blocks, and on busy repositories, ref-update locks or temporary quarantine directories remain open.

Three cost drivers dominate synchronous hook latency:

1. **Full-tree diffs on large commits**: Running regex secret scanners or linters over every changed blob in a 5,000-file vendor bump can exceed default HTTP proxy timeouts (often 60–120 seconds).
2. **External network calls**: Querying an external ticket tracker (Jira/Linear) or LDAP server inside `pre-receive` couples `git push` availability to third-party API latency. If the ticket API degrades, engineers cannot push code.
3. **Unbounded revision walks**: Using `git rev-list <new_oid>` instead of `git rev-list <old_oid>..<new_oid>` (or `--not --all` for new branches) turns an $O(\Delta)$ check into an $O(N)$ walk over hundreds of thousands of commits.

> [!TIP]
> Keep synchronous `pre-receive` hooks strictly under 2 seconds by limiting them to local object/graph checks (`merge-base`, blob size limits, fast regexes on bounded diffs). Move multi-second static analysis, build verification, and external API checks to asynchronous CI status checks gated by Pull Requests.

## Merge Contention and the $O(N^2)$ Rebase Storm

Enabling **"Require branches to be up to date before merging"** closes the semantic-conflict TOCTOU gap, but it serializes all merges into a single-file queue.

Consider a repository where CI takes 15 minutes and 20 developers merge PRs per day:

- Without a merge queue, 4 PRs approved at 10:00 AM all pass CI against `main@T0`.
- PR #1 merges at 10:15 AM, advancing `main` to `T1`.
- PRs #2, #3, and #4 are now **out of date**. Each developer must manually click "Update branch" (or rebase), triggering 3 new 15-minute CI runs.
- PR #2 merges at 10:30 AM, invalidating #3 and #4 again.

In the worst case, $N$ concurrent PRs trigger $\frac{N(N+1)}{2}$ full CI runs—an $O(N^2)$ waste of compute and developer attention.

### How Merge Queues Solve Serialization

A merge queue (GitHub Merge Queue, GitLab Merge Trains, Mergify, Bors) replaces manual rebasing with **speculative batching**:

1. The queue groups incoming PRs `[P1, P2, P3]` into speculative commits: `S1 = main + P1`, `S2 = S1 + P2`, `S3 = S2 + P3`.
2. CI runs on `S1`, `S2`, and `S3` **in parallel**.
3. If all pass, `main` fast-forwards directly to `S3`.
4. If `S2` fails, `S1` still merges, `P2` is evicted, and `P3` is re-speculated on top of `S1`.

This keeps throughput high while guaranteeing that every commit landing on `main` passed CI against its exact parent state.

## Linear History, Rebasing, and Signature Invalidation

Enforcing **linear history** (prohibiting merge commits on `main`) simplifies `git bisect` and `git revert`, but it imposes concrete workflow costs:

- **Commit OID rewriting**: Rebasing or squash-merging creates brand-new commit hashes. Any GPG or SSH commit signatures created on the developer's local feature branch are **destroyed** when the platform performs a squash-merge or rebase-merge (the platform either signs the new commit with its own web-flow key or leaves it unsigned).
- **Stacked-branch cascade**: If a developer maintains stacked PRs (`feat/part-1` -> `feat/part-2`), rebasing `part-1` leaves `part-2` pointing at orphaned commits unless the developer uses `git rebase --update-refs` (available since Git 2.38).
- **Force-push hazards**: Updating a rebased PR branch requires overwriting the remote branch pointer. Using raw `git push --force` risks clobbering a teammate's commits pushed to the same PR branch.

### Safe Force-Pushing with `--force-with-lease`

When rebasing is mandatory, standardize on `--force-with-lease` (and `--force-if-includes` in Git 2.30+):

```bash
# Fetch remote state first so remote-tracking refs are accurate
git fetch origin

# Rebase stacked or single branches cleanly
git rebase --update-refs origin/main

# Push only if origin/feat/auth still points to the commit we last saw
git push --force-with-lease --force-if-includes origin feat/auth
```

`--force-with-lease` embeds an expected `old_oid` in the push request; if someone else updated `origin/feat/auth` in the meantime, the server rejects the push instead of silently overwriting their work.

## Stale Approvals vs. Trivial Rebases

When a platform enables **"Dismiss stale pull request approvals when new commits are pushed"**, every rebase or trivial typo fix invalidates existing approvals. Teams frequently react by disabling stale-approval dismissal—which reintroduces a severe security hole where an author can push unreviewed code after receiving approval.

Production platforms distinguish between **code-changing pushes** and **clean rebases**:

- **GitLab** offers "Keep approvals when rebasing without code changes" (comparing the diff tree-ID before and after rebase).
- **GitHub** allows "Require approval of the most recent reviewable push" alongside Rulesets, and pairs well with merge queues so PRs are rebased by the queue *after* approval without changing the PR's patch diff.

## Emergency Break-Glass Procedures

If a production outage occurs at 03:00 and CI runners are down, a rigid branch protection rule with zero bypasses forces engineers to either wait for CI or permanently disable protection in repository settings—and teams routinely forget to turn protection back on.

Design break-glass mechanics explicitly:

- **Scoped bypass actors**: Allow only an `Incident-Response` team or dedicated break-glass role—never "all Maintainers"—to bypass status checks during an active incident.
- **Immutable audit trail**: Every bypass event must emit an alert to the security/ops channel (via webhook or audit log stream; see [Audit Logging](../09-observability/03-audit-logging.md)).
- **Post-incident reconciliation**: Any hotfix pushed via break-glass should still open a retroactive PR or trigger CI immediately after the push so tests run against the live `main` commit.

## Runnable Demonstration: Hook Walk Complexity and `--force-with-lease`

The following script demonstrates two operational realities locally: first, why `git merge-base --is-ancestor` is constant-time relative to diff size compared to scanning full history; second, how `--force-with-lease` prevents silent overwrites when two developers rebase the same branch.

```bash
#!/usr/bin/env bash
set -euo pipefail

WORKDIR=$(mktemp -d /tmp/vcs-impl-XXXXXX)
trap 'rm -rf "$WORKDIR"' EXIT

git init --bare "$WORKDIR/remote.git" >/dev/null

# Developer A clones and creates main + feature branch
git clone "$WORKDIR/remote.git" "$WORKDIR/devA" >/dev/null 2>&1
cd "$WORKDIR/devA"
git config user.name "Dev A"
git config user.email "deva@example.invalid"

echo "base" > file.txt
git add file.txt
git commit -m "base" >/dev/null
git branch -M main
git push -u origin main >/dev/null 2>&1

git checkout -b feat/api >/dev/null 2>&1
echo "api v1" > api.txt
git add api.txt
git commit -m "add api v1" >/dev/null
git push -u origin feat/api >/dev/null 2>&1

# Developer B clones and pushes a fix to feat/api
git clone "$WORKDIR/remote.git" "$WORKDIR/devB" >/dev/null 2>&1
cd "$WORKDIR/devB"
git config user.name "Dev B"
git config user.email "devb@example.invalid"
git checkout feat/api >/dev/null 2>&1
echo "api v2 from B" > api.txt
git commit -am "dev B fix" >/dev/null
git push origin feat/api >/dev/null 2>&1

# Developer A amends locally without fetching Dev B's commit
cd "$WORKDIR/devA"
echo "api v2 from A" > api.txt
git commit --amend -m "dev A amend" >/dev/null

echo "--- Attempting safe force push without fetch ---"
if git push --force-with-lease origin feat/api 2>&1 | grep -qi "stale info\|rejected"; then
    echo "PASS: --force-with-lease blocked overwrite of Dev B's unseen commit"
else
    echo "FAIL: overwrite was not blocked"
    exit 1
fi
```

## Common Failure Modes

- **CI runner starvation**: Enabling strict up-to-date requirements without a merge queue or path filtering causes every PR to re-trigger full test suites on every unrelated merge, exhausting runner pools.
- **Broken signature chains**: Requiring signed commits on `main` while also enabling squash-merge in the web UI fails if the hosting platform is not configured to sign web-UI merges, blocking all PRs from landing.
- **Shadow branches**: Locking down `main` without applying identical rules to `production` or `release/*` pushes risk sideways—engineers simply deploy from unprotected branches.
