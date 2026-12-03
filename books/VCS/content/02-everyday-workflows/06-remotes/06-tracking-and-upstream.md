---
title: 'Tracking branches and upstream: -u, @{u}, and status'
---
# Tracking branches and upstream: -u, @{u}, and status

A local branch in Git is an independent pointer in `refs/heads/`. It does not automatically know which remote branch it corresponds to unless you link it to an **upstream** (also called a remote-tracking branch). That link powers `git status` ahead/behind counts, parameterless `git pull` and `git push`, and revision shorthands like `@{u}`.

## How Git stores upstream configuration

When a local branch `feat/auth` tracks `origin/feat/auth`, Git writes two keys in `.git/config`:

```ini
[branch "feat/auth"]
	remote = origin
	merge = refs/heads/feat/auth
```

Notice what `merge` holds: the **remote** ref name (`refs/heads/feat/auth`), not the local remote-tracking ref (`refs/remotes/origin/feat/auth`). Git combines `branch.<name>.remote` with `branch.<name>.merge` through the remote's fetch refspec to resolve the local remote-tracking branch dynamically.

> [!NOTE]
> Because `branch.<name>.merge` stores the ref name on the remote, renaming the remote with `git remote rename` automatically updates `branch.<name>.remote` without breaking the `merge` path.

## Setting, changing, and removing an upstream

### When pushing a new local branch

Passing `-u` (`--set-upstream`) on your first push creates the remote branch and writes the tracking configuration in one step:

```bash
git switch -c feat/rate-limit
# ... commit changes ...
git push -u origin feat/rate-limit
```

In Git 2.37+, you can eliminate `-u` for same-named branches by enabling `push.autoSetupRemote`:

```bash
git config --global push.autoSetupRemote true
```

With `push.autoSetupRemote = true`, running `git push` on a branch with no upstream automatically creates the remote branch on `origin` (or `remote.pushDefault`) and sets up tracking.

### Linking to an existing remote-tracking branch

When you check out a branch name that exists on exactly one remote, Git automatically creates the local branch and sets its upstream:

```bash
git fetch origin
git switch feat/rate-limit
```

To bind an already-existing local branch to a remote-tracking branch without pushing:

```bash
git branch -u origin/feat/rate-limit
```

To target a branch other than the currently checked-out one, pass its name as the second argument:

```bash
git branch -u origin/main release-prep
```

### Removing an upstream link

To detach a branch from its upstream—useful before repurposing a local branch or avoiding accidental pushes to `main`:

```bash
git branch --unset-upstream
```

## The `@{u}` and `@{push}` shorthands

Once an upstream is configured, `@{upstream}` (abbreviated `@{u}`) resolves to the local remote-tracking commit for the current branch (for example, `refs/remotes/origin/feat/rate-limit`). You can also prefix it with a branch name, such as `main@{u}`.

Common commands using `@{u}`:

```bash
# Inspect commits you have locally that are not yet on the remote
git log --oneline @{u}..HEAD

# Inspect commits fetched from the remote that are not yet integrated locally
git log --oneline HEAD..@{u}

# Diff your local branch against the last fetched remote state
git diff @{u}

# Rebase local commits onto the fetched upstream without running pull
git fetch origin
git rebase @{u}
```

### Triangular workflows and `@{push}`

In fork-based open-source workflows, you often fetch/pull from `upstream/main` (`@{u}`) while pushing your work to `origin/feat/x` (`@{push}`). Git separates these two targets when `remote.pushDefault` or `branch.<name>.pushRemote` is configured:

```bash
git config remote.pushDefault origin
git switch -c feat/cache --track upstream/main
```

Here:
- `@{u}` resolves to `refs/remotes/upstream/main` (where you rebase from).
- `@{push}` resolves to `refs/remotes/origin/feat/cache` (where `git push` sends commits).

You can inspect both targets simultaneously with `git rev-parse --symbolic-full-name`:

```bash
git rev-parse --symbolic-full-name @{u} @{push}
```

## Reading tracking status

### Short status (`git status -sb`)

`git status -sb` prints the branch header with ahead/behind counts relative to `@{u}`:

```text
## feat/rate-limit...origin/feat/rate-limit [ahead 2, behind 1]
 M internal/limiter/token_bucket.go
```

`ahead 2` means two commits are reachable from `HEAD` but not from `origin/feat/rate-limit`. `behind 1` means one commit is reachable from `origin/feat/rate-limit` (as of your last `git fetch`) but not from `HEAD`.

> [!IMPORTANT]
> Ahead/behind counts are strictly local comparisons against `refs/remotes/...`. They do not contact the network. Always run `git fetch` before trusting `[ahead ...]` or `[up to date]`.

### Verbose branch listing and scripting

`git branch -vv` lists every local branch, its tip commit, its upstream, and its divergence:

```bash
git branch -vv
```

```text
* feat/rate-limit 8a1f3c2 [origin/feat/rate-limit: ahead 2, behind 1] add burst cap
  fix/typo        4c90e11 [origin/fix/typo: gone] fix README typo
  main            b72d004 [origin/main] merge PR #412
```

For scripts and automation, avoid parsing `git branch -vv` human output. Use `git for-each-ref` instead:

```bash
git for-each-ref --format='%(refname:short) -> %(upstream:short) %(upstream:track)' refs/heads
```

## Common failure modes

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `fatal: The current branch X has no upstream branch.` | Branch was created locally without tracking and `push.autoSetupRemote` is `false`. | Run `git push -u origin X` or enable `git config --global push.autoSetupRemote true`. |
| `[origin/X: gone]` in `git branch -vv` | Remote branch was deleted (for example, after merging a PR) and `git fetch --prune` removed the tracking ref. | Switch to `main`, pull, and delete the local branch with `git branch -d X`. |
| `git pull` fails with `Need to specify how to reconcile divergent branches.` | Local and upstream diverged and `pull.rebase` / `pull.ff` is unset in modern Git. | Decide explicitly: `git pull --rebase` or `git pull --ff-only`, or set `pull.rebase` / `pull.ff`. |
| `git push` rejects after `git branch -u upstream/main` | `push.default` is `upstream` or branch name matches `main` on a protected remote. | Check `git rev-parse --symbolic-full-name @{push}` before pushing; configure `remote.pushDefault origin` for fork workflows. |

## Related chapters

- [Fetch, Pull, and Push](01-fetch-pull-push.md)
- [Refspecs: how fetch and push map names](07-refspecs.md)
- [Prune and Rename](09-prune-and-rename.md)
