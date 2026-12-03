---
title: Force Push
---

# Force Push Dangers

Rewriting local history with `git commit --amend`, `git rebase`, or `git reset` creates new commit SHAs that diverge from what you previously pushed. Because a standard `git push` requires a fast-forward update, updating the remote branch requires a force push—an operation that replaces the remote's branch pointer and can permanently orphan teammates' commits if used carelessly.

## Why `--force` Is Dangerous

`git push --force` (`-f`) instructs the server to overwrite `refs/heads/<branch>` unconditionally with your local commit SHA, regardless of what currently sits on the remote.

```text
Remote before force push:   C1 --- C2 --- C3 (teammate's commit)
Your local branch:          C1 --- C2' (amended)

git push --force:
Remote after force push:    C1 --- C2'    (C3 is now unreachable!)
```

If a collaborator pushed `C3` (or a CI bot pushed a release/lint commit) after your last `git fetch`, `git push --force` silently discards `C3` from the branch history without warning.

## Safe Force Pushing: `--force-with-lease` and `--force-if-includes`

Never use bare `--force` on a remote branch. Modern Git provides two layered safety flags:

### `--force-with-lease`

`git push --force-with-lease` sends a compare-and-swap precondition: "Update the remote branch to my commit **only if** its current tip still matches my local `refs/remotes/origin/<branch>`." If anyone pushed new commits since your last `fetch`, the server rejects the push.

### `--force-if-includes`

`--force-with-lease` alone has a subtle trap: if an IDE, editor plugin, or cron job runs `git fetch` in the background, your local `refs/remotes/origin/<branch>` advances to include a teammate's commit `C3` **without** `C3` ever entering your local branch. `--force-with-lease` would then succeed and overwrite `C3`.

Adding `--force-if-includes` (Git 2.30+) tells Git to verify that the remote-tracking tip is reachable from your local branch's reflog—proving you actually saw and integrated (or explicitly dropped) the remote commit before overwriting it:

```bash
git push --force-with-lease --force-if-includes
```

Configure a global alias so safe force-pushing is one short command:

```bash
git config --global alias.pushf "push --force-with-lease --force-if-includes"
```

> [!CAUTION]
> Even with `--force-with-lease --force-if-includes`, never force-push to `main`, `release/*`, or any branch where other developers have based their own branches. Rewriting shared history forces every downstream developer to manually rebase or reset their local work.

## Server-Side Protections

In production repositories, client discipline is backed by server-side enforcement:

- **GitHub / GitLab / Gitea:** Enable branch rulesets or branch protection rules on `main` and release branches to block force pushes and deletions.
- **Self-hosted bare Git servers:** Set `git config receive.denyNonFastForwards true` inside the bare repository to reject all non-fast-forward updates globally.

## Recovering from an Accidental Force Push

If a force push overwrites commits on a remote, recovery depends on whether the old commit still exists locally or on the forge:

1. **Check your local reflog:** If you had the overwritten commit locally, find its SHA with `git reflog origin/<branch>` or `git reflog <branch>` and push it back.
2. **Check a teammate's clone:** Any clone that fetched before the force push still holds the orphaned commits in `refs/remotes/origin/<branch>`.
3. **Check forge activity/events API:** Code forges retain dangling commits from force-push events for a grace period (often accessible via the PR timeline or events API) before garbage collection runs.

## Runnable Example: `--force-with-lease` Rejecting Stale State and Reflog Recovery

```bash
set -euo pipefail
WORK=$(mktemp -d)
cd "$WORK"

git init --bare remote.git
git clone remote.git alice
git clone remote.git bob

# Alice seeds main and creates a shared feature branch
cd "$WORK/alice"
git config user.name "Alice" && git config user.email "alice@example.com"
git switch -c feat/api
echo "v1" > api.txt
git add api.txt && git commit -m "feat: initial api"
git push -u origin feat/api

# Bob fetches and pushes an additional commit to feat/api
cd "$WORK/bob"
git config user.name "Bob" && git config user.email "bob@example.com"
git fetch origin
git switch feat/api
echo "v2-from-bob" >> api.txt
git add api.txt && git commit -m "fix: validate input"
git push

# Alice amends her commit without fetching Bob's work
cd "$WORK/alice"
echo "v1-amended" > api.txt
git add api.txt && git commit --amend -m "feat: initial api (amended)"

# Safe force push catches Bob's unseen commit and aborts
if git push --force-with-lease --force-if-includes; then
  echo "Unexpected success"
else
  echo "Rejected: origin/feat/api moved on the server!"
fi

# Alice fetches, rebases her amended work onto Bob's commit, and pushes cleanly
git fetch origin
git rebase origin/feat/api || {
  printf "v1-amended\nv2-from-bob\n" > api.txt
  git add api.txt
  git -c core.editor=true rebase --continue
}
git push --force-with-lease --force-if-includes
git log --oneline
```

## Failure Modes

- **Fetching right before `--force-with-lease` without inspecting:** Running `git fetch && git push --force-with-lease` defeats the lease check because `fetch` updates your local expectation to match the server. Always inspect `git log HEAD..origin/<branch>` after fetching, and pair with `--force-if-includes`.
- **Shared feature branches:** Force-pushing a branch two engineers are actively committing to causes duplicated commits when the second engineer merges or rebases stale history. Switch to normal merge commits or coordinate a handoff before rebasing a shared branch.
- **Unreachable commits pruned by GC:** Once a bare server runs `git gc` past its prune expiration window (`gc.pruneExpire`, default 2 weeks), overwritten commits are permanently deleted from disk.
