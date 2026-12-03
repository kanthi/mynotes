---
title: 'Hands-On: Submodule and Worktree'
---
# Hands-On: A Repo with a Submodule and a Worktree

This self-contained lab builds two local bare repositories in `/tmp/vcs-lab` to demonstrate the full lifecycle of a superproject with a pinned submodule and a linked worktree—without needing network access or external remotes.

## 1. Create Local Upstream Repositories

Create two bare repositories (`libcore.git` and `app.git`) and seed each with an initial commit on `main`:

```bash
mkdir -p /tmp/vcs-lab && cd /tmp/vcs-lab

git init --bare -b main libcore.git
git init --bare -b main app.git

# Seed libcore
git clone libcore.git libcore-seed
cd libcore-seed
git config user.name "Lab User"
git config user.email "lab@example.com"
echo "VERSION=1.0.0" > version.txt
git add version.txt
git commit -m "feat: initial libcore v1.0.0"
git push origin main
cd /tmp/vcs-lab && rm -rf libcore-seed

# Seed app
git clone app.git app-dev
cd app-dev
git config user.name "Lab User"
git config user.email "lab@example.com"
echo "# App" > README.md
git add README.md
git commit -m "chore: initial app commit"
git push origin main
```

## 2. Add and Inspect the Submodule

Attach `libcore.git` at `deps/libcore` inside `app-dev`.

> [!NOTE]
> Since Git 2.38.1, local `file://` submodule clones are disabled by default to mitigate arbitrary local file read vulnerabilities during untrusted recursive clones. Pass `-c protocol.file.allow=always` when testing submodules against local filesystem paths.

```bash
cd /tmp/vcs-lab/app-dev
git -c protocol.file.allow=always submodule add -b main /tmp/vcs-lab/libcore.git deps/libcore
```

Inspect what `git submodule add` staged in the index and wrote to disk:

```bash
git ls-files --stage deps/libcore
cat .gitmodules
cat deps/libcore/.git
```

```text
160000 8a1b2c3d... 0       deps/libcore
[submodule "deps/libcore"]
	path = deps/libcore
	url = /tmp/vcs-lab/libcore.git
	branch = main
gitdir: ../../.git/modules/deps/libcore
```

Commit both `.gitmodules` and the `160000` gitlink together and push to `origin`:

```bash
git commit -m "build: add libcore submodule"
git push origin main
```

## 3. Advance the Submodule Upstream and Bump the Pin

Simulate another team pushing a `1.1.0` release to `libcore.git`:

```bash
cd /tmp/vcs-lab
git clone libcore.git libcore-upstream
cd libcore-upstream
git config user.name "Upstream Dev"
git config user.email "upstream@example.com"
echo "VERSION=1.1.0" > version.txt
git commit -am "feat: bump libcore to 1.1.0"
git push origin main
cd /tmp/vcs-lab && rm -rf libcore-upstream
```

Back in `app-dev`, fetch and advance `deps/libcore` to the latest `origin/main` commit, inspect the submodule diff, and commit the updated gitlink:

```bash
cd /tmp/vcs-lab/app-dev
git -c protocol.file.allow=always submodule update --remote deps/libcore
git diff --submodule=log
```

```text
Submodule deps/libcore 8a1b2c3..9f0e1d2:
  > feat: bump libcore to 1.1.0
```

Commit and push the bumped gitlink:

```bash
git add deps/libcore
git commit -m "deps: update libcore to 1.1.0"
git push origin main
```

## 4. Open a Linked Worktree for a Hotfix

Suppose you are mid-edit on `main` (or a feature branch) in `app-dev` and need to inspect or patch an earlier commit without disturbing `app-dev`. Create a linked worktree at `/tmp/vcs-lab/app-hotfix` branched from `HEAD~1` (when `libcore` was still at `1.0.0`):

```bash
cd /tmp/vcs-lab/app-dev
git worktree add -b hotfix/v1-pin /tmp/vcs-lab/app-hotfix HEAD~1
```

Verify that both checkouts share the same object store while keeping separate `HEAD` pointers:

```bash
git worktree list
git -C /tmp/vcs-lab/app-hotfix rev-parse --git-dir --git-common-dir
```

```text
/tmp/vcs-lab/app-dev     9f0e1d2 [main]
/tmp/vcs-lab/app-hotfix  4c5d6e7 [hotfix/v1-pin]
/tmp/vcs-lab/app-dev/.git/worktrees/app-hotfix
/tmp/vcs-lab/app-dev/.git
```

Notice that `app-hotfix` has its own administrative directory under `app-dev/.git/worktrees/app-hotfix`, while `--git-common-dir` points directly to `app-dev/.git`.

Initialize the submodule inside the new worktree and verify it checks out `1.0.0` (the commit pinned at `HEAD~1`), while `app-dev` remains at `1.1.0`:

```bash
cd /tmp/vcs-lab/app-hotfix
git -c protocol.file.allow=always submodule update --init
cat deps/libcore/version.txt
cat /tmp/vcs-lab/app-dev/deps/libcore/version.txt
```

```text
VERSION=1.0.0
VERSION=1.1.0
```

Make a hotfix commit in `app-hotfix` and remove the worktree cleanly:

```bash
echo "Hotfix applied" >> README.md
git commit -am "fix: hotfix README on v1 pin"
git push origin hotfix/v1-pin

cd /tmp/vcs-lab/app-dev
git worktree remove /tmp/vcs-lab/app-hotfix
git worktree list
```

> [!TIP]
> If `git worktree remove` refuses because the submodule inside the worktree created nested `.git` metadata, pass `--force` (`git worktree remove --force /tmp/vcs-lab/app-hotfix`) after confirming all work is committed and pushed.

## 5. Clean Up the Lab

Remove the temporary directory when finished:

```bash
rm -rf /tmp/vcs-lab
```
