---
title: Submodules
---
# Submodule Mechanics: Add, Update, Clone

Submodules let one Git repository (the **superproject**) embed another Git repository at a subdirectory path while pinning it to an exact commit hash. Mastering the lifecycle—adding, cloning, updating, and configuring recursion—prevents the most common submodule traps in daily development and CI/CD pipelines.

## Adding a Submodule

Use `git submodule add` to attach an external repository at a target path inside the superproject:

```bash
git submodule add https://github.com/example/libcore.git deps/libcore
```

To track a specific branch in `.gitmodules` for future `--remote` updates, pass `-b`:

```bash
git submodule add -b main https://github.com/example/libcore.git deps/libcore
```

Running `git submodule add` performs four actions:
1. Clones `libcore` into `.git/modules/deps/libcore` (its repository database).
2. Checks out the default branch (or `-b` branch) into `deps/libcore/` with a `.git` pointer file.
3. Creates or updates `.gitmodules` at the repository root and stages it.
4. Stages the `160000` gitlink entry at `deps/libcore` in the superproject's index.

Inspect the staged changes before committing:

```bash
git status
git diff --cached .gitmodules
git ls-files --stage deps/libcore
```

```text
160000 3b9f1c2e7a8d4f0192837465a1b2c3d4e5f60718 0       deps/libcore
```

Commit both `.gitmodules` and the gitlink together so collaborators receive both the URL metadata and the pinned commit hash:

```bash
git commit -m "build: add libcore submodule at deps/libcore"
```

> [!IMPORTANT]
> Always commit `.gitmodules` in the same commit as the gitlink. If `.gitmodules` is omitted, `git clone --recurse-submodules` and `git submodule update --init` will fail because Git knows the commit hash at `deps/libcore` but has no URL from which to fetch it.

## Cloning a Repository with Submodules

A plain `git clone <url>` creates empty directories for submodule paths and does **not** fetch submodule objects. Use `--recurse-submodules` to clone and initialize every level of submodules in one pass:

```bash
git clone --recurse-submodules --jobs 8 https://github.com/example/app.git
```

For large dependency trees in CI/CD, combine `--shallow-submodules` with `--depth 1` to fetch only the pinned commit of each submodule:

```bash
git clone --recurse-submodules --shallow-submodules --depth 1 --jobs 8 https://github.com/example/app.git
```

### Initializing an Existing Clone

If you already cloned without `--recurse-submodules`, initialize and populate all submodules retroactively:

```bash
git submodule update --init --recursive --jobs 8
```

`--init` copies `.gitmodules` URLs into `.git/config` (equivalent to `git submodule init`), and `--recursive` descends into nested submodules.

## Updating Submodules

Updating a submodule has two distinct meanings in Git depending on whether you want the commit **pinned by the superproject** or the **latest commit from the submodule's upstream remote**.

### 1. Sync Working Tree to Superproject's Pinned Hash

After running `git pull` or `git switch <branch>` in the superproject, the gitlink in the superproject's tree may point to a new commit hash while the submodule's working directory still holds the old one. Bring the submodule in line with the superproject:

```bash
git submodule update --init --recursive
```

This fetches any missing commits in the submodule and checks out the exact hash recorded by the superproject in detached HEAD state.

### 2. Advance Submodule to Upstream Remote (`--remote`)

To pull newer commits from the submodule's upstream repository:

```bash
git submodule update --remote --merge deps/libcore
```

By default, `--remote` fetches `origin` in the submodule and checks out `origin/HEAD` (or the branch specified by `submodule.<name>.branch` in `.gitmodules`). Because this changes the commit checked out at `deps/libcore`, `git status` in the superproject will report `deps/libcore (new commits)`.

To persist the upgrade for the rest of the team, stage and commit the updated gitlink in the superproject:

```bash
git add deps/libcore
git commit -m "deps: bump libcore to latest main"
```

### Controlling Update Behavior (`--merge` vs. `--rebase`)

If you have local commits inside a submodule (on a branch or detached HEAD), running bare `git submodule update` overwrites `HEAD` back to the superproject's pinned commit. Preserve local work by passing `--merge` or `--rebase`:

```bash
git submodule update --remote --rebase deps/libcore
```

You can also record a default strategy per submodule in `.gitmodules`:

```ini
[submodule "deps/libcore"]
	path = deps/libcore
	url = https://github.com/example/libcore.git
	branch = main
	update = rebase
```

## Inspecting Submodule Diffs and Status

Default `git diff` only prints raw commit hashes for modified gitlinks (`-Subproject commit ...` / `+Subproject commit ...`). Enable human-readable commit logs and status summaries:

```bash
git config --global diff.submodule log
git config --global status.submoduleSummary true
```

With those settings enabled, `git diff` displays the actual commit subjects added or removed in the submodule, and `git status` summarizes modified, untracked, or uninitialized submodule states.

For a quick one-line summary of every submodule's pinned hash, path, and tag/branch description:

```bash
git submodule status --recursive
```

Prefix characters in `git submodule status` indicate state:
- No prefix: submodule matches the superproject's recorded commit.
- `-` (minus): submodule is not initialized.
- `+` (plus): checked-out commit differs from the superproject's recorded commit.
- `U` (uppercase U): submodule has merge conflicts.

## Automating Recursion in Modern Git

Modern Git supports `submodule.recurse=true`, which tells `git checkout`, `git switch`, `git pull`, `git fetch`, and `git reset` to update initialized submodules automatically:

```bash
git config --global submodule.recurse true
git config --global fetch.parallel 8
git config --global submodule.fetchJobs 8
```

> [!TIP]
> `submodule.recurse=true` does **not** run `git submodule init` for newly added submodules on a branch you pull. If a teammate adds a new submodule, run `git submodule update --init --recursive` once to register it.

## Common Failure Modes

- **Pushing the superproject without pushing the submodule**: If you commit a new gitlink in the superproject that points to a local commit in `deps/libcore` you forgot to push, teammates and CI will fail with `fatal: reference is not a tree: <hash>`. Prevent this globally with:
  ```bash
  git config --global push.recurseSubmodules check
  ```
  Use `on-demand` instead of `check` if you want `git push` to automatically push submodule branches before pushing the superproject.
- **Relative URLs and SSH/HTTPS mismatches**: Relative URLs in `.gitmodules` (such as `../libcore.git`) inherit the superproject's transport protocol and host, which works seamlessly across SSH for developers and HTTPS tokens for CI. Absolute URLs hardcode one protocol and often break automated runners.
- **Accidental dirty gitlinks**: Switching branches in the superproject without `submodule.recurse=true` leaves the old submodule commit checked out, making `git status` report `modified: deps/libcore (new commits)` even though you did not touch `deps/libcore`. Run `git submodule update --recursive` to restore alignment.
