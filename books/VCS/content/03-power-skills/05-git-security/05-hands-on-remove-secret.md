---
title: 'Hands-On: Remove a Secret'
---

# Hands-On: Remove a Secret

Committing an API token, private key, or database password to Git persists that secret inside `.git/objects/` across every commit, branch, and tag that references the tree containing it. Running `git rm` in a new commit only hides the file from `HEAD`; the blob remains reachable in history and downloadable by anyone who clones the repository.

Purging a secret requires three ordered phases: revoking the credential, rewriting the repository DAG so no commit or ref reaches the secret blob, and expiring all stale refs and packfiles across remotes and local clones.

> [!CAUTION]
> Treat any secret pushed to a shared or public remote as compromised immediately. Rewriting history prevents future exposure, not past exfiltration by clones, bots, or CI caches.

## Prerequisites and Tooling

Modern secret removal uses `git-filter-repo` (Python-based, built on `git fast-export` and `git fast-import`). Unlike legacy `git filter-branch` or the JVM-based BFG Repo-Cleaner, `git-filter-repo` handles renames, tag signatures, commit-graph updates, and path/content replacements in a single pass at packfile speed.

Verify `git-filter-repo` is installed and check its version:

```bash
git filter-repo --version
```

If missing, install it via your OS package manager or `pipx` (`pipx install git-filter-repo`).

## Phase 1: Build a Reproducible Lab Repository

Create an isolated sandbox with a bare "remote" repository and a working clone so you can observe both local and remote state without touching any real project:

```bash
mkdir -p /tmp/secret-lab && cd /tmp/secret-lab
git init --bare remote.git
git clone remote.git work
cd work

git config user.name "Lab Engineer"
git config user.email "lab@example.com"

printf "APP_ENV=production\n" > config.env
git add config.env
git commit -m "chore: add initial config"

# Accidentally commit a secret in the middle of history
printf "STRIPE_SECRET_KEY=sk_live_51N9xEXAMPLE_DO_NOT_USE\n" >> config.env
printf "ghp_ExamplePersonalAccessToken1234567890ab\n" > .env.local
git add config.env .env.local
git commit -m "feat: configure payment and registry auth"

# Add subsequent commits so the secret is buried in history
printf "LOG_LEVEL=info\n" >> config.env
git add config.env
git commit -m "chore: set default log level"

git tag v0.1.0
git push -u origin main --tags
```

Verify that the secret blob is present in history and reachable from `main` and `v0.1.0`:

```bash
git log -S "sk_live_51N9xEXAMPLE_DO_NOT_USE" --oneline
git log --all --stat -- .env.local
```

## Phase 2: Revoke and Clone a Fresh Mirror

Before touching history:

1. **Rotate and revoke** the exposed credentials (`STRIPE_SECRET_KEY` and the PAT) at the provider.
2. **Create a fresh mirror clone** in a separate directory. `git-filter-repo` refuses to run on a normal working clone unless you pass `--force` because rewriting history alters commit hashes across every branch and tag.

```bash
cd /tmp/secret-lab
git clone --mirror remote.git clean-mirror.git
cd clean-mirror.git
```

Inspect all refs currently in the mirror, including any hidden platform refs if this were a real forge:

```bash
git show-ref
```

> [!WARNING]
> On hosted platforms, pull requests and merge requests create read-only refs such as `refs/pull/42/head` or `refs/merge-requests/15/head`. Even if you rewrite `main`, those hidden refs keep the original secret commit alive until platform support purges them or you delete the PR/MR caches.

## Phase 3: Rewrite History with `git-filter-repo`

You have two primary strategies depending on whether the secret lives in a dedicated file (`.env.local`) or inline inside a tracked configuration file (`config.env`):

1. **Remove an entire file** from every commit in history using `--invert-paths --path <file>`.
2. **Scrub specific secret strings** across all blobs using `--replace-text <expressions-file>`.

Combine both in a single clean workflow. First, create a replacements file outside the mirror directory:

```bash
cat <<'EOF' > /tmp/secret-lab/replacements.txt
sk_live_51N9xEXAMPLE_DO_NOT_USE==>***REMOVED_STRIPE_KEY***
regex:ghp_[A-Za-z0-9]{36}==>***REMOVED_GITHUB_PAT***
EOF
```

