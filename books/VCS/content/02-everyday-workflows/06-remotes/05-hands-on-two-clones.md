---
title: 'Hands-On: Two Clones'
---

# Hands-On: Fork, Clone, Branch, Commit, Push

This lab builds a complete multi-developer remote workflow on your local filesystem using bare repositories to simulate a code forge—no network access or external account required. You will wire up an `upstream` repository, a contributor fork (`origin`), and two developer clones (`alice` and `bob`), then resolve a real rebase conflict and sync both clones back to `main`.

## Step 1: Create `upstream` and `alice`'s Fork

Create a temporary workspace with an `upstream.git` bare repository, seed `main` from `bob`'s clone, and create `alice-fork.git` as a bare fork of `upstream.git`.

```bash
set -euo pipefail
LAB=$(mktemp -d)
echo "Lab directory: $LAB"

# 1. Canonical upstream bare repository
git init --bare "$LAB/upstream.git"

# 2. Bob clones upstream directly (maintainer workflow)
git clone "$LAB/upstream.git" "$LAB/bob"
cd "$LAB/bob"
git config user.name "Bob"
git config user.email "bob@example.com"
git switch -c main

cat <<'EOF' > service.conf
port=8080
log_level=info
EOF
git add service.conf
git commit -m "chore: initial service configuration"
git push -u origin main

# 3. Create Alice's server-side fork from upstream
git clone --bare "$LAB/upstream.git" "$LAB/alice-fork.git"
```

## Step 2: Configure `alice`'s Triangular Remotes

`alice` clones her fork (`origin`), adds `upstream`, disables direct pushes to `upstream`, and sets `remote.pushDefault = origin`.

```bash
git clone "$LAB/alice-fork.git" "$LAB/alice"
cd "$LAB/alice"
git config user.name "Alice"
git config user.email "alice@example.com"

git remote add upstream "$LAB/upstream.git"
git remote set-url --push upstream DISABLE
git config remote.pushDefault origin
git fetch --all --prune

git remote -v
```

Verify that `git remote -v` shows `origin` pointing to `alice-fork.git` for both fetch and push, and `upstream` pointing to `upstream.git` for fetch and `DISABLE` for push.

## Step 3: Concurrent Work in Both Clones

`alice` starts a feature branch from `upstream/main`, while `bob` lands an urgent change directly on `upstream/main` modifying the same file.

```bash
# Alice branches from upstream/main and edits service.conf
cd "$LAB/alice"
git switch -c feat/healthcheck upstream/main
cat <<'EOF' > service.conf
port=8080
log_level=info
healthcheck_path=/healthz
EOF
git add service.conf
git commit -m "feat: add healthcheck endpoint config"

# Bob updates log_level on upstream/main and pushes
cd "$LAB/bob"
cat <<'EOF' > service.conf
port=8080
log_level=warn
EOF
git add service.conf
git commit -m "chore: raise default log_level to warn"
git push origin main
```

## Step 4: Fetch `upstream`, Rebase, Resolve Conflict, and Push to Fork

Before opening a pull request, `alice` fetches `upstream` and rebases `feat/healthcheck` onto `upstream/main`. Because both `alice` and `bob` edited adjacent lines in `service.conf`, Git pauses with a conflict.

```bash
cd "$LAB/alice"
git fetch upstream

if ! git rebase upstream/main; then
  echo "Conflict detected in service.conf:"
  cat service.conf
fi
```

Resolve `service.conf` to keep both `bob`'s `log_level=warn` and `alice`'s `healthcheck_path=/healthz`, stage it, continue the rebase, and push to `origin` (`alice-fork.git`):

```bash
cat <<'EOF' > service.conf
port=8080
log_level=warn
healthcheck_path=/healthz
EOF

git add service.conf
git -c core.editor=true rebase --continue

# Push feature branch to Alice's fork (origin)
git push -u origin feat/healthcheck
```

Confirm that `alice-fork.git` received `feat/healthcheck` while `upstream.git` still only has `bob`'s `main`:

```bash
git --git-dir="$LAB/alice-fork.git" branch -v
git --git-dir="$LAB/upstream.git" branch -v
```

## Step 5: Simulate PR Merge into `upstream` and Sync Both Clones

Simulate merging `alice`'s PR into `upstream/main` from `bob`'s maintainer clone, then synchronize both clones and prune deleted remote branches.

```bash
# Bob fetches Alice's fork branch, merges it cleanly into main, and pushes to upstream
cd "$LAB/bob"
git remote add alice "$LAB/alice-fork.git"
git fetch alice
git merge --no-ff alice/feat/healthcheck -m "Merge pull request #1 from alice/feat/healthcheck"
git push origin main

# Delete the merged branch on Alice's fork
git --git-dir="$LAB/alice-fork.git" branch -D feat/healthcheck

# Alice syncs her local main with upstream, updates her fork's main, and prunes
cd "$LAB/alice"
git fetch --all --prune
git switch main
git merge --ff-only upstream/main
git push origin main
git branch -d feat/healthcheck

# Verify final state in both clones
git log --oneline --graph --decorate -n 5
```

## Verification Checklist

Run these checks at the end of the lab to confirm both repositories are clean and aligned:

- `git -C "$LAB/alice" rev-parse main` matches `git -C "$LAB/bob" rev-parse main`.
- `git -C "$LAB/alice" status` reports `nothing to commit, working tree clean` on branch `main`.
- `git -C "$LAB/alice" branch -r` no longer lists `origin/feat/healthcheck` because `fetch --prune` removed the stale tracking ref.

Clean up the temporary workspace when finished:

```bash
rm -rf "$LAB"
```

## Failure Modes

- **Accidentally pushing to `upstream`:** Running `git push upstream feat/healthcheck` in `alice`'s clone fails with `fatal: 'DISABLE' does not appear to be a git repository`, proving the client-side guard works.
- **Fast-forward failure on `alice`'s `main`:** If you accidentally committed directly to `alice`'s local `main`, `git merge --ff-only upstream/main` refuses to run. Reset `main` back to `upstream/main` (`git reset --hard upstream/main`) only after moving any local commits to a feature branch.
- **Pushing to a non-bare clone:** Never point `git remote add` push URLs at `$LAB/bob` instead of `$LAB/upstream.git`; pushing to a checked-out branch of a non-bare repo is rejected by default.
