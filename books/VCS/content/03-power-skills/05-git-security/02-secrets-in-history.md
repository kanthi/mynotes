---
title: Secrets in History
---

# Secrets in History

Once a credential, private key, or API token is committed and pushed, deleting the file in a follow-up commit leaves the secret intact in historical tree objects, reflogs, and remote pull-request refs. Remediating a leak requires two strictly ordered phases: **immediate credential revocation** at the issuing provider, followed by **complete history rewriting** across every reachable ref and clone.

## Incident Triage Order

Never start by rewriting Git history while the leaked credential is still active. Automated scrapers monitor public repositories in real time, and internal mirrors or CI caches may already hold copies.

1. **Revoke and rotate the credential** at the provider (AWS IAM, GitHub PAT, Stripe, database password, TLS private key) and audit provider access logs for unauthorized use.
2. **Scope the blast radius**: Identify every branch, tag, and hidden ref containing the secret blob.
3. **Rewrite history cleanly** using `git-filter-repo` on a fresh `--mirror` clone.
4. **Force-push and purge caches**: Update all remote refs, request forge cache/PR-ref purges, and notify contributors to re-clone or reset.

## Locating Every Occurrence of a Secret

Before rewriting, find the exact blob hashes and branches that reference the leaked file or pattern:

```bash
# Search all reachable commits across all branches and tags for a literal string
git log --all -S 'AKIAIOSFODNN7EXAMPLE' --oneline --source

# List every blob hash matching a file path across entire history
git log --all --raw --no-abbrev -- '.env.production' | awk '/^:/ {print $4, $6}' | sort -u
```

To verify which branches or tags currently reach a specific compromised commit `<commit-sha>`:

```bash
git branch -a --contains <commit-sha>
git tag --contains <commit-sha>
```

## Scrubbing History with `git-filter-repo`

`git filter-branch` and BFG Repo-Cleaner are obsolete for modern workflows: `filter-branch` is slow and error-prone, while BFG skips the latest commit by default and lacks fine-grained expression matching. **`git-filter-repo`** is the official Git-recommended tool for rewriting history safely and at native speed.

Always operate on a **fresh bare mirror clone** so you never corrupt your working repository and so `git-filter-repo` can rewrite all refs cleanly:

```bash
# 1. Create a fresh mirror clone
git clone --mirror https://git.example.com/org/service.git service-scrub.git
cd service-scrub.git

# 2. Back up the un-rewritten bundle offline if needed for forensics
git bundle create ../service-pre-scrub.bundle --all
```

### Removing a Committed Secret File

If the secret lived in `.env.production` or `config/secrets.json`:

```bash
git filter-repo --path .env.production --invert-paths
```

### Replacing Secret Strings Inside Tracked Files

If the secret was hardcoded inside source code (`src/config.py`) that must remain in history, use `--replace-text` with an `expressions.txt` file:

```text
literal:AKIAIOSFODNN7EXAMPLE==>REMOVED_AWS_KEY
regex:sk_live_[0-9a-zA-Z]{24,}==>REMOVED_STRIPE_KEY
```

Run the replacement across all blobs in all commits:

```bash
git filter-repo --replace-text ../expressions.txt
```

> [!CAUTION]
> `git-filter-repo` removes the `origin` remote by default as a safety guard against accidental force-pushes. Re-add the remote only after verifying with `git log --all -S '<secret>'` that zero occurrences remain.

### Verifying and Force-Pushing

```bash
# Confirm the secret string is gone from all reachable refs
git log --all -S 'AKIAIOSFODNN7EXAMPLE' --oneline

# Re-add origin and force-push all branches and tags
git remote add origin https://git.example.com/org/service.git
git push --force --all
git push --force --tags
```

For a step-by-step walkthrough of scrubbing a leaked credential end-to-end, see [Hands-On: Removing a Secret from History](05-hands-on-remove-secret.md).

## Why Secrets Survive a Force-Push

Even after `git push --force --all`, the old commit objects often remain accessible on the server and on developer machines through four hidden channels:

1. **Pull Request / Merge Request Refs**: Forges store read-only refs such as `refs/pull/123/head` (GitHub) and `refs/merge-requests/123/head` (GitLab). These refs are **not** overwritten by `git push --force --all`. If the secret was pushed in a PR commit, you must close/delete the PR and contact forge support (or use the forge's cache-purge API) to unlink those hidden refs.
2. **Forks**: Anyone who forked the repository before the force-push retains the original commit objects in their fork's object database.
3. **Local Reflogs and Stashes**: Developers with existing clones still hold the old commits in `.git/logs/` until `gc.reflogExpire` (90 days by default) elapses. Every developer must run:
   ```bash
   git fetch --prune origin
   git reset --hard origin/main
   git reflog expire --expire=now --all
   git gc --prune=now --aggressive
   ```
4. **CI/CD Caches and Forks**: Build caches, runner workspace volumes, and container image layers built before the scrub still contain the `.git` packfiles or checked-out secret files. Purge runner caches alongside the force-push.