Run `git-filter-repo` on `clean-mirror.git` to remove `.env.local` completely and redact the inline key from `config.env`:

```bash
cd /tmp/secret-lab/clean-mirror.git
git filter-repo \
  --invert-paths --path .env.local \
  --replace-text /tmp/secret-lab/replacements.txt
```

Because `clean-mirror.git` is a fresh clone, `git-filter-repo` runs without `--force`, rewrites commit hashes, updates tags (`v0.1.0` now points to the rewritten commit), and removes the `origin` remote automatically as a safety guard against accidental pushes.

## Phase 4: Verify Removal from Objects and Packs

Never assume a rewrite succeeded without scanning the resulting object database. Confirm zero matches in both commits and raw objects:

```bash
# Search all remaining history for the secret patterns
git log --all -S "sk_live_51N9xEXAMPLE_DO_NOT_USE" --oneline
git log --all --stat -- .env.local

# Verify the redacted string appears in config.env instead
git show main:config.env
```

Inspect the object store directly to verify the old blob is gone from packfiles and loose objects:

```bash
git count-objects -vH
git fsck --full --strict
```

If you want to verify by content hash, compute the original blob's object ID before running `git-filter-repo` and check `git cat-file -e <blob-oid>` afterward; it must return a non-zero exit code (`Not a valid object name`).

## Phase 5: Force-Push and Expire Stale Objects

Re-add the remote to the cleaned mirror and force-push all branches and tags:

```bash
cd /tmp/secret-lab/clean-mirror.git
git remote add origin /tmp/secret-lab/remote.git
git push --force --all origin
git push --force --tags origin
```

In a bare remote repository, unreferenced objects from before the force-push remain in `.git/objects/` until garbage collection runs. Expire reflogs and repack immediately on the server (or request platform garbage collection on hosted forges):

```bash
cd /tmp/secret-lab/remote.git
git reflog expire --expire=now --all
git gc --prune=now --aggressive
```

Verify that the remote itself no longer contains the secret:

```bash
git -C /tmp/secret-lab/remote.git log --all -S "sk_live_51N9xEXAMPLE_DO_NOT_USE" --oneline
```

> [!IMPORTANT]
> If a developer has the old history checked out and runs `git merge` or `git pull` instead of resetting, they will re-introduce the old commit graph and push the secret right back to `origin`. Protect `main` and coordinate a hard reset across every active clone.

## Phase 6: Synchronize Collaborator Clones

Every developer with an existing clone must discard the old DAG and point their local branches at the rewritten remote history. In `/tmp/secret-lab/work`, simulate a collaborator updating their clone safely:

```bash
cd /tmp/secret-lab/work
git fetch origin --prune --prune-tags
git checkout main
git reset --hard origin/main
git reflog expire --expire=now --all
git gc --prune=now
```

Verify the collaborator clone matches the cleaned remote:

```bash
git log --oneline --decorate
git show HEAD:config.env
```

Any local feature branches that branched off pre-rewrite commits must be rebased onto the new `main` using `git rebase --onto origin/main <old-base-commit> <feature-branch>` rather than merged.

## Common Failure Modes

| Failure Mode | Symptom | Prevention / Fix |
| :--- | :--- | :--- |
| Running `git-filter-repo` in a dirty working clone | Command aborts with `Aborting: Refusing to destructively overwrite repo history` | Always run on a fresh `--mirror` clone; never use `--force` on your only copy. |
| Unsigned or annotated tags still pointing to old commits | Old secret blob stays reachable via `v0.1.0` | `git-filter-repo` updates tags automatically; always push with `--force --tags`. |
| Collaborator runs `git pull` (merge) after rewrite | Merge commit re-attaches the entire pre-rewrite history | Instruct collaborators to `git fetch && git reset --hard origin/main` and run `git gc --prune=now`. |
| Hidden forge refs (`refs/pull/*`) retain old blobs | Secret remains fetchable by commit SHA | Contact forge support or delete/recreate PRs; enable push protection rules. |

For background on how secrets persist in the DAG and how to prevent them with pre-commit hooks and push protection, see [Secrets in History](02-secrets-in-history.md) and [Security Scanning](04-security-scanning.md).
