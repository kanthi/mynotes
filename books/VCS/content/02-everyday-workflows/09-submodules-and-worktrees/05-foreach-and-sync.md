---
title: foreach and sync
---
# foreach and sync

Repositories with multiple submodules quickly become tedious to manage one directory at a time. Git provides two porcelain commands for bulk submodule operations: `git submodule foreach` to run arbitrary shell commands across every initialized submodule, and `git submodule sync` to propagate `.gitmodules` URL changes into local repository configuration.

## Running Commands Across Submodules with `foreach`

`git submodule foreach` iterates over each initialized submodule in the superproject and executes a shell command inside that submodule's working directory:

```bash
git submodule foreach 'git status --short'
```

Pass `--recursive` to descend into nested submodules (submodules inside submodules):

```bash
git submodule foreach --recursive 'git fetch --tags origin'
```

### Environment Variables Exposed by `foreach`

Git exports five variables into the subshell for each submodule:

| Variable | Meaning | Example |
| :--- | :--- | :--- |
| `$name` | Logical submodule name in `.gitmodules` | `deps/libcore` |
| `$sm_path` | Path of the submodule relative to the immediate superproject | `deps/libcore` |
| `$displaypath` | Relative path from where you invoked `foreach` | `../deps/libcore` |
| `$sha1` | Commit hash recorded in the superproject's index | `9f0e1d2a...` |
| `$toplevel` | Absolute path to the immediate superproject root | `/home/dev/app` |

Because `foreach` passes the command string to `sh -c`, wrap the command in **single quotes** so your outer shell does not expand `$name` or `$sm_path` prematurely:

```bash
git submodule foreach --recursive 'echo "$displaypath is at $(git rev-parse --short HEAD) (pinned: $sha1)"'
```

### Practical `foreach` Recipes

**Check out each submodule's configured branch** (useful before making edits across several submodules):

```bash
git submodule foreach '
  branch=$(git config -f "$toplevel/.gitmodules" "submodule.$name.branch" || echo main)
  git switch "$branch"
'
```

**Fail-tolerant sweeps**: By default, `foreach` aborts immediately if any submodule command exits non-zero. Append `|| true` when running diagnostics that may legitimately fail in some submodules:

```bash
git submodule foreach --recursive 'git diff --quiet || echo "DIRTY: $displaypath"'
```

**Clean untracked build artifacts across all submodules**:

```bash
git submodule foreach --recursive 'git clean -fdx'
```

> [!CAUTION]
> `git clean -fdx` inside `foreach --recursive` permanently deletes all untracked and ignored files (including local `.env` files and build caches) across every submodule. Always preview with `git clean -ndx` first.

## Updating Local URLs with `git submodule sync`

When someone updates a submodule's `url` in `.gitmodules`—for example, migrating from HTTPS to SSH, moving an organization on GitHub, or switching to an internal mirror—`git pull` updates `.gitmodules` in the working tree, **but does not update `.git/config` or `.git/modules/<name>/config`**.

Git intentionally keeps `.git/config` decoupled from `.gitmodules` so local developer overrides (such as pointing a submodule at a local fork) are not silently overwritten on pull, and so untrusted `.gitmodules` edits cannot redirect fetches without explicit action.

As a result, `git submodule update` continues fetching from the **old** URL stored in `.git/config` until you run `git submodule sync`:

```bash
# Propagate updated URLs from .gitmodules into .git/config and .git/modules/*/config
git submodule sync --recursive

# Fetch and update submodules using the newly synced URLs
git submodule update --init --recursive
```

### Inspecting What `sync` Changes

Before and after running `git submodule sync`, compare `.gitmodules` against `.git/config`:

```bash
git config -f .gitmodules --get-regexp '^submodule\..*\.url$'
git config --local --get-regexp '^submodule\..*\.url$'
```

`git submodule sync` copies `submodule.<name>.url` from `.gitmodules` into both:
1. The superproject's `.git/config` (`submodule.<name>.url`).
2. Each initialized submodule's own `.git/modules/<name>/config` (`remote.origin.url`).

## Common Failure Modes

- **Premature variable expansion in `foreach`**: Running `git submodule foreach "echo $sm_path"` with double quotes expands `$sm_path` in the parent shell (to an empty string) before `git` ever runs. Always use single quotes around the command argument.
- **Spaces in `$toplevel` paths**: Always quote `"$toplevel/.gitmodules"` inside `foreach` scripts; unquoted `$toplevel` breaks if the repository lives in a path containing spaces.
- **Stale URLs after `.gitmodules` edits**: If CI or a developer reports `Repository not found` after a repo rename even though `.gitmodules` shows the new URL, `.git/config` still holds the cached old URL. Run `git submodule sync --recursive` before `git submodule update`.
- **Rewriting URLs without touching `.gitmodules`**: If you only want a temporary local mirror override without modifying tracked `.gitmodules`, set `url.<mirror>.insteadOf <original>` in `~/.gitconfig` rather than editing `.git/config` directly.
